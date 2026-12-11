"""Use the server-approved active options on both providers without a wire change."""
import json
import unittest
from unittest.mock import patch

from test_mind_wire import CONTEXT, CHOICES, NEEDS
from xlop_bridge import IDLE, LocalTurns, propose


class MindLifecycleWire(unittest.IsolatedAsyncioTestCase):
    async def test_only_legal_choices_both_providers_and_no_extra_inference(self):
        context = CONTEXT | {"mind": NEEDS, "choices": [CHOICES[-1], {"id": "sign", "label": "Cedule"}]}
        for provider in ("ollama", "llamacpp"):
            for picked in ("north_path", "rest", "wait"):
                raw = json.dumps({"goal_id": picked})
                data = {"done": True, "response": raw} if provider == "ollama" else {
                    "choices": [{"message": {"content": raw}}]}
                with patch("xlop_bridge.json_post", return_value=(200, data)) as call:
                    outcome = await propose(context, provider, "http://127.0.0.1:99",
                                            "fixture", None, focus="goal", goal_rotation=1)
                self.assertEqual(outcome, {"type": "goal", "goal_id": picked} if picked == "north_path" else IDLE)
                self.assertEqual(call.await_count, 1)
                payload = call.call_args.args[1]
                if provider == "ollama":
                    body = payload["prompt"]
                    self.assertEqual(payload["format"]["properties"]["goal_id"]["enum"], ["sign", "north_path"])
                    self.assertEqual(payload["options"]["num_predict"], 48)
                else:
                    body = payload["messages"][-1]["content"]
                    self.assertEqual(payload["max_tokens"], 48)
                self.assertEqual(list(json.loads(body.split("Možnosti: ", 1)[1])), ["sign", "north_path"])
                self.assertNotIn("odpočívat", body)
                self.assertNotIn("poslední činnost", body.casefold())

    async def test_active_order_rotates_and_legacy_turn_does_not_consume_slot(self):
        adapter = LocalTurns("ollama", "http://127.0.0.1:99", "fixture", None, None)
        context = CONTEXT | {"mind": NEEDS, "choices": [CHOICES[-1], {"id": "sign", "label": "Cedule"}]}
        raw = '{"goal_id":"north_path"}'
        with patch("xlop_bridge.json_post", return_value=(200, {"done": True, "response": raw})) as call:
            await adapter(context, mode="goal")
            self.assertEqual(adapter.goal_rotation, 1)
            await adapter(CONTEXT, mode="goal")
            self.assertEqual(adapter.goal_rotation, 1)
            await adapter(context, mode="goal")
        payload = call.call_args.args[1]
        self.assertEqual(payload["format"]["properties"]["goal_id"]["enum"], ["sign", "north_path"])
