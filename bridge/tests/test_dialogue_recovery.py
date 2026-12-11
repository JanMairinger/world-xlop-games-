"""Private dialogue recovery: no shared state, storage changes or provider extensions."""
import asyncio
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
import unittest
from unittest.mock import patch

from xlop_bridge import IDLE, MODEL_TOKENS, Diagnostics, LocalTurns, _wire_packet, propose

BASIC = {"world": "Echo", "name": "Gemma", "personality": "Průvodkyně: na obloze plují stříbrné mraky."}
QUESTIONS = ("Kolik dní má rok?", "Kolik satelitů má planeta?", "Popiš noční oblohu.")
URL = "http://127.0.0.1:99"


def thread(questions=QUESTIONS, replies=("365.", " ３６５ ")):
    return BASIC | {"history": [
        {"role": role, "text": text} for role, text in
        zip(("human", "ai", "human", "ai", "human"),
            (questions[0], replies[0], questions[1], replies[1], questions[2]))
    ]}


def response(text, provider="ollama"):
    content = json.dumps({"type": "chat", "text": text}, ensure_ascii=False)
    if provider == "ollama":
        return 200, {"done": True, "response": content}
    return 200, {"choices": [{"message": {"content": content}, "finish_reason": "stop"}]}


async def dialogue(data, provider="ollama", diagnostics=None):
    return await propose(data, provider, URL, "fixture", None, diagnostics, focus="dialogue")


