"""Loopback Compose proof: owner profile, invalid passive goal, and legacy Bridge."""
import unittest

from playwright.sync_api import expect, sync_playwright

from mind_acceptance import card, mind, mind_bridge
from test_imagination import persona
from test_isolation import safe_origin
from test_life import AUTONOMY, CHRONICLE, result, task
from test_multiplayer import EXEC
from test_profiles_ai import BASE


class LifecycleAcceptance(unittest.TestCase):
    def test_schedule_active_without_voluntary_rest_and_profile_on_phone_and_pc(self):
        safe_origin(BASE)
        owner, _, actor, lease = persona("Gemma životní cyklus")
        legacy, _, _, legacy_lease = persona("Gemma starý most")
        owner.success("PUT", AUTONOMY, {"enabled": True})
        with mind_bridge(lease) as bot:
            offer = task(bot, "goal")
            self.assertLess(offer["context"]["mind"]["scores"]["fatigue"], 70)
            self.assertFalse({"rest", "wait"} & {c["id"] for c in offer["context"]["choices"]})
            self.assertEqual(mind(owner)["phase"], "active")
            self.assertEqual(result(bot, offer, {"type": "goal", "goal_id": "rest"}), "rejected")
            state = mind(owner)
            self.assertEqual((state["phase"], state["restAt"], state["resumeAt"]), ("waiting", 70, 20))
            self.assertFalse(any(row["actor_id"] == actor and row["kind"] == "rest"
                                 for row in owner.success("GET", CHRONICLE)["entries"]))
            with sync_playwright() as pw:
                with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                    for mobile in (True, False):
                        _, panel, ctx = card(browser, owner, mobile)
                        expect(panel).to_contain_text("Čeká na dostupnou činnost")
                        expect(panel).to_contain_text("70/100")
                        expect(panel).to_contain_text("20/100")
                        ctx.close()
            owner.success("PUT", AUTONOMY, {"enabled": False})
            self.assertIsNone(mind(owner)["phase"])
        legacy.success("PUT", AUTONOMY, {"enabled": True})
        with mind_bridge(legacy_lease, supports_mind=False) as bot:
            offer = task(bot, "goal")
            self.assertNotIn("mind", offer["context"])
            self.assertIn("rest", {c["id"] for c in offer["context"]["choices"]})
            self.assertEqual(mind(legacy)["status"], "unsupported")
            legacy.success("PUT", AUTONOMY, {"enabled": False})
