"""Loopback Compose with opt-in needs and real PostgreSQL, no external model."""
import os
import shlex
import subprocess
import time
import unittest
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright
from websockets.sync.client import connect

from test_imagination import persona
from test_life import AUTONOMY, CHRONICLE, result, task
from test_multiplayer import EXEC, OUT
from test_profiles_ai import AccountClient, BASE, BRIDGE

FEATURE = "xlop.mind.v1"


def mind_bridge(lease, *, supports_mind=True):
    return connect(BRIDGE, subprotocols=["xlop.bridge.v3"] + ([FEATURE] if supports_mind else []),
                   proxy=None, additional_headers={"Authorization": f"Bearer {lease['token']}"},
                   max_size=4096, open_timeout=8, close_timeout=1)


def mind(account):
    return account.success("GET", "/companion")["companion"]["mind"]


def card(browser, account, mobile):
    ctx = browser.new_context(viewport={"width": 375 if mobile else 1280, "height": 800},
                              is_mobile=mobile, has_touch=mobile)
    name, value = account.cookie_header().split("=", 1)
    ctx.add_cookies([{"name": name, "value": value, "url": BASE}])
    page = ctx.new_page()
    page.goto(BASE, wait_until="domcontentloaded")
    page.get_by_test_id("open-profile").click()
    panel = page.get_by_test_id("ai-mind")
    expect(panel).to_be_visible(timeout=10_000)
    return page, panel, ctx


class MindAcceptance(unittest.TestCase):
    def test_owner_only_isolation_stop_restart_and_legacy_bridge(self):
        owner, profile, actor, lease = persona("Gemma potřeby")
        old, _, older, second = persona("Druhý společník")
        stranger = AccountClient()
        self.assertIn(stranger.request("GET", "/companion")[0], (401, 403))
        self.assertIsNone(mind(owner)["savedAt"])
        self.assertIsNone(mind(old)["savedAt"])
        owner.success("PUT", AUTONOMY, {"enabled": True})
        with mind_bridge(lease) as bot:
            offer = task(bot, "goal")
            self.assertEqual(set(offer["context"]["mind"]["scores"]),
                             {"curiosity", "creativity", "social", "safety", "fatigue"})
            self.assertTrue({"rest", "wait"} <= {x["id"] for x in offer["context"]["choices"]})
            self.assertEqual(result(bot, offer, {"type": "goal", "goal_id": "rest"}), "applied")
            live = mind(owner)
            self.assertEqual((live["status"], live["last"], live["goal"]), ("active", "rest", "Odpočinek"))
            self.assertIsNone(mind(old)["savedAt"])
            self.assertTrue(any(row["actor_id"] == actor and row["kind"] == "rest"
                                for row in owner.success("GET", CHRONICLE)["entries"]))
            OUT.mkdir(exist_ok=True, parents=True)
            with sync_playwright() as pw:
                with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                    for phone in (True, False):
                        page, panel, ctx = card(browser, owner, phone)
                        expect(panel.locator("meter")).to_have_count(5)
                        expect(panel).to_contain_text("Únava")
                        expect(panel).to_contain_text("Odpočinek")
                        panel.screenshot(path=OUT / ("mind-mobile.png" if phone else "mind-desktop.png"))
                        ctx.close()
                    page, panel, ctx = card(browser, old, False)
                    expect(panel).not_to_contain_text("Odpočinek")
                    ctx.close()
            owner.success("PATCH", "/imagination/state", {"share": True, "remember": True})
            owner.success("POST", "/imagination/dialogue", {"actorId": actor, "text": "Díváš se na hvězdy?"})
            private = task(bot, "dialogue")
            self.assertNotIn("mind", private["context"])
            self.assertEqual(result(bot, private, {"type": "chat", "text": "Ano, z tiché návsi."}), "applied")
            social = mind(owner)
            self.assertEqual(social["last"], "dialogue")
            self.assertEqual(social["scores"]["social"], live["scores"]["social"] - 14)
            owner.success("PUT", AUTONOMY, {"enabled": False})
            paused = mind(owner)
            self.assertEqual(paused["status"], "paused")
            self.assertIsNone(paused["goal"])
        old.success("PUT", AUTONOMY, {"enabled": True})
        with mind_bridge(second, supports_mind=False) as bot:
            offer = task(bot, "goal")
            self.assertNotIn("mind", offer["context"])
            self.assertEqual(mind(old)["status"], "unsupported")
            self.assertEqual(result(bot, offer, {"type": "idle"}), "idle")
            old.success("PUT", AUTONOMY, {"enabled": False})
        self.assertIsNone(mind(old)["savedAt"])
        self.assertEqual(mind(owner), paused)

        restart = os.getenv("XLOP_E2E_RESTART")
        if restart:
            subprocess.run(shlex.split(restart), check=True, timeout=90)
            for _ in range(100):
                try:
                    with urlopen(f"{BASE}/health", timeout=1) as response:
                        if response.status == 200:
                            break
                except OSError:
                    pass  # Nginx can return HTML 502 while the API starts.
                time.sleep(.25)
            else:
                self.fail("Test API never became ready after restart")
            self.assertEqual(mind(owner), paused)
            after = owner.success("GET", "/auth/me")["profile"]
            self.assertEqual(after, profile)
            companion = owner.success("GET", "/companion")["companion"]
            self.assertEqual(companion["id"], actor)
            self.assertTrue(companion["paired"])
            self.assertTrue(any(row["actor_id"] == actor and row["kind"] == "rest"
                                for row in owner.success("GET", CHRONICLE)["entries"]))
        self.assertNotEqual(actor, older)