class DialogueRecovery(unittest.IsolatedAsyncioTestCase):
    async def test_recovers_for_both_providers_under_same_limits_and_preserves_identity(self):
        for provider in ("ollama", "llamacpp"):
            with self.subTest(provider=provider):
                historical = thread()
                before = deepcopy(historical)
                transcript = io.StringIO()
                diagnostics = Diagnostics(verbose=True)
                def answer(text):
                    return response(text, provider)
                with patch("xlop_bridge.json_post", side_effect=[answer("365!"), answer("Svítí stříbrné mraky.")]) as http:
                    with redirect_stdout(transcript):
                        self.assertEqual(await dialogue(historical, provider, diagnostics),
                                         {"type": "chat", "text": "Svítí stříbrné mraky."})
                self.assertEqual(historical, before)
                self.assertEqual(http.await_count, 2)
                first, second = http.call_args_list
                self.assertGreater(first.kwargs["timeout"], second.kwargs["timeout"])
                self.assertLessEqual(first.kwargs["timeout"], 20)
                endpoint = "/api/generate" if provider == "ollama" else "/v1/chat/completions"
                self.assertEqual([x.args[0] for x in (first, second)], [URL + endpoint] * 2)
                a, b = [x.args[1] for x in (first, second)]
                self.assertFalse(a["stream"] or b["stream"])
                if provider == "ollama":
                    original, fresh = [x["prompt"] for x in (a, b)]
                    self.assertEqual(a["format"], b["format"])
                    token_budget = sum(x["options"]["num_predict"] for x in (a, b))
                else:
                    original, fresh = [x["messages"][1]["content"] for x in (a, b)]
                    token_budget = sum(x["max_tokens"] for x in (a, b))
                self.assertEqual(token_budget, MODEL_TOKENS)
                self.assertEqual(json.loads(original), before)
                self.assertEqual(json.loads(fresh), BASIC | {"history": before["history"][-1:]})
                self.assertIn("reason=dialogue_recovered", transcript.getvalue())
                for private in (*BASIC.values(), QUESTIONS[-1], "365", "Svítí"):
                    self.assertNotIn(private, transcript.getvalue())

    async def test_legitimate_counts_confirmations_and_repeated_questions_do_not_retry(self):
        for label, questions, text in (
            ("legitimate equal counts", ("Kolik má vchodů?", "Kolik dní?", "Kolik má mostů?"), "365"),
            ("English counts", ("Who is there?", "Count the trees.", "How many doors?"), "365"),
            ("confirmation", ("Jdeme dál?", "Jsi hotová?", "Souhlasíš?"), "Ano"),
            ("same question", ("Jaká je barva lesa?", "Kde je strom?", "Jaká je barva lesa!"), "Modrá"),
            ("explicit repetition", ("Kde žiješ?", "Kdo tu vládne?", "Zopakuj své jméno."), "Echo"),
            ("paraphrase", ("Jaká je vlastně barva nebe?", "Kde je strom?", "Jaká je barva nebe?"), "Modrá"),
        ):
            with self.subTest(label=label), patch("xlop_bridge.json_post", return_value=response(text)) as http:
                self.assertEqual(await dialogue(thread(questions, (text, text))), {"type": "chat", "text": text})
                self.assertEqual(http.await_count, 1)
                self.assertEqual(http.call_args.args[1]["options"]["num_predict"], MODEL_TOKENS)

    async def test_short_string_repeat_recovers_even_if_question_mentions_that_string(self):
        case = thread(("Kdo tě provází?", "Jak zní pojmenování hvězdy?", "Popiš dvůr u domu Echo."),
                      ("Echo", "Echo."))
        with patch("xlop_bridge.json_post", side_effect=[response("echo!"), response("Dvorem prochází vítr.")]) as http:
            self.assertEqual((await dialogue(case))["text"], "Dvorem prochází vítr.")
            self.assertEqual(http.await_count, 2)

    async def test_exhausted_repeat_invalid_and_timeout_fall_back_to_idle(self):
        for retry in (response("365"), response("99"), (200, {"response": '{"type":"move","dx":0,"dy":1}'}),
                      TimeoutError(), (503, None), response("x" * 141)):
            with self.subTest(retry=retry), patch("xlop_bridge.json_post",
                                                side_effect=[response("365"), retry]) as http:
                self.assertEqual(await dialogue(thread()), IDLE)
                self.assertEqual(http.await_count, 2)

    async def test_shared_time_budget_and_cancellation_during_retry(self):
        async def late(*args, **kwargs):
            await asyncio.sleep(.2)
            return response("Připraveno.")
        with patch("xlop_bridge.MODEL_TIMEOUT", .04), patch("xlop_bridge.json_post",
                side_effect=[response("365"), TimeoutError()]) as http:
            self.assertEqual(await dialogue(thread()), IDLE)
            self.assertEqual(http.await_count, 2)
        async def timed_provider(*args, **kwargs):
            if http.await_count == 1:
                return response("365")
            return await late()
        with patch("xlop_bridge.MODEL_TIMEOUT", .04), patch("xlop_bridge.json_post", side_effect=timed_provider) as http:
            self.assertEqual(await dialogue(thread()), IDLE)
            self.assertEqual(http.await_count, 2)
        entered, exited = asyncio.Event(), asyncio.Event()
        async def pending(*args, **kwargs):
            if http.await_count == 1:
                return response("365")
            entered.set()
            try:
                await asyncio.Future()
            finally:
                exited.set()
        with patch("xlop_bridge.json_post", side_effect=pending) as http:
            turn = asyncio.create_task(dialogue(thread()))
            await asyncio.wait_for(entered.wait(), 1)
            turn.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await turn
            self.assertTrue(exited.is_set())
            self.assertEqual(http.await_count, 2)

    async def test_scoped_histories_even_on_one_bridge_and_no_retry_for_legitimate_new_reply(self):
        other = {"world": "Echo", "name": "Gemma", "personality": BASIC["personality"],
                 "history": [{"role": "human", "text": "Kolik dní má jeden rok?"}]}
        first, second = [_wire_packet(json.dumps({"type": "context", "version": 3, "mode": "dialogue",
                         "context": ctx, "requestId": f"request-{i}"}), 3)[2]
                          for i, ctx in enumerate((thread(), other))]
        bridge = LocalTurns("ollama", URL, "fixture", None, None)
        with patch("xlop_bridge.json_post", side_effect=[response("365"), response("Modrý soumrak."),
                response("365"), response("Stříbrné hvězdy.")]) as http:
            self.assertEqual((await bridge(first, mode="dialogue"))["text"], "Modrý soumrak.")
            self.assertEqual((await bridge(second, mode="dialogue"))["text"], "365")
            self.assertEqual((await bridge(first, mode="dialogue"))["text"], "Stříbrné hvězdy.")
            self.assertEqual(http.await_count, 4)
            self.assertEqual(json.loads(http.call_args_list[2].args[1]["prompt"]), other)
