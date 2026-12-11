"""Loopback-only acceptance tests against the real web/API stack.

Install the pinned dependencies and Chromium, then:
  XLOP_E2E_RESTART="docker compose restart api" python -m unittest discover -s e2e -v
An unset restart command explicitly skips the service-restart case.
"""
import json
import os
import shlex
import subprocess
import time
import unittest
from collections import deque
from contextlib import suppress
from functools import wraps
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from websockets.sync.client import connect


BASE = os.environ.get("XLOP_E2E_URL", "http://127.0.0.1:4173").rstrip("/")
URL = urlsplit(BASE)
if URL.scheme != "http" or URL.hostname not in {"localhost", "127.0.0.1", "::1"}:
    raise RuntimeError("Run acceptance tests only against a local test stack.")
WS_URL = urlunsplit(("ws", URL.netloc, "/ws", "", ""))
OUT = Path(os.environ.get("XLOP_E2E_ARTIFACTS", "e2e/artifacts"))
EXEC = os.environ.get("XLOP_E2E_CHROMIUM")
RESTART = os.environ.get("XLOP_E2E_RESTART")
WORLD = json.loads((Path(__file__).resolve().parents[1] / "shared/world.json").read_text())
DIRECTIONS = ((0, -1), (-1, 0), (0, 1), (1, 0))


def send(sock, **message):
    sock.send(json.dumps(message))


def wait_message(sock, message_type, *, when=lambda message: True, timeout=10):
    deadline = time.monotonic() + timeout
    seen = []
    while time.monotonic() < deadline:
        try:
            event = json.loads(sock.recv(timeout=max(0.01, deadline - time.monotonic())))
        except TimeoutError:
            break
        seen.append((event.get("type"), event.get("code")))
        if event.get("type") == message_type and when(event):
            return event
    raise AssertionError(f"No {message_type!r} message matching predicate; saw {seen[-8:]}")


def route_to_obstacle(start, blocked):
    """Return a shortest walkable route and a last step into a named tile."""
    todo = deque([(start, ())])
    visited = {start}
    while todo:
        (x, y), steps = todo.popleft()
        for dx, dy in DIRECTIONS:
            next_ = x + dx, y + dy
            nx, ny = next_
            if not (0 <= ny < WORLD["height"] and 0 <= nx < WORLD["width"]):
                continue
            tile = WORLD["tiles"][ny][nx]
            if tile in blocked:
                return steps, (dx, dy)
            if tile in ".=" and next_ not in visited:
                visited.add(next_)
                todo.append((next_, (*steps, (dx, dy))))
    raise AssertionError(f"Fixture has no reachable neighbor of {blocked}")


def game(page):
    return page.get_by_test_id("game-canvas")


def pos(page):
    return tuple(int(game(page).get_attribute(f"data-{axis}")) for axis in ("x", "y"))


def self_id(page):
    return game(page).get_attribute("data-self-id")


def expect_pos(page, x, y):
    expect(game(page)).to_have_attribute("data-x", str(x))
    expect(game(page)).to_have_attribute("data-y", str(y))


def cross_north_gate(page, socket, player_id, outbound, *, key):
    """Retry a rejected move, never a move with a delayed position response."""
    def result(payload):
        packet = json.loads(payload)
        if packet['type'] == 'error':
            return True
        return packet['type'] == 'players' and any(
            p['id'] == player_id and (p['x'], p['y']) != (14, 1)
            for p in packet['players']
        )

    deadline = time.monotonic() + 10
    replies = []
    while time.monotonic() < deadline:
        count = len(outbound)
        with socket.expect_event('framereceived', predicate=result,
                                 timeout=max(1, (deadline - time.monotonic()) * 1000)) as incoming:
            page.keyboard.press(key)
        # A tap must issue one northbound movement, never two.
        assert outbound[count:] == [{'type': 'move', 'dx': 0, 'dy': -1}], outbound[count:]
        reply = json.loads(incoming.value)
        if reply['type'] == 'players':
            player = next(p for p in reply['players'] if p['id'] == player_id)
            assert (player['x'], player['y']) == (14, -1), player
            expect_pos(page, 14, -1)
            return
        replies.append(reply['code'])
        assert reply['code'] in ('region_preparing', 'move_rate'), reply
        expect_pos(page, 14, 1)
        # Rate limit / async region admission. Only a rejection permits a retry.
        page.wait_for_timeout(265)
    raise AssertionError(f'North gate never admitted a move: {replies}')


