"""An optional versioned feature, with bounds and unchanged legacy prompts."""
import json
import unittest
from unittest.mock import patch

from xlop_bridge import IDLE, _wire_packet, propose

NEEDS = {"scores": {"curiosity": 81, "creativity": 36, "social": 44, "safety": 18, "fatigue": 92}, "last": "visit"}
CHOICES = [{"id": "rest", "label": "Odpočinek"}, {"id": "wait", "label": "Zůstat v klidu"},
           {"id": "north_path", "label": "Severní pěšina"}]
CONTEXT = {"name": "Gemma", "world": "Echo", "personality": "", "choices": CHOICES}


def packet(ctx):
    return json.dumps({"type": "context", "requestId": "request-001", "mode": "goal", "version": 3, "context": ctx})


class MindWire(unittest.IsolatedAsyncioTestCase):
    def test_exact_five_bounded_integer_scores_and_closed_vocabulary(self):
        clean = CONTEXT | {"mind": NEEDS}
        self.assertEqual(_wire_packet(packet(clean), 3)[2], clean)
        self.assertEqual(_wire_packet(packet(CONTEXT), 3)[2], CONTEXT)
        for changed in (
            NEEDS | {"last": ["label"]}, NEEDS | {"last": "message to player"},
            NEEDS | {"note": "surprise"}, NEEDS | {"scores": NEEDS["scores"] | {"fatigue": 101}},
            NEEDS | {"scores": NEEDS["scores"] | {"social": True}},
            NEEDS | {"scores": NEEDS["scores"] | {"safety": -1}},
            {"scores": {"curiosity": 100}, "last": None},
        ):
            self.assertIsNone(_wire_packet(packet(CONTEXT | {"mind": changed}), 3))

    async def test_high_fatigue_leaves_rest_idle_and_exploration_available_in_both_providers(self):
        for provider in ("ollama", "llamacpp"):
            for picked in ("rest", "wait", "north_path", "invented"):
                raw = json.dumps({"goal_id": picked})
                data = {"done": True, "response": raw} if provider == "ollama" else {
                    "choices": [{"message": {"content": raw}}]}
                with patch("xlop_bridge.json_post", return_value=(200, data)) as call:
                    result = await propose(CONTEXT | {"mind": NEEDS}, provider, "http://127.0.0.1:99",
                                           "fixture", None, focus="goal")
                self.assertEqual(result, IDLE if picked == "invented" else {"type": "goal", "goal_id": picked})
                self.assertEqual(call.await_count, 1)
                payload = call.call_args.args[1]
                message = payload["prompt"] if provider == "ollama" else payload["messages"][1]["content"]
                system = payload["system"] if provider == "ollama" else payload["messages"][0]["content"]
                for phrase in ("únava je 92 ze 100", "zvědavost 81 ze 100", "kontakt 44",
                               "poslední činnost: návštěva", *[c["id"] for c in CHOICES]):
                    self.assertIn(phrase.casefold(), (message + system).casefold())
