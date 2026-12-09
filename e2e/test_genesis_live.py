"""Opt-in CPU Gemma regression: a real server-directed trip east of the village."""
import asyncio
import json
import os
import socket
import time
import unittest

from websockets.sync.client import connect

from test_genesis import gateway_route
from test_imagination import PREFIX, persona
from test_isolation import safe_origin
from test_life import local_bridge, result, task
from test_multiplayer import BASE, WS_URL, send, wait_message
from test_profiles_ai import peer

MODEL_URL = os.environ.get("XLOP_E2E_OLLAMA_URL")


@unittest.skipUnless(MODEL_URL, "Set XLOP_E2E_OLLAMA_URL for a real local Gemma")
class GenesisLiveOllama(unittest.TestCase):
    def test_real_model_discovers_east_and_failure_leaves_game_online(self):
        from bridge.xlop_bridge import origin, propose

        safe_origin(BASE)
        safe_origin(MODEL_URL)
        endpoint = origin(MODEL_URL, provider=True)
        model = os.environ.get("XLOP_E2E_OLLAMA_MODEL", "gemma3:1b")
        account, profile, actor, lease = persona("Průzkumnice")
        self.addCleanup(account.success, "POST", "/companion/revoke")
        account.success("PATCH", PREFIX + "/state", {"share": True, "remember": False})
        profile_id = profile["id"]
        with connect(WS_URL, origin=BASE, proxy=None,
                     additional_headers={"Cookie": account.cookie_header()}, open_timeout=5) as owner:
            send(owner, type="join", genesis=True)
            wait_message(owner, "welcome")
            for key, x, y in gateway_route()[:-2]:
                dx, dy = {"ArrowRight": (1, 0), "ArrowLeft": (-1, 0),
                          "ArrowDown": (0, 1), "ArrowUp": (0, -1)}[key]
                send(owner, type="move", dx=dx, dy=dy)
                wait_message(owner, "players", when=lambda p: (
                    peer(p, profile_id)["x"], peer(p, profile_id)["y"]) == (x, y))
                time.sleep(.135)
            with local_bridge(lease) as bridge:
                wait_message(owner, "players", when=lambda p: peer(p, actor) is not None)
                # The bridge has acquired its actual spawn in the gate vicinity.
                owner.close()
                account.success("PUT", "/companion/autonomy", {"enabled": True})
                turn = task(bridge, "goal", timeout=12)
                eligible = {entry["id"] for entry in turn["context"]["choices"] if entry["id"].startswith("g_")}
                self.assertTrue(eligible)
                action = asyncio.run(propose(turn["context"], "ollama", endpoint, model, None, focus="goal"))
                self.assertIn(action.get("goal_id"), eligible, f"Gemma chose {action!r}")
                self.assertEqual(result(bridge, turn, action), "applied")
                lore = task(bridge, "lore", timeout=95)
                self.assertTrue(lore["context"]["landmark"].startswith("Východní kraj"))
                draft = asyncio.run(propose(lore["context"], "ollama", endpoint, model, None, focus="lore"))
                self.assertEqual(draft["type"], "lore")
                self.assertEqual(result(bridge, lore, draft), "applied")
                facts = account.success("GET", "/chronicle")["entries"]
                self.assertTrue(any(r["actor_id"] == actor and r["kind"] == "visit" and
                                    r["place"] == lore["context"]["landmark"] for r in facts))
                # Use a reserved local TCP port without a listening model: real
                # connection failure, no arbitrary external request.
                account.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Jsi na východě?"})
                dialogue = task(bridge, "dialogue", timeout=10)
                with socket.socket() as vacant:
                    vacant.bind(("127.0.0.1", 0))
                    unavailable = f"http://127.0.0.1:{vacant.getsockname()[1]}"
                    idle = asyncio.run(propose(dialogue["context"], "ollama", unavailable, model, None,
                                               focus="dialogue"))
                self.assertEqual(idle, {"type": "idle"})
                self.assertEqual(result(bridge, dialogue, idle), "idle")
                with connect(WS_URL, origin=BASE, proxy=None, open_timeout=5) as guest:
                    send(guest, type="join", nickname="Poutnik", genesis=True)
                    welcome = wait_message(guest, "welcome")
                    self.assertGreaterEqual(peer(welcome, actor)["x"], 30)
                    region = wait_message(guest, "region", when=lambda p: bool(p["region"].get("discovered")))
                    self.assertIn("suggestedName", region["region"])
                    self.assertNotIn("name", region["region"])
                    send(guest, type="chat", text="Vesnice žije i bez modelu.")
                    wait_message(guest, "chat", when=lambda p: p["text"] == "Vesnice žije i bez modelu.")
                print(f"Gemma visited {lore['context']['landmark']} without players, then recorded a pending legend.", flush=True)
