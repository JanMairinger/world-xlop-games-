"""Loopback acceptance of the no-account, no-model Echo Explorer loop."""
import json
import os
import shlex
import subprocess
import time
import unittest
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright
from websockets.sync.client import connect

from test_game_mode import route
from test_multiplayer import BASE, EXEC, OUT, WS_URL, expect_pos, game, join, pos, self_id, send, wait_message
from test_profiles_ai import AccountClient
from test_retro_adventure import CHROMIUM, DENY_LOCK, switch, walk

SIGN, POND = (13, 10), (8, 15)
DIRECTIONS = {"ArrowLeft": ("left", -1, 0), "ArrowRight": ("right", 1, 0),
              "ArrowUp": ("up", 0, -1), "ArrowDown": ("down", 0, 1)}


def objective(page, target, mobile):
    if not mobile:
        walk(page, route(pos(page), target))
        page.keyboard.press("e")  # Same action affordance as the fullscreen button in 3D.
    else:
        for key, x, y in route(pos(page), target):
            page.get_by_test_id("move-" + DIRECTIONS[key][0]).tap()
            expect_pos(page, x, y)
            page.wait_for_timeout(265)
        page.get_by_test_id("quest-interact").tap()


def socket_route(socket, player, at, target):
    for key, x, y in route(at, target):
        _, dx, dy = DIRECTIONS[key]
        send(socket, type="move", dx=dx, dy=dy)
        wait_message(socket, "players", when=lambda p: any(
            row["id"] == player and (row["x"], row["y"]) == (x, y) for row in p["players"]))
        time.sleep(.15)


def step(socket, wanted):
    send(socket, type="quest_step")
    assert wait_message(socket, "quest")["stage"] == wanted


def health():
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        try:
            if urlopen(BASE + "/health", timeout=1).status == 200:
                return
        except OSError:
            time.sleep(.25)
    raise AssertionError("API did not become ready after restart")


class ExplorerAcceptance(unittest.TestCase):
    def test_guest_touch_2d_and_desktop_3d_complete_without_ai(self):
        OUT.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=CHROMIUM) as browser:
                for mobile in (True, False):
                    label = "mobile-2d" if mobile else "desktop-3d"
                    ctx = browser.new_context(viewport={"width": 320 if mobile else 1280, "height": 720},
                                              is_mobile=mobile, has_touch=mobile)
                    page = ctx.new_page()
                    page.add_init_script(DENY_LOCK)
                    start = time.monotonic()
                    join(page, "Výprava")
                    own = self_id(page)
                    open_quest = page.get_by_test_id("open-explorer")
                    panel = page.get_by_test_id("quest-panel")
                    expect(panel).to_be_hidden()
                    if not mobile:
                        switch(page)
                    open_quest.tap() if mobile else open_quest.click()
                    expect(page.get_by_test_id("quest-scope")).to_contain_text("dočasný")
                    expect(page.get_by_test_id("quest-interact")).to_be_disabled()
                    page.get_by_test_id("quest-close").click()
                    expect(panel).to_be_hidden()
                    open_quest.tap() if mobile else open_quest.click()
                    objective(page, SIGN, mobile)
                    expect(page.get_by_test_id("quest-task")).to_contain_text("02 / 03")
                    first = time.monotonic() - start
                    if mobile:
                        page.reload()
                        expect(page.get_by_test_id("connection")).to_have_attribute("data-state", "online")
                        assert self_id(page) == own
                        open_quest.tap()
                        expect(page.get_by_test_id("quest-task")).to_contain_text("02 / 03")
                    page.screenshot(path=OUT / ("explorer-" + label + "-clue.png"))
                    objective(page, POND, mobile)
                    expect(page.get_by_test_id("quest-task")).to_contain_text("03 / 03")
                    objective(page, SIGN, mobile)
                    expect(page.get_by_test_id("quest-task")).to_contain_text("odznak Průzkumník Echa")
                    expect(page.get_by_test_id("quest-interact")).to_be_hidden()
                    complete = time.monotonic() - start
                    page.screenshot(path=OUT / ("explorer-" + label + "-badge.png"))
                    print(json.dumps({"route": label, "time_to_sign_s": round(first, 3),
                                      "time_to_badge_s": round(complete, 3), "ai_services": 0}), flush=True)
                    ctx.close()

    def test_authenticated_isolation_validation_restart_and_no_duplicate_rewards(self):
        account, other = AccountClient(), AccountClient()
        _, ap = account.register("Průzkumník")
        _, bp = other.register("Druhý průzkumník")

        def client(who):
            return connect(WS_URL, origin=BASE, additional_headers={"Cookie": who.cookie_header()},
                           proxy=None, open_timeout=5, close_timeout=1)

        def hello(sock, profile, expected):
            send(sock, type="join", explorer=True)
            welcome = wait_message(sock, "welcome")
            assert welcome["selfId"] == profile["id"] and welcome["questStage"] == expected
            me = next(p for p in welcome["players"] if p["id"] == profile["id"])
            return (me["x"], me["y"])

        with client(account) as a, client(other) as b:
            at = hello(a, ap, 0)
            bt = hello(b, bp, 0)
            send(a, type="quest_step", stage=3, profile_id=bp["id"])
            assert wait_message(a, "error")["code"] == "quest_invalid"
            send(a, type="quest_step")
            assert wait_message(a, "error")["code"] == "quest_far"
            socket_route(a, ap["id"], at, SIGN)
            socket_route(b, bp["id"], bt, SIGN)
            step(a, 1)
            step(b, 1)
            socket_route(a, ap["id"], SIGN, POND)
            step(a, 2)
            socket_route(b, bp["id"], SIGN, POND)
            step(b, 2)
            socket_route(a, ap["id"], POND, SIGN)
            step(a, 3)
            socket_route(b, bp["id"], POND, SIGN)
            step(b, 3)
        restart = os.environ.get("XLOP_E2E_RESTART")
        self.assertIsNotNone(restart, "Run this suite with an isolated restart command")
        subprocess.run(shlex.split(restart), check=True, timeout=90)
        health()
        with client(account) as a, client(other) as b:
            assert hello(a, ap, 3) == SIGN
            assert hello(b, bp, 3) == SIGN
            step(a, 3)
            step(a, 3)

    def test_old_client_and_guest_progress_are_separate(self):
        with connect(WS_URL, origin=BASE, proxy=None) as old:
            send(old, type="join", nickname="Starý host")
            assert "questStage" not in wait_message(old, "welcome")
            send(old, type="quest_step")
            assert wait_message(old, "error")["code"] == "unknown_message"
        with connect(WS_URL, origin=BASE, proxy=None) as first, connect(WS_URL, origin=BASE, proxy=None) as second:
            send(first, type="join", nickname="První host", explorer=True)
            a = wait_message(first, "welcome")
            send(second, type="join", nickname="Druhý host", explorer=True)
            b = wait_message(second, "welcome")
            assert a["questStage"] == b["questStage"] == 0
            socket_route(first, a["selfId"], (14, 14), SIGN)
            step(first, 1)
            send(second, type="quest_step")
            assert wait_message(second, "error")["code"] == "quest_far"
