"""Model handoff on a disposable PostgreSQL world; Ollama responses are fixtures."""
import asyncio
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from websockets.exceptions import InvalidStatus

from mind_acceptance import mind, mind_bridge
from test_imagination import PREFIX, persona
from test_isolation import safe_origin
from test_life import AUTONOMY, result, task
from test_profiles_ai import BASE

from xlop_bridge import LocalTurns, OllamaModel, _wire_packet, load_state, save_state


def reconnect(state):
    for attempt in range(20):
        try:
            return mind_bridge({"token": state["token"]})
        except InvalidStatus as exc:
            if exc.response.status_code != 409 or attempt == 19:
                raise
            time.sleep(.2)


def decide(socket, adapter, mode, response):
    turn = task(socket, mode)
    parsed = _wire_packet(json.dumps(turn), 3)
    assert parsed and parsed[1] == mode, "Expected a validated Bridge context"
    with patch("xlop_bridge.json_post", return_value=(200, {
        "done": True, "done_reason": "stop", "response": json.dumps(response, ensure_ascii=False),
    })) as http:
        action = asyncio.run(adapter(parsed[2], mode=mode))
    assert http.await_count == 1
    assert result(socket, turn, action) == "applied"
    return parsed[2], http.call_args.args[1]


class ModelSwitch(unittest.TestCase):
    def test_existing_pairing_needs_and_private_memory_after_model_switch(self):
        safe_origin(BASE)
        owner, profile, actor, lease = persona("Modelový přechod")
        owner.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})
        new = LocalTurns("ollama", "http://127.0.0.1:99",
                         OllamaModel("gemma4:e2b", disable_thinking=True), None, None)
        old = LocalTurns("ollama", "http://127.0.0.1:99", "gemma3:1b", None, None)
        with tempfile.TemporaryDirectory() as test_home:
            state_path = Path(test_home) / "bridge.json"
            save_state(state_path, {"world": BASE, "token": lease["token"],
                                    "expiresAt": int(time.time()) + lease["expiresIn"]})
            original_state = state_path.read_bytes()
            owner.success("PUT", AUTONOMY, {"enabled": True})
            with reconnect(load_state(state_path)) as bridge:
                goals, request = decide(bridge, old, "goal", {"goal_id": "north_path"})
                offered = {value["id"] for value in goals["choices"]}
                if os.getenv("XLOP_E2E_EXPECT_LIFECYCLE") == "1":
                    self.assertTrue({"rest", "wait"}.isdisjoint(offered))
                self.assertIn("north_path", offered)
                self.assertEqual(request["model"], "gemma3:1b")
                self.assertNotIn("think", request)
                owner.success("PUT", AUTONOMY, {"enabled": False})
                owner.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Kam míří naše výprava?"})
                decide(bridge, old, "dialogue", {"type": "chat", "text": "Naše výprava míří do Lyrie."})

            before = owner.success("GET", PREFIX + "/memory")["entries"]
            needs = mind(owner)
            self.assertGreaterEqual(len(before), 2)
            self.assertIsNotNone(needs["savedAt"])
            self.assertEqual(needs["status"], "paused")
            time.sleep(2.1)  # Existing per-profile dialogue interval; do not lower it.
            with reconnect(load_state(state_path)) as bridge:
                self.assertEqual(mind(owner), needs)
                self.assertEqual(owner.success("GET", PREFIX + "/memory")["entries"], before)
                owner.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Co víš o Lýrii?"})
                _, request = decide(bridge, new, "dialogue", {"type": "chat", "text": "Lyrie je náš cíl."})
                self.assertEqual(request["model"], "gemma4:e2b")
                self.assertIs(request["think"], False)
                owner.success("POST", PREFIX + "/lore", {"actorId": actor, "category": "legend", "topic": "krome"})
                _, request = decide(bridge, new, "lore", {"title": "Kamenná píseň", "text": "Kameny pod horou zpívají."})
                self.assertIs(request["think"], False)
            self.assertEqual(mind(owner), needs)
            self.assertEqual(state_path.read_bytes(), original_state)
            after = owner.success("GET", PREFIX + "/memory")["entries"]
            self.assertTrue(all(entry in after for entry in before))
            self.assertEqual(owner.success("GET", "/auth/me")["profile"], profile)
            data = owner.success("GET", "/companion")["companion"]
            self.assertEqual(data["id"], actor)
            self.assertTrue(data["paired"])
            # Retain the same token again on rollback (no new pair exchange).
            time.sleep(2.1)
            with reconnect(load_state(state_path)) as bridge:
                owner.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Co bude dál?"})
                _, request = decide(bridge, old, "dialogue", {"type": "chat", "text": "Vyrazíme ráno."})
                self.assertEqual(request["model"], "gemma3:1b")
                self.assertNotIn("think", request)
            self.assertEqual(state_path.read_bytes(), original_state)
