"""Loopback, no-inference idle and goal-validation regressions for Bridge v3."""
import asyncio
from contextlib import redirect_stdout
import io
import json
import time
import unittest
from unittest.mock import patch

from websockets.asyncio.server import serve

from xlop_bridge import BRIDGE_V3, IDLE, Diagnostics, LocalTurns, Revoked, _wire_packet, propose, run
from test_imagination_wire import BASIC, DIALOGUE, DREAM, SCENE, TOKEN, context

OPTIONS = [
    {"id": "square", "label": "Prozkoumat náměstí"},
    {"id": "rest", "label": "Odpočinek"},
]
GOAL = BASIC | {"choices": OPTIONS}


def v3(mode, data, rid="request-001"):
    return context(mode, data, rid) | {"version": 3}


class GoalWire(unittest.TestCase):
    def test_goal_boundaries_and_version(self):
        packet = v3("goal", GOAL | {"history": DIALOGUE, "token": TOKEN})
        self.assertEqual(_wire_packet(json.dumps(packet), 3), ("request-001", "goal", GOAL))
        self.assertIsNone(_wire_packet(json.dumps(packet | {"version": 2}), 2))
        self.assertIsNone(_wire_packet(json.dumps(v3("scene", SCENE)), 3))
        self.assertEqual(_wire_packet(json.dumps(v3("dialogue", DIALOGUE)), 3)[1], "dialogue")
        malformed = (
            [], "rest", OPTIONS * 9, OPTIONS + [OPTIONS[0]], [{}],
            [{"id": "a" * 33, "label": "x"}], [{"id": "https://x", "label": "x"}],
            [{"id": "x", "label": "a" * 65}], [{"id": "x", "label": "line\nbreak"}],
            [OPTIONS[0] | {"private": TOKEN}],
        )
        for choices in malformed:
            with self.subTest(choices=choices):
                packet = v3("goal", GOAL | {"choices": choices})
                self.assertIsNone(_wire_packet(json.dumps(packet), 3))


