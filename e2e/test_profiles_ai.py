"""Loopback acceptance of 0.2.0 using synthetic identities and mock models.

Runs against the real HTTP/WebSocket server and PostgreSQL. No model downloads,
external providers, real user records, or controller credentials are used.
"""
from contextlib import contextmanager, suppress
from http.cookiejar import CookieJar
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest
from urllib.error import HTTPError
from urllib.request import build_opener, HTTPCookieProcessor, ProxyHandler, Request
from urllib.parse import urlsplit, urlunsplit
from uuid import uuid4

from playwright.sync_api import expect, sync_playwright
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from test_multiplayer import BASE, EXEC, OUT, RESTART, URL, WS_URL, game, send, wait_message


API = BASE + "/api/v1"
BRIDGE = urlunsplit(("ws", URL.netloc, "/api/v1/bridge", "", ""))
PASSWORD = "fixture-" + uuid4().hex


class AccountClient:
    """One independent browser-like cookie jar; no shared auth state."""

    def __init__(self):
        self.jar = CookieJar()
        self.http = build_opener(ProxyHandler({}), HTTPCookieProcessor(self.jar))

    def request(self, method, path, body=None, *, origin=BASE):
        headers = {"Accept": "application/json"}
        if origin is not None:
            headers["Origin"] = origin
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode()
        request = Request(API + path, data=data, method=method, headers=headers)
        try:
            response = self.http.open(request, timeout=5)
        except HTTPError as exc:
            response = exc
        with response:
            payload = response.read()
            return response.status, json.loads(payload) if payload else None

    def success(self, method, path, body=None, *, origin=BASE):
        code, result = self.request(method, path, body, origin=origin)
        assert 200 <= code < 300, (method, path, code)
        return result

    def register(self, nickname):
        username = "fixture_" + uuid4().hex[:12]
        result = self.success("POST", "/auth/register", {
            "username": username, "password": PASSWORD, "nickname": nickname,
        })
        return username, result["profile"]

    def cookie_header(self):
        request = Request(BASE + "/ws")
        self.jar.add_cookie_header(request)
        return request.get_header("Cookie")

    @contextmanager
    def game(self, profile):
        cookie = self.cookie_header()
        assert cookie, "auth must set a cookie available to the game socket"
        with connect(WS_URL, origin=BASE, additional_headers={"Cookie": cookie},
                     open_timeout=5, close_timeout=1) as socket:
            send(socket, type="join")
            welcome = wait_message(socket, "welcome", timeout=10)
            assert welcome["selfId"] == profile["id"]
            yield socket, welcome

    def companion(self, name):
        return self.success("PUT", "/companion", {
            "name": name, "model": "fixture-local", "avatar": "moon",
            "personality": "Fiktivní průvodce obcí", "sharing": True, "paused": False,
        })["companion"]

    def pair(self):
        return self.success("POST", "/companion/pair")["code"]


def bridge(token):
    return connect(BRIDGE, additional_headers={"Authorization": f"Bearer {token}"},
                   max_size=8192, open_timeout=8, close_timeout=1)


def peer(packet, actor_id):
    return next((p for p in packet.get("players", []) if p["id"] == actor_id), None)


def await_present(socket, actor_id, present=True):
    return wait_message(socket, "players", when=lambda p: bool(peer(p, actor_id)) == present,
                        timeout=15)


def context(socket):
    packet = wait_message(socket, "context", timeout=20)
    assert packet["version"] == 1
    assert isinstance(packet["requestId"], str)
    allowed = {"world", "worldId", "actorId", "name", "personality", "x", "y", "exits"}
    assert packet["context"].keys() <= allowed, "bridge context exceeded permitted scope"
    assert {"x", "y", "exits"} <= packet["context"].keys()
    assert len(json.dumps(packet)) <= 4096
    return packet


def propose(socket, packet, action):
    send(socket, type="proposal", requestId=packet["requestId"], action=action)


def event_id(packet, world_id, actor_id, text):
    event = packet["event"]
    assert event["version"] == 1
    assert event["originWorldId"] == world_id
    assert event["actor"] == {"id": actor_id, "kind": "ai"}
    assert event["type"] == "chat"
    assert event["payload"] == {"text": text}
    return event["eventId"]


