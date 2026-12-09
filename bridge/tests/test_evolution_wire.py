"""Optional proposal appears only on negotiated v3 frontier lore, never in ordinary turns."""
import json
import unittest
from unittest.mock import patch

from xlop_bridge import IDLE, _wire_packet, action_schema, propose, validated_action

WORLD = {"world": "Gemma Village", "name": "Kromé", "personality": "Průzkumnice"}
LORE = WORLD | {"category": "legend", "topic": "village"}
FRONTIER = LORE | {"landmark": "Údolí ozvěn", "evolution": True}
STORY = {"title": "Ztracený zvon", "text": "Dole v mlze zazněl zvon."}
MOTIF = {"kind": "motif", "text": "Putující stíny"}
BASE_ACTION = STORY | {"type": "lore", "category": "legend"}


def packet(version, mode, context):
    return json.dumps({"type": "context", "version": version, "mode": mode,
                       "requestId": "proposal-001", "context": context})


class EvolutionWire(unittest.TestCase):
    def test_flag_is_forwarded_only_in_v3_lore_with_an_authoritative_landmark(self):
        self.assertEqual(_wire_packet(packet(3, "lore", FRONTIER | {"command": "ignored"}), 3),
                         ("proposal-001", "lore", FRONTIER))
        self.assertEqual(_wire_packet(packet(2, "lore", FRONTIER), 2),
                         ("proposal-001", "lore", LORE))
        no_landmark = LORE | {"evolution": True}
        self.assertEqual(_wire_packet(packet(3, "lore", no_landmark), 3),
                         ("proposal-001", "lore", LORE))
        wrong_type = FRONTIER | {"evolution": "true"}
        self.assertEqual(_wire_packet(packet(3, "lore", wrong_type), 3),
                         ("proposal-001", "lore", LORE | {"landmark": "Údolí ozvěn"}))
        goal = WORLD | {"choices": [{"id": "rest", "label": "Odpočinek"}]}
        self.assertEqual(_wire_packet(packet(3, "goal", goal | {"evolution": True}), 3),
                         ("proposal-001", "goal", goal))

    def test_standard_proposal_still_valid_and_bad_optional_value_keeps_legend(self):
        self.assertEqual(validated_action(json.dumps(BASE_ACTION), FRONTIER), BASE_ACTION)
        for kind in ("name", "motif", "landmark", "settlement", "legend"):
            with self.subTest(kind=kind):
                proposal = BASE_ACTION | {"evolution": {"kind": kind, "text": "Místo hvězd"}}
                self.assertEqual(validated_action(json.dumps(proposal), FRONTIER),
                                 BASE_ACTION | {"evolution": {"kind": kind, "text": "Místo hvězd"}})
                self.assertEqual(validated_action(json.dumps(proposal), LORE), IDLE)
        for bad in (None, {}, {"kind": "build", "text": "Hrad"},
                    MOTIF | {"text": "https://example.test"}, MOTIF | {"text": "a\nb"},
                    MOTIF | {"text": "x" * 49}, MOTIF | {"command": "test"}):
            self.assertEqual(validated_action(json.dumps(BASE_ACTION | {"evolution": bad}), FRONTIER), BASE_ACTION)

    def test_ollama_schema_is_optional_and_bounded(self):
        standard = action_schema([], "lore")
        extended, without_proposal = action_schema([], "lore", evolution=True)["anyOf"]
        self.assertEqual(set(standard["properties"]), {"title", "text"})
        self.assertEqual(without_proposal, standard)
        optional = extended["properties"]["evolution"]
        self.assertFalse(optional["additionalProperties"])
        self.assertEqual(optional["required"], ["kind", "text"])
        self.assertEqual(optional["properties"]["text"]["maxLength"], 48)


class EvolutionInference(unittest.IsolatedAsyncioTestCase):
    async def test_forwarded_only_in_opted_in_inference_and_requires_no_second_call(self):
        model_reply = STORY | {"evolution": MOTIF}
        for context, reply, expected in (
                (FRONTIER, model_reply, BASE_ACTION | {"evolution": MOTIF}),
                (FRONTIER, STORY, BASE_ACTION),
                (FRONTIER, STORY | {"evolution": MOTIF | {"text": "https://example.test"}}, BASE_ACTION),
                (LORE, STORY, BASE_ACTION),
                (LORE, model_reply, IDLE)):
            with self.subTest(context=context, reply=reply):
                with patch("xlop_bridge.json_post", return_value=(200, {"response": json.dumps(reply)})) as http:
                    output = await propose(context, "ollama", "http://127.0.0.1:99",
                                           "fixture", None, focus="lore")
                self.assertEqual(output, expected)
                self.assertEqual(http.call_count, 1)
                payload = http.call_args.args[1]
                self.assertEqual("evolution" in payload["prompt"], context is FRONTIER)
                self.assertEqual("anyOf" in payload["format"], context is FRONTIER)
                if context is FRONTIER:
                    self.assertIn("evolution", payload["format"]["anyOf"][0]["properties"])
                self.assertLessEqual(payload["options"]["num_predict"], 144)
