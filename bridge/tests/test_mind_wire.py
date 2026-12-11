"""An optional versioned feature, with bounds and unchanged legacy prompts."""
from contextlib import redirect_stdout
import io
import json
import unittest
from unittest.mock import patch

from xlop_bridge import Diagnostics, IDLE, LocalTurns, _wire_packet, propose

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
                for phrase in ("únava 92/100", "zvědavost 81/100", "kontakt 44/100",
                               "všechny možnosti jsou dobrovolné", *[c["id"] for c in CHOICES]):
                    self.assertIn(phrase.casefold(), (message + system).casefold())

    async def test_order_matches_enum_and_rotates_without_dropping_choices(self):
        adapter = LocalTurns("ollama", "http://127.0.0.1:99", "fixture", None, None)
        context = CONTEXT | {"mind": NEEDS}
        data = {"done": True, "response": '{"goal_id":"rest"}'}
        ids = [c["id"] for c in CHOICES]
        with patch("xlop_bridge.json_post", return_value=(200, data)) as call:
            for i in range(len(CHOICES) + 1):
                self.assertEqual(await adapter(context, mode="goal"), {"type": "goal", "goal_id": "rest"})
                payload = call.call_args.args[1]
                enum = payload["format"]["properties"]["goal_id"]["enum"]
                self.assertEqual(list(json.loads(payload["prompt"].split("\nMožnosti: ", 1)[1])), enum)
                slot = i % len(ids)
                self.assertEqual(enum, ids[slot:] + ids[:slot])
                self.assertEqual(payload["options"]["num_predict"], 48)
            self.assertEqual(call.await_count, len(CHOICES) + 1)
        self.assertEqual(context["choices"], CHOICES)

    async def test_old_bridge_goals_hold_legacy_order_without_advancing_rotation(self):
        adapter = LocalTurns("ollama", "http://127.0.0.1:99", "fixture", None, None)
        with patch("xlop_bridge.json_post",
                   return_value=(200, {"done": True, "response": '{"goal_id":"rest"}'})) as call:
            result = await adapter(CONTEXT, mode="goal")
        self.assertEqual(result["goal_id"], "rest")
        self.assertEqual(call.call_args.args[1]["format"]["properties"]["goal_id"]["enum"],
                         ["wait", "north_path", "rest"])
        self.assertEqual(adapter.mind_rotation, 0)

    async def test_history_does_not_repeat_a_goal_label_and_never_uses_last_to_filter(self):
        inputs = []
        context = CONTEXT | {"choices": CHOICES[:2]}
        for last in ("rest", "visit", None):
            for picked in ("rest", "wait"):
                data = {"done": True, "response": json.dumps({"goal_id": picked})}
                needs = {"scores": NEEDS["scores"] | {"fatigue": 0, "curiosity": 100}, "last": last}
                with patch("xlop_bridge.json_post", return_value=(200, data)) as call:
                    result = await propose(context | {"mind": needs}, "ollama", "http://127.0.0.1:99",
                                           "fixture", None, focus="goal", mind_rotation=1)
                self.assertEqual(result, {"type": "goal", "goal_id": picked})
                self.assertEqual(call.await_count, 1)
                payload = call.call_args.args[1]
                inputs.append((payload["system"], payload["prompt"]))
                self.assertEqual(payload["format"]["properties"]["goal_id"]["enum"], ["wait", "rest"])
        self.assertEqual(len(set(inputs)), 1)

    async def test_opt_in_diagnostics_never_logs_dynamic_labels_ids_or_raw_output(self):
        diagnostics, out = Diagnostics(verbose=True), io.StringIO()
        offer = {"id": "e_secret_site", "label": "Privátní štítek"}
        with redirect_stdout(out), patch("xlop_bridge.json_post", return_value=(200, {
                "done": True, "response": '{"goal_id":"e_secret_site"}'})):
            await propose(CONTEXT | {"mind": NEEDS, "choices": [*CHOICES[:2], offer]}, "ollama",
                          "http://127.0.0.1:99", "fixture", None, diagnostics, focus="goal")
        self.assertIn("offered=rest,wait,visit selected=visit count=1", out.getvalue())
        self.assertNotIn(offer["id"], out.getvalue())
        self.assertNotIn(offer["label"], out.getvalue())
