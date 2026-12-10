"""Contract tests for the opt-in v3 civilization idea context."""
import json
import unittest
from unittest.mock import patch

from test_imagination_wire import BASIC
from xlop_bridge import IDLE, _wire_packet, propose, validated_action


def packet(value, *, version=3, **other):
    return json.dumps({"type": "context", "requestId": "request-idea-01", "version": version,
                       "mode": "lore", "context": BASIC | {"category": "dream", "topic": "village",
                                                          "civilization": value} | other})


class CivilizationWire(unittest.IsolatedAsyncioTestCase):
    def test_only_small_enum_context_supported(self):
        idea = {"kind": "object", "biome": "snow", "scale": "town"}
        wire = _wire_packet(packet(idea, history=["private"], x=42, regionId="not for model"), 3)
        self.assertEqual(wire[2], BASIC | {"category": "dream", "topic": "village", "civilization": idea})
        for bad in (None, {}, idea | {"name": "extra"}, idea | {"kind": []}, idea | {"biome": "custom"},
                    idea | {"scale": "invent anything"}):
            self.assertIsNone(_wire_packet(packet(bad), 3))
        self.assertIsNone(_wire_packet(packet(idea, version=2), 2))
        self.assertIsNone(_wire_packet(packet(idea, evolution=True), 3))

    async def test_ollama_prompt_and_shape_for_both_concepts(self):
        for kind, word in (("object", "předmět"), ("settlement", "osada")):
            idea = {"kind": kind, "biome": "snow", "scale": "town"}
            story = {"title": "Tichý zvon", "text": "Mohl by přivítat poutníky v závěji."}
            context = _wire_packet(packet(idea), 3)[2]
            expected = {"type": "lore", "category": "dream", **story}
            with patch("xlop_bridge.json_post", return_value=(200, {"response": json.dumps(story)})) as post:
                action = await propose(context, "ollama", "http://127.0.0.1:11434", "gemma3:1b", None, focus="lore")
            self.assertEqual(action, expected)
            self.assertEqual(validated_action(json.dumps(expected | {"text": "Nedokončený úryvek"}), context), IDLE)
            payload = post.call_args.args[1]
            self.assertIn(word, payload["prompt"].lower())
            self.assertIn("sníh", payload["prompt"])
            self.assertNotIn(BASIC["personality"], payload["prompt"])
            self.assertEqual(set(payload["format"]["properties"]), {"title", "text"})