class GoalModel(unittest.IsolatedAsyncioTestCase):
    async def test_only_v3_bounded_landmark_enters_lore_prompt(self):
        landmark = "Náměstí"
        proposal = {"title": "Známý zvon", "text": "Zvony přivolaly Kromé."}
        packet = v3("lore", DREAM | {"landmark": landmark, "history": DIALOGUE})
        parsed = _wire_packet(json.dumps(packet), 3)
        self.assertEqual(parsed[2], DREAM | {"landmark": landmark})
        self.assertEqual(_wire_packet(json.dumps(packet | {"version": 2}), 2)[2], DREAM)
        with patch("xlop_bridge.json_post", return_value=(200, {"response": json.dumps(proposal)})) as http:
            action = await propose(parsed[2], "ollama", "http://127.0.0.1:99",
                                   "fixture", None, focus="lore")
        self.assertEqual(action, {"type": "lore", "category": "dream", **proposal})
        payload = http.call_args.args[1]
        self.assertIn(landmark, payload["prompt"])
        self.assertNotIn(DIALOGUE["history"][0]["text"], payload["prompt"])
        for value in (None, " ", "z" * 65, "Ř\nád", [landmark]):
            bad = v3("lore", DREAM | {"landmark": value})
            self.assertIsNone(_wire_packet(json.dumps(bad), 3))

    async def test_v1_v2_quiet_fallback_moves_without_model_or_ping_pong(self):
        with patch("xlop_bridge.json_post") as call:
            turns = LocalTurns("ollama", "http://127.0.0.1:99", "unused", None, None)
            self.assertEqual(await turns(SCENE), {"type": "move", "dx": 0, "dy": 1})
            again = SCENE | {"y": 3, "exits": [{"dx": 0, "dy": -1}]}
            for _ in range(10):
                self.assertEqual(await turns(again, mode="scene"), IDLE)
            self.assertEqual(await turns(again | {"exits": [{"dx": 1, "dy": 0}]}, mode="scene"),
                             {"type": "move", "dx": 1, "dy": 0})
            call.assert_not_called()

    async def test_rejects_non_offered_goal_even_after_schema_response(self):
        url = "http://127.0.0.1:99"
        with patch("xlop_bridge.json_post", return_value=(200, {"response": '{"goal_id":"rest"}'})) as http:
            rest_first = GOAL | {"choices": list(reversed(OPTIONS))}
            action = await propose(rest_first, "ollama", url, "fixture", None, focus="goal")
        self.assertEqual(rest_first["choices"][0]["id"], "rest")
        payload = http.call_args.args[1]
        self.assertEqual(action, {"type": "goal", "goal_id": "rest"})
        self.assertEqual(payload["format"]["properties"]["goal_id"]["enum"], ["square", "rest"])
        self.assertEqual(payload["options"]["num_predict"], 48)
        self.assertFalse(payload["format"]["additionalProperties"])
        self.assertEqual(json.loads(payload["prompt"]), OPTIONS)
        self.assertNotIn(TOKEN, str(payload))
        for raw in ('{"goal_id":"elsewhere"}', '{"goal_id":"square","goal_id":"rest"}',
                    '{"goal_id":"rest","type":"goal"}', '{"goal_id":["rest"]}',
                    '{"goal_id":"rest","dx":-1}', '{"goal_id":"rest"'):
            with self.subTest(raw=raw):
                with patch("xlop_bridge.json_post", return_value=(200, {"response": raw})):
                    self.assertEqual(await propose(GOAL, "ollama", url, "fixture", None,
                                                   focus="goal"), IDLE)

    async def test_connects_v3_and_handles_only_server_driven_tasks_and_own_results(self):
        diagnostics = Diagnostics(verbose=True)
        output = io.StringIO()
        seen = []

        async def route(socket):
            self.assertEqual(socket.subprotocol, BRIDGE_V3)
            await socket.send(json.dumps(v3("scene", SCENE, "unsupported-001")))
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(socket.recv(), 0.05)
            for i, (mode, turn, expected) in enumerate((
                ("goal", GOAL, "goal"), ("dialogue", DIALOGUE, "chat"), ("lore", DREAM, "lore"),
            )):
                rid = f"request-0{i:02}"
                await socket.send(json.dumps(v3(mode, turn | {"session": TOKEN}, rid)))
                data = json.loads(await asyncio.wait_for(socket.recv(), 1))
                self.assertEqual(data["requestId"], rid)
                self.assertEqual(data["action"]["type"], expected)
                # Unknown reason remains opaque and a replay or unknown id is ignored.
                for reply_id, status, reason in ((rid, "applied", "applied" if i else TOKEN),
                                                  (rid, "rejected", "rate_limit"),
                                                  ("unsent-rid", "rejected", "invalid")):
                    await socket.send(json.dumps({"type": "result", "requestId": reply_id,
                                                  "status": status, "reason": reason}))
            await socket.close(code=4403)

        async def adapter(data, *, mode):
            seen.append((mode, data))
            return await propose(data, "mock", None, None, None, focus=mode)

        async with serve(route, "127.0.0.1", 0, subprotocols=[BRIDGE_V3]) as server:
            state = {"world": f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}",
                     "token": TOKEN, "expiresAt": int(time.time()) + 15}
            with redirect_stdout(output), self.assertRaises(Revoked):
                await asyncio.wait_for(run(state, adapter, diagnostics), 3)
        self.assertEqual(seen, [("goal", GOAL), ("dialogue", DIALOGUE), ("lore", DREAM)])
        self.assertEqual(diagnostics.server_counts, {"applied": 3})
        self.assertIn("AI server status=applied reason=applied", output.getvalue())
        for secret in (TOKEN, "request-000", "Paprsek", "Lyrie"):
            self.assertNotIn(secret, output.getvalue())