def await_removed_without_chat(socket, actor_id, text):
    """Observe every frame until disconnect instead of discarding earlier chat."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        with suppress(TimeoutError):
            event = json.loads(socket.recv(timeout=max(0.01, deadline - time.monotonic())))
            assert not (event.get("type") == "chat" and event.get("text") == text), (
                "non-authoritative chat reached the world",
            )
            if event.get("type") == "players" and peer(event, actor_id) is None:
                return
    raise AssertionError("A replaying companion did not disconnect")


class ProfilesBridgeAcceptance(unittest.TestCase):
    def test_two_accounts_pair_independent_agents_and_revoke(self):
        left, right, exchange = AccountClient(), AccountClient(), AccountClient()
        _, left_profile = left.register("Majitel A")
        _, right_profile = right.register("Majitel B")
        self.assertNotEqual(left_profile["id"], right_profile["id"])
        self.assertEqual(left_profile["worldId"], right_profile["worldId"])
        self.assertEqual(left_profile["kind"], "human")
        self.assertEqual(right.request("GET", "/companion")[1], {"companion": None})
        left_companion = left.companion("Hvozd A")
        right_companion = right.companion("Hvozd B")
        a_id, b_id = left_companion["id"], right_companion["id"]
        self.assertNotEqual(a_id, b_id)
        self.assertEqual(right.success("GET", "/companion")["companion"]["id"], b_id)

        # Management is always scoped to the current session; callers may not
        # specify another owner's identity or the model's private local address.
        status, _ = right.request("PUT", "/companion", {"ownerId": left_profile["id"]})
        self.assertIn(status, (400, 403, 422))
        status, _ = right.request("PUT", "/companion", {
            "name": "Neměnit", "endpoint": "http://127.0.0.1:9/local-only",
        })
        self.assertIn(status, (400, 403, 422))
        self.assertEqual(left.success("GET", "/companion")["companion"]["name"], "Hvozd A")
        self.assertEqual(right.success("GET", "/companion")["companion"]["name"], "Hvozd B")

        code_a, code_b = left.pair(), right.pair()
        self.assertNotEqual(code_a, code_b)
        token_a = exchange.success("POST", "/bridge/exchange", {"code": code_a}, origin=None)["token"]
        token_b = exchange.success("POST", "/bridge/exchange", {"code": code_b}, origin=None)["token"]
        self.assertNotEqual(token_a, token_b)
        status, _ = exchange.request("POST", "/bridge/exchange", {"code": code_a}, origin=None)
        self.assertGreaterEqual(status, 400, "single-use pairing code was accepted again")
        for client in (left, right):
            public = json.dumps(client.success("GET", "/companion"))
            for secret in (token_a, token_b, code_a, code_b, "http://127.0.0.1:9"):
                self.assertNotIn(secret, public)

        with left.game(left_profile) as (world_a, _):
            with right.game(right_profile) as (world_b, _):
                self.assertEqual(peer(await_present(world_a, right_profile["id"]),
                                      right_profile["id"])["kind"], "human")
                with bridge(token_a) as model_a, bridge(token_b) as model_b:
                    ctx_a, ctx_b = context(model_a), context(model_b)
                    self.assertEqual(peer(await_present(world_a, a_id), a_id)["kind"], "ai")
                    self.assertEqual(peer(await_present(world_b, b_id), b_id)["kind"], "ai")

                    line_a = "<b>Jsem fikce z lesa</b>"
                    propose(model_a, ctx_a, {"type": "chat", "text": line_a})
                    msg = wait_message(world_a, "chat", when=lambda p: p.get("text") == line_a,
                                       timeout=15)
                    self.assertEqual((msg["playerId"], msg["kind"]), (a_id, "ai"))
                    event_a = event_id(msg, left_profile["worldId"], a_id, line_a)

                    line_b = "Fiktivní zpráva druhého společníka"
                    propose(model_b, ctx_b, {"type": "chat", "text": line_b})
                    msg = wait_message(world_b, "chat", when=lambda p: p.get("text") == line_b,
                                       timeout=15)
                    self.assertEqual((msg["playerId"], msg["kind"]), (b_id, "ai"))
                    event_b = event_id(msg, right_profile["worldId"], b_id, line_b)
                    self.assertNotEqual(event_a, event_b)

                    step = context(model_b)
                    location = step["context"]
                    direction = location["exits"][0]
                    target = (location["x"] + direction["dx"], location["y"] + direction["dy"])
                    propose(model_b, step, {"type": "move", **direction})
                    wait_message(world_a, "players", when=lambda p: (
                        (moved := peer(p, b_id)) is not None
                        and (moved["x"], moved["y"]) == target
                    ), timeout=10)

                    left.success("POST", "/companion/revoke")
                    await_present(world_a, a_id, False)
                    self.assertFalse(left.success("GET", "/companion")["companion"]["connected"])
                    self.assertTrue(right.success("GET", "/companion")["companion"]["connected"])
                    try:
                        with bridge(token_a) as denied:
                            with self.assertRaises(ConnectionClosed):
                                denied.recv(timeout=5)
                    except InvalidStatus as exc:
                        self.assertIn(exc.response.status_code, (401, 403))

                # Closing a running agent removes only that agent. A valid
                # lease reconnects without a new code and restores its actor ID.
                await_present(world_b, b_id, False)
                with bridge(token_b) as reconnected:
                    latest = context(reconnected)
                    self.assertEqual(peer(await_present(world_b, b_id), b_id)["kind"], "ai")
                    propose(reconnected, latest, {"type": "idle"})
                    replay = "Opakovaný kontext se nesmí projevit"
                    propose(reconnected, latest, {"type": "chat", "text": replay})
                    await_removed_without_chat(world_b, b_id, replay)
                with bridge(token_b) as reconnected:
                    context(reconnected)
                    await_present(world_b, b_id)
                    right.success("POST", "/companion/disconnect")
                    await_present(world_b, b_id, False)
                    self.assertFalse(right.success("GET", "/companion")["companion"]["connected"])

    def test_human_movement_continues_while_bridge_waits_for_model(self):
        account, ex = AccountClient(), AccountClient()
        _, profile = account.register("Hráč bez odpovědi AI")
        companion = account.companion("Nedostupný model")
        token = ex.success("POST", "/bridge/exchange", {"code": account.pair()},
                           origin=None)["token"]
        with account.game(profile) as (world, welcome):
            start = peer(welcome, profile["id"])
            with bridge(token) as model:
                context(model)
                await_present(world, companion["id"])
                # Simulate the bridge awaiting a slow local model; send no
                # proposal, but a normal human move must still be accepted.
                send(world, type="move", dx=1, dy=0)
                wait_message(world, "players", when=lambda p: (
                    (on_map := peer(p, profile["id"])) is not None
                    and (on_map["x"], on_map["y"]) == (start["x"] + 1, start["y"])
                ), timeout=3)
            await_present(world, companion["id"], False)

    def test_profile_edit_private_session_and_saved_fields(self):
        account, other, guest = AccountClient(), AccountClient(), AccountClient()
        username, profile = account.register("Běžný host")
        _, foreign = other.register("Druhý člověk")
        status, _ = guest.request("GET", "/auth/me")
        self.assertIn(status, (401, 403))
        status, _ = account.request("PATCH", "/profile", {"nickname": "Neuložit"},
                                    origin="http://example.test")
        self.assertIn(status, (401, 403))
        status, _ = other.request("PATCH", "/profile", {"id": profile["id"], "nickname": "Cizí"})
        self.assertIn(status, (400, 403, 422))
        changed = account.success("PATCH", "/profile", {
            "nickname": "Obyvatel Gemmy", "bio": "Pouze zkušební profil", "avatar": "moss",
        })["profile"]
        self.assertEqual(changed["id"], profile["id"])
        self.assertEqual(changed["worldId"], profile["worldId"])
        self.assertEqual(changed["avatar"], "moss")
        self.assertEqual(other.success("GET", "/auth/me")["profile"]["id"], foreign["id"])

        account.success("POST", "/auth/logout")
        self.assertIn(account.request("GET", "/auth/me")[0], (401, 403))
        rejoined = account.success("POST", "/auth/login", {
            "username": username, "password": PASSWORD,
        })["profile"]
        self.assertEqual(rejoined, changed)

    @unittest.skipUnless(RESTART, "Set XLOP_E2E_RESTART for durable restart verification")
    def test_account_position_profile_and_companion_survive_api_restart(self):
        account = AccountClient()
        _, profile = account.register("Trvalý profil")
        companion = account.companion("Trvalá AI")
        token = AccountClient().success("POST", "/bridge/exchange", {"code": account.pair()},
                                        origin=None)["token"]
        with account.game(profile) as (socket, welcome):
            old = peer(welcome, profile["id"])
            send(socket, type="move", dx=1, dy=0)
            expected = (old["x"] + 1, old["y"])
            wait_message(socket, "players", when=lambda p: (
                (value := peer(p, profile["id"])) is not None
                and (value["x"], value["y"]) == expected
            ))
        subprocess.run(shlex.split(RESTART), check=True, timeout=90)
        probe = build_opener(ProxyHandler({}))
        for _ in range(60):
            try:
                with probe.open(BASE + "/health", timeout=1) as response:
                    if response.status == 200:
                        break
            except OSError:
                pass
            time.sleep(0.3)
        else:
            self.fail("API did not become ready after restart")
        self.assertEqual(account.success("GET", "/auth/me")["profile"], profile)
        self.assertEqual(account.success("GET", "/companion")["companion"]["id"], companion["id"])
        with account.game(profile) as (_, welcome):
            resumed = peer(welcome, profile["id"])
            self.assertEqual((resumed["x"], resumed["y"]), expected)

        with bridge(token) as model:
            latest = context(model)
            propose(model, latest, {"type": "idle"})
        self.assertTrue(account.success("GET", "/companion")["companion"]["paired"])

    def test_cli_ollama_recovers_from_invalid_model_output_and_stops_on_revoke(self):
        target = urlsplit(BASE)
        self.assertIn(target.hostname, {"127.0.0.1", "::1", "localhost"}, "disposable loopback only")
        second = os.environ.get("XLOP_E2E_SECOND_URL")
        account = AccountClient()
        _, profile = account.register("Zkouška protokolu AI")
        actor_id = account.companion("Místní průvodce")["id"]
        lease = AccountClient().success("POST", "/bridge/exchange", {"code": account.pair()},
                                        origin=None)
        token = lease["token"]
        if second:
            remote = urlsplit(second)
            self.assertIn(remote.hostname, {"127.0.0.1", "::1", "localhost"})
            remote_bridge = urlunsplit(("ws", remote.netloc, "/api/v1/bridge", "", ""))
            with self.assertRaises(InvalidStatus) as isolated:
                with connect(remote_bridge, additional_headers={"Authorization": f"Bearer {token}"},
                             open_timeout=5):
                    pass
            self.assertEqual(isolated.exception.response.status_code, 403)

        class OllamaFixture(BaseHTTPRequestHandler):
            calls = []
            line = "Ž" * 140

            def do_POST(self):
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                request = json.loads(raw)
                turn = json.loads(request["prompt"].split("\n", 1)[-1])
                self.calls.append((self.path, request["format"], turn))
                index = len(self.calls)
                response = {
                    1: '{"type":"chat","text":',
                    2: json.dumps({"type": "chat", "text": "x" * 200}),
                    3: json.dumps({"type": "move", **turn["exits"][0]}) if turn["exits"] else "",
                    4: json.dumps({"type": "chat", "text": self.line}),
                }.get(index, '{"type":"idle"}')
                body = json.dumps({"response": response, "done": True}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass

        cli = Path(__file__).resolve().parents[1] / "bridge" / "xlop_bridge.py"
        with ThreadingHTTPServer(("127.0.0.1", 0), OllamaFixture) as llm, tempfile.TemporaryDirectory() as tmp:
            provider = Thread(target=llm.serve_forever)
            provider.start()
            try:
                # A fixture for an already-paired 0.2.0 state file.
                path = Path(tmp) / "bridge.json"
                with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as f:
                    json.dump({"world": BASE, "token": token,
                               "expiresAt": int(time.time()) + lease["expiresIn"]}, f)
                with account.game(profile) as (world, _):
                    with subprocess.Popen(
                        [sys.executable, str(cli), "--state", str(path), "run", "--diagnostics",
                         "--provider", "ollama", "--model", "fixture", "--model-url",
                         f"http://127.0.0.1:{llm.server_port}"], stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT, text=True,
                    ) as process:
                        try:
                            initial = peer(await_present(world, actor_id), actor_id)
                            moved = peer(wait_message(world, "players", when=lambda p: (
                                (actor := peer(p, actor_id)) is not None
                                and (actor["x"], actor["y"]) != (initial["x"], initial["y"])
                            ), timeout=15), actor_id)
                            self.assertEqual(abs(moved["x"] - initial["x"]) + abs(moved["y"] - initial["y"]), 1)
                            msg = wait_message(world, "chat", when=lambda p: p.get("text") == OllamaFixture.line,
                                               timeout=12)
                            self.assertEqual((msg["playerId"], msg["kind"]), (actor_id, "ai"))
                            account.success("POST", "/companion/revoke")
                            await_present(world, actor_id, False)
                            log, _ = process.communicate(timeout=6)
                            self.assertEqual(process.returncode, 3)
                            self.assertEqual(log.count("Společník je připojen."), 1)
                            self.assertIn("accepted=2 rejected=2", log.partition("AI summary ")[2])
                            self.assertIn("reason=invalid_json", log)
                            self.assertIn("reason=invalid_chat", log)
                            self.assertNotIn(OllamaFixture.line, log)
                            self.assertNotIn(token, log)
                            self.assertGreaterEqual(len(OllamaFixture.calls), 4)
                            self.assertEqual(OllamaFixture.calls[0][0], "/api/generate")
                            move_schema = OllamaFixture.calls[0][1]
                            self.assertEqual(
                                {branch["properties"]["type"]["enum"][0]
                                 for branch in move_schema.get("anyOf", [move_schema])},
                                {"move"},
                            )
                            self.assertEqual(
                                OllamaFixture.calls[1][1]["properties"]["type"]["enum"],
                                ["chat"],
                            )
                            with self.assertRaises(InvalidStatus):
                                with bridge(token):
                                    pass
                        finally:
                            if process.poll() is None:
                                process.kill()
                                process.communicate(timeout=4)
            finally:
                llm.shutdown()
                provider.join()


class MobileProfileAcceptance(unittest.TestCase):
    def test_mobile_profile_and_visible_ai_badge_with_literal_chat(self):
        OUT.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                with browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True,
                                         is_mobile=True, device_scale_factor=1) as phone:
                    page = phone.new_page()
                    page.goto(BASE, wait_until="domcontentloaded")
                    page.get_by_test_id("open-profile").tap()
                    page.get_by_test_id("auth-switch").tap()
                    page.get_by_test_id("auth-username").fill("ui_" + uuid4().hex[:12])
                    page.get_by_test_id("auth-password").fill(PASSWORD)
                    page.get_by_test_id("auth-nickname").fill("Majitel na mobilu")
                    page.get_by_test_id("auth-submit").tap()
                    expect(page.get_by_test_id("profile-nickname")).to_have_value("Majitel na mobilu")
                    page.get_by_test_id("profile-avatar").select_option("moon")
                    page.get_by_test_id("profile-save").tap()
                    page.get_by_test_id("ai-name").fill("Měsíční zkouška")
                    page.get_by_test_id("ai-model").fill("fixture-local")
                    page.get_by_test_id("ai-personality").fill("Píše jen o vymyšlené vesnici")
                    page.get_by_test_id("ai-sharing").check()
                    page.get_by_test_id("ai-paused").uncheck()
                    page.get_by_test_id("ai-save").tap()
                    expect(page.get_by_test_id("ai-pair")).to_be_enabled()
                    # Capture evidence strictly before a pairing credential is shown.
                    page.screenshot(path=OUT / "profile-byoai-mobile.png")
                    page.get_by_test_id("ai-pair").tap()
                    code_node = page.get_by_test_id("ai-code")
                    expect(code_node).to_be_visible(timeout=10_000)
                    code = code_node.text_content().strip()
                    self.assertTrue(code, "pair code must be available to the owner")
                    token = AccountClient().success("POST", "/bridge/exchange",
                                                    {"code": code}, origin=None)["token"]
                    page.get_by_test_id("profile-enter").tap()
                    expect(page.get_by_test_id("connection")).to_have_attribute("data-state", "online")
                    expect(game(page).locator("canvas")).to_be_visible()
                    with bridge(token) as model:
                        prompt = context(model)
                        text = "<b>Jsem AI společník</b>"
                        propose(model, prompt, {"type": "chat", "text": text})
                        chat = page.get_by_test_id("chat-log")
                        ai_line = chat.locator('[data-kind="ai"]').filter(has_text=text)
                        expect(ai_line).to_be_visible(timeout=10_000)
                        expect(ai_line).to_contain_text("AI")
                        self.assertEqual(ai_line.locator("b").count(), 0)
                        page.screenshot(path=OUT / "companion-gemma-village-mobile.png", full_page=True)