def expect_peer(page, player, xy=None, *, present=True):
    page.wait_for_function(
        """({player, xy, present}) => {
            const node = document.querySelector('[data-testid="game-canvas"]');
            if (!node?.dataset.players) return false;
            const peer = JSON.parse(node.dataset.players).find(p => p.id === player);
            return present ? Boolean(peer && (!xy || (peer.x === xy[0] && peer.y === xy[1]))) : !peer;
        }""",
        arg={"player": player, "xy": xy, "present": present},
        polling=100,
        timeout=15_000,
    )


def join(page, prefix):
    name = f"{prefix}-{uuid4().hex[:6]}"
    page.goto(BASE, wait_until="domcontentloaded")
    # Fail explicitly when the real web server omitted or mis-served CSS.
    expect(game(page)).to_have_css("overflow", "hidden")
    page.get_by_test_id("nickname").fill(name)
    page.get_by_test_id("join").click()
    expect(page.get_by_test_id("connection")).to_have_attribute("data-state", "online", timeout=15_000)
    expect(game(page).locator("canvas")).to_be_visible(timeout=15_000)
    return name


def screenshot_on_failure(test):
    @wraps(test)
    def capture(self):
        self.pages_for_evidence = []
        try:
            test(self)
        except Exception:
            for label, page in self.pages_for_evidence:
                with suppress(Exception):
                    page.bring_to_front()
                    page.screenshot(path=OUT / f"failure-{test.__name__}-{label}.png", timeout=5_000)
            raise
    return capture


