"""Opt-in live model + game smoke. Run only on a disposable loopback world."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from test_profiles_ai import AccountClient, BASE, await_present, peer
from test_isolation import safe_origin

MODEL_URL = os.environ.get("XLOP_E2E_OLLAMA_URL")


@unittest.skipUnless(MODEL_URL, "Set XLOP_E2E_OLLAMA_URL to exercise real local inference")
class LiveOllamaAcceptance(unittest.TestCase):
    def test_gemma_walks_talks_and_stops_after_revoke(self):
        # Break immediately if the operator points the test at a remote world.
        safe_origin(BASE)
        safe_origin(MODEL_URL)
        account = AccountClient()
        _, profile = account.register("Svědek živé Gemmy")
        actor = account.companion("Gemma")
        account.success("PUT", "/companion", {
            "personality": "Průvodkyně. Ráda chodíš po vesnici a krátce česky zdravíš.",
        })
        lease = AccountClient().success("POST", "/bridge/exchange", {"code": account.pair()}, origin=None)
        script = Path(__file__).resolve().parents[1] / "bridge" / "xlop_bridge.py"
        with tempfile.TemporaryDirectory() as work:
            state = Path(work) / "bridge.json"
            with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                json.dump({"world": BASE, "token": lease["token"],
                           "expiresAt": int(time.time()) + lease["expiresIn"]}, file)
            with account.game(profile) as (world, _):
                with subprocess.Popen(
                    [sys.executable, str(script), "--state", str(state), "run", "--diagnostics",
                     "--provider", "ollama", "--model-url", MODEL_URL,
                     "--model", os.environ.get("XLOP_E2E_OLLAMA_MODEL", "gemma3:1b")],
                    text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                ) as cli:
                    seen = set()
                    try:
                        actor_id = actor["id"]
                        initial = peer(await_present(world, actor_id), actor_id)
                        position = (initial["x"], initial["y"])
                        until = time.monotonic() + 85
                        while len(seen) < 2:
                            remaining = until - time.monotonic()
                            if remaining <= 0:
                                break
                            try:
                                packet = json.loads(world.recv(timeout=remaining))
                            except TimeoutError:
                                break
                            if packet.get("type") == "players":
                                current = peer(packet, actor_id)
                                if current and (current["x"], current["y"]) != position:
                                    seen.add("move")
                            if packet.get("type") == "chat" and packet.get("playerId") == actor_id:
                                self.assertEqual(packet["kind"], "ai")
                                self.assertTrue(1 <= len(packet["text"]) <= 140)
                                seen.add("chat")
                        account.success("POST", "/companion/revoke")
                        await_present(world, actor_id, False)
                        log, _ = cli.communicate(timeout=6)
                        # Diagnostics have no generated lines or credentials.
                        print(log, end="", flush=True)
                        self.assertEqual(cli.returncode, 3)
                        self.assertEqual(log.count("Společník je připojen."), 1)
                        self.assertEqual(seen, {"move", "chat"})
                    finally:
                        if cli.poll() is None:
                            cli.kill()
                            cli.communicate(timeout=4)
