"""Opt-in short-turn Ollama settings, independent from the world protocol."""
from contextlib import redirect_stderr
import io
import json
import unittest
from unittest.mock import patch

from test_dialogue_recovery import BASIC, URL, response, thread
from xlop_bridge import IDLE, MODEL_TOKENS, LocalTurns, OllamaModel, main, propose

GEMMA4 = OllamaModel("gemma4:e2b", disable_thinking=True)
ACTIVE = BASIC | {
    "choices": [{"id": "north_path", "label": "Severní pěšina"}, {"id": "pond", "label": "Rybník"}],
    "mind": {"scores": {"curiosity": 70, "creativity": 40, "social": 20, "safety": 0, "fatigue": 0},
             "last": "visit"},
}


def ollama(body, **meta):
    return 200, {"done": True, "done_reason": "stop", "response": json.dumps(body), **meta}


class ThinkingPayload(unittest.IsolatedAsyncioTestCase):
    async def test_off_is_top_level_for_goal_dialogue_and_lore_and_keeps_model_name(self):
        for focus, ctx, reply, want in (
            ("goal", ACTIVE, {"goal_id": "north_path"}, "goal"),
            ("dialogue", thread(replies=("Jaro.", "Léto.")), {"type": "chat", "text": "Dnes je jasno."}, "chat"),
            ("lore", BASIC | {"category": "legend", "topic": "krome"},
             {"title": "Kamenná píseň", "text": "Na kopci zpívaly kameny."}, "lore"),
        ):
            with self.subTest(focus=focus), patch("xlop_bridge.json_post", return_value=ollama(reply)) as http:
                adapter = LocalTurns("ollama", URL, GEMMA4, None, None)
                action = await adapter(ctx, mode=focus)
                self.assertEqual(action["type"], want)
                self.assertEqual(http.await_count, 1)
                args = http.call_args.args
                self.assertEqual(args[0], URL + "/api/generate")
                self.assertIs(args[1]["think"], False)
                self.assertNotIn("think", args[1]["options"])
                self.assertIs(args[1]["stream"], False)
                self.assertIn("format", args[1])
                self.assertEqual(args[1]["model"], "gemma4:e2b")
                if focus == "goal":
                    self.assertEqual(args[1]["options"]["num_predict"], 48)
                    self.assertEqual(set(args[1]["format"]["properties"]["goal_id"]["enum"]), {"north_path", "pond"})

    async def test_default_omits_field_including_on_gemma4_and_llamacpp(self):
        for driver, model in (("ollama", "gemma3:1b"), ("ollama", "gemma4:e2b"), ("llamacpp", "local")):
            reply = (ollama({"goal_id": "north_path"}) if driver == "ollama" else
                     (200, {"choices": [{"message": {"content": '{"goal_id":"north_path"}'}}]}))
            with self.subTest(driver=driver, model=model), patch("xlop_bridge.json_post", return_value=reply) as http:
                self.assertEqual((await propose(ACTIVE, driver, URL, model, None, focus="goal"))["type"], "goal")
                self.assertNotIn("think", http.call_args.args[1])
                self.assertEqual(http.call_args.args[1]["model"], model)
                if driver == "llamacpp":
                    self.assertEqual(http.call_args.args[0], URL + "/v1/chat/completions")

    async def test_off_survives_existing_dialogue_recovery_total_budget_and_deadline(self):
        with patch("xlop_bridge.json_post", side_effect=[response("365"), response("Mraky jsou stříbrné.")]) as http:
            action = await propose(thread(), "ollama", URL, GEMMA4, None, focus="dialogue")
        self.assertEqual(action, {"type": "chat", "text": "Mraky jsou stříbrné."})
        self.assertEqual(http.await_count, 2)
        first, retry = http.call_args_list
        bodies = [c.args[1] for c in (first, retry)]
        self.assertTrue(all(b["think"] is False for b in bodies))
        self.assertEqual(sum(b["options"]["num_predict"] for b in bodies), MODEL_TOKENS)
        self.assertLessEqual(retry.kwargs["timeout"], first.kwargs["timeout"])
        self.assertEqual(bodies[0]["format"], bodies[1]["format"])

    async def test_truncated_thinking_and_forbidden_rest_never_become_actions(self):
        valid_looking = '{"goal_id":"north_path"}'
        for data in (
            {"done": True, "done_reason": "length", "response": "", "thinking": valid_looking},
            {"done": True, "done_reason": "length", "response": valid_looking},
            {"done": True, "done_reason": "stop", "response": "", "thinking": valid_looking},
            {"done": True, "response": '{"goal_id":"rest"}'},
        ):
            with self.subTest(data=data), patch("xlop_bridge.json_post", return_value=(200, data)) as http:
                self.assertEqual(await propose(ACTIVE, "ollama", URL, GEMMA4, None, focus="goal"), IDLE)
                self.assertEqual(http.await_count, 1)


class ThinkingCLI(unittest.TestCase):
    def test_explicit_choice_reuses_state_loader_without_pairing(self):
        for flags, model, expected in (([], "gemma3:1b", "gemma3:1b"),
                                       (["--ollama-thinking", "off"], "gemma4:e2b", GEMMA4)):
            with self.subTest(model=model), patch("xlop_bridge.load_state", return_value={}) as load, \
                    patch("xlop_bridge.pair") as pair, patch("xlop_bridge.run") as run:
                self.assertEqual(main(["--state", "/fixture/bridge.json", "run", "--model", model, *flags]), 0)
                self.assertEqual(str(load.call_args.args[0]), "/fixture/bridge.json")
                self.assertEqual(run.await_args.args[1].model, expected)
                pair.assert_not_called()

    def test_reject_explicit_ollama_setting_for_other_providers_before_loading_state(self):
        for driver in ("llamacpp", "mock"):
            with self.subTest(driver=driver), redirect_stderr(io.StringIO()), patch("xlop_bridge.load_state") as load:
                self.assertEqual(main(["run", "--provider", driver, "--ollama-thinking", "off"]), 1)
                load.assert_not_called()