class BrowserAcceptance(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        OUT.mkdir(exist_ok=True, parents=True)
        cls.playwright = sync_playwright().start()
        cls.addClassCleanup(cls.playwright.stop)
        cls.browser = cls.playwright.chromium.launch(
            executable_path=EXEC,
            args=["--disable-dev-shm-usage"],
        )
        cls.addClassCleanup(cls.browser.close)

    @screenshot_on_failure
    def test_mobile_and_desktop_share_map_chat_and_presence(self):
        desktop = self.browser.new_context(viewport={"width": 1440, "height": 960})
        self.addCleanup(desktop.close)
        mobile = self.browser.new_context(
            viewport={"width": 390, "height": 844},
            has_touch=True, is_mobile=True, device_scale_factor=1,
        )
        self.addCleanup(mobile.close)
        page_a, page_b = desktop.new_page(), mobile.new_page()
        self.pages_for_evidence.extend([("desktop", page_a), ("mobile", page_b)])
        page_errors = []
        outside_requests = []
        for page in (page_a, page_b):
            page.on("pageerror", lambda error: page_errors.append(str(error)))
            page.on("request", lambda request: (
                outside_requests.append(request.url)
                if urlsplit(request.url).scheme in {"http", "https"} and
                urlsplit(request.url).netloc != URL.netloc else None
            ))
        page_a.bring_to_front()
        join(page_a, "Jana")
        page_b.bring_to_front()
        join(page_b, "Honza")
        a_id, b_id = self_id(page_a), self_id(page_b)
        self.assertNotEqual(a_id, b_id)
        expect_peer(page_a, b_id, pos(page_b))
        expect_peer(page_b, a_id, pos(page_a))

        # Test both independent clients, foregrounding each when its player acts.
        # Background Chromium tabs can pause frame processing in single-window CI.
        page_a.bring_to_front()
        page_a.get_by_test_id("interact-sign").click()
        dialog = page_a.get_by_role("dialog")
        expect(dialog).to_contain_text("1B")
        dialog.get_by_role("button", name="Rozumím").click()
        page_a.get_by_test_id("interact-mayor").click()
        expect(dialog).to_contain_text("Gemma")
        dialog.get_by_role("button", name="Rozumím").click()

        a_x, a_y = pos(page_a)
        game(page_a).focus()
        page_a.keyboard.press("ArrowUp")
        expect_pos(page_a, a_x, a_y - 1)
        expect_peer(page_b, a_id, (a_x, a_y - 1))
        b_x, b_y = pos(page_b)
        page_b.bring_to_front()
        page_b.get_by_test_id("move-left").tap()
        expect_pos(page_b, b_x - 1, b_y)
        expect_peer(page_a, b_id, (b_x - 1, b_y))

        # Formatting-looking text stays visible as literal player text.
        first = "<b>Ahoj z vesnice</b>"
        page_a.bring_to_front()
        page_a.get_by_test_id("chat-input").fill(first)
        page_a.get_by_test_id("chat-send").click()
        expect(page_b.get_by_test_id("chat-log")).to_contain_text(first)
        self.assertEqual(page_b.get_by_test_id("chat-log").locator("b").count(), 0)
        second = "Zdravím z mobilu!"
        page_b.bring_to_front()
        page_b.get_by_test_id("chat-input").fill(second)
        page_b.get_by_test_id("chat-send").tap()
        expect(page_a.get_by_test_id("chat-log")).to_contain_text(second)

        page_a.bring_to_front()
        page_a.screenshot(path=OUT / "gemma-village-desktop.png")
        page_b.bring_to_front()
        page_b.get_by_test_id("game-canvas").scroll_into_view_if_needed()
        page_b.screenshot(path=OUT / "gemma-village-mobile.png", full_page=True)

        # A dropped network connection should remove presence, then reconnect
        # without asking the same tab for a new nickname.
        mobile.set_offline(True)
        expect_peer(page_a, b_id, present=False)
        mobile.set_offline(False)
        expect_peer(page_a, b_id, (b_x - 1, b_y))
        expect(game(page_b)).to_have_attribute("data-self-id", b_id)
        expect_pos(page_b, b_x - 1, b_y)

        page_b.close()
        expect_peer(page_a, b_id, present=False)
        self.assertEqual(page_errors, [])
        self.assertEqual(outside_requests, [])

    @unittest.skipUnless(RESTART, "Set XLOP_E2E_RESTART for durable restart verification")
    @screenshot_on_failure
    def test_browser_recovers_same_id_and_tile_after_api_restart(self):
        context = self.browser.new_context(viewport={"width": 1280, "height": 800})
        self.addCleanup(context.close)
        page = context.new_page()
        self.pages_for_evidence.append(("restart", page))
        mobile = self.browser.new_context(
            viewport={"width": 390, "height": 844}, is_mobile=True, has_touch=True,
        )
        self.addCleanup(mobile.close)
        other = mobile.new_page()
        self.pages_for_evidence.append(("restart-mobile", other))
        name = join(page, "Cestovatel")
        other_name = join(other, "Průzkumník")
        px, py = pos(page)
        ox, oy = pos(other)
        first_id, second_id = self_id(page), self_id(other)
        self.assertNotEqual(first_id, second_id)
        page.bring_to_front()
        game(page).focus()
        page.keyboard.press("ArrowRight")
        expect_pos(page, px + 1, py)
        expect_peer(other, first_id, (px + 1, py))
        other.bring_to_front()
        other.get_by_test_id("move-left").tap()
        expect_pos(other, ox - 1, oy)
        expect_peer(page, second_id, (ox - 1, oy))

        # Restart only the dedicated local API using the user/CI-specified command.
        subprocess.run(shlex.split(RESTART), check=True, timeout=90)
        deadline = time.monotonic() + 30
        for _ in range(60):
            try:
                with urlopen(f"{BASE}/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            if time.monotonic() >= deadline:
                self.fail("API did not become healthy after restart")
            time.sleep(0.3)
        else:
            self.fail("API did not become healthy after restart")
        # Reload both contexts: stale canvases cannot masquerade as restored sessions.
        for tab, player, xy, nickname in (
            (page, first_id, (px + 1, py), name),
            (other, second_id, (ox - 1, oy), other_name),
        ):
            tab.bring_to_front()
            tab.reload(wait_until="domcontentloaded")
            expect(tab.get_by_test_id("connection")).to_have_attribute(
                "data-state", "online", timeout=25_000,
            )
            expect(game(tab)).to_have_attribute("data-self-id", player)
            expect_pos(tab, *xy)
            roster = json.loads(game(tab).get_attribute("data-players"))
            self.assertTrue(any(p["id"] == player and p["nickname"] == nickname for p in roster))
        expect_peer(other, first_id, (px + 1, py))
        expect_peer(page, second_id, (ox - 1, oy))


class ProtocolAcceptance(unittest.TestCase):
    def test_authoritative_movement_collision_and_chat_validation(self):
        with connect(WS_URL, origin=BASE, open_timeout=10) as socket:
            send(socket, type="join", nickname=f"Sonda-{uuid4().hex[:6]}")
            welcome = wait_message(socket, "welcome")
            player_id = welcome["selfId"]
            self.assertEqual(welcome["world"]["id"], WORLD["id"])
            self.assertEqual(welcome["world"]["sign"]["population"], 1_000_000_000)
            self.assertIn("Gemma", welcome["world"]["mayor"]["name"])

            def rejected(code):
                return wait_message(socket, "error", when=lambda m: m.get("code") == code)

            send(socket, type="move", dx=999, dy=0)
            rejected("invalid_move")
            send(socket, type="move", dx=1, dy=1)
            rejected("invalid_move")
            send(socket, type="chat", text="a" * 201)
            rejected("invalid_chat")
            send(socket, type="chat", text="   ")
            rejected("invalid_chat")

            xy = [WORLD["spawn"]["x"], WORLD["spawn"]["y"]]
            for obstacles in ({"T", "~"}, {"#"}):
                steps, final_step = route_to_obstacle(tuple(xy), obstacles)
                for dx, dy in steps:
                    time.sleep(0.15)
                    send(socket, type="move", dx=dx, dy=dy)
                    xy[0] += dx
                    xy[1] += dy
                    wait_message(socket, "players", when=lambda m: any(
                        p["id"] == player_id and [p["x"], p["y"]] == xy for p in m["players"]
                    ))
                time.sleep(0.15)
                send(socket, type="move", dx=final_step[0], dy=final_step[1])
                rejected("blocked")

            # Join from a new socket using the guest token after leaving. The
            # authoritative position must be the last legal tile, not a rejected one.
        with connect(WS_URL, origin=BASE, open_timeout=10) as resumed:
            send(resumed, type="join", nickname="ResumeProbe", resumeToken=welcome["resumeToken"])
            next_join = wait_message(resumed, "welcome")
            self.assertEqual(next_join["selfId"], player_id)
            last = next(p for p in next_join["players"] if p["id"] == player_id)
            self.assertEqual([last["x"], last["y"]], xy)

    def test_chat_rate_limit(self):
        with connect(WS_URL, origin=BASE, open_timeout=10) as socket:
            send(socket, type="join", nickname=f"Chat-{uuid4().hex[:6]}")
            welcome = wait_message(socket, "welcome")
            for n in range(5):
                send(socket, type="chat", text=f"Zkouška {n}")
                wait_message(socket, "chat", when=lambda m: m["playerId"] == welcome["selfId"])
            send(socket, type="chat", text="Nad limit")
            wait_message(socket, "error", when=lambda m: m.get("code") == "chat_rate")


if __name__ == "__main__":
    unittest.main()
