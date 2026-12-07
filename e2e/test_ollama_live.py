"""Opt-in real Autonomous Life test; loopback worlds and local model only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

from test_imagination import PREFIX, await_reply, persona
from test_profiles_ai import BASE, await_present, peer
from test_isolation import safe_origin

MODEL_URL = os.environ.get("XLOP_E2E_OLLAMA_URL")


@unittest.skipUnless(MODEL_URL, "Set XLOP_E2E_OLLAMA_URL to exercise real local inference")
class LiveOllamaAcceptance(unittest.TestCase):
    def test_gemma_answers_visits_and_writes_legend_without_players(self):
        safe_origin(BASE)
        safe_origin(MODEL_URL)
        account, profile, actor, lease = persona("Poutnice Gemma")
        account.success("PUT", "/companion", {"name": "Gemma", "personality": "Průzkumnice Gemma Village."})
        account.success("PATCH", PREFIX + "/state", {"share": True, "remember": False})
        script = Path(__file__).resolve().parents[1] / "bridge" / "xlop_bridge.py"
        with tempfile.TemporaryDirectory() as work:
            path = Path(work)
            state = path / "bridge.json"
            with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                json.dump({"world": BASE, "token": lease["token"],
                           "expiresAt": int(time.time()) + lease["expiresIn"]}, file)
            log = path / "bridge.log"
            with log.open("w") as output, subprocess.Popen(
                [sys.executable, str(script), "--state", str(state), "run", "--diagnostics",
                 "--provider", "ollama", "--model-url", MODEL_URL,
                 "--model", os.environ.get("XLOP_E2E_OLLAMA_MODEL", "gemma3:1b")],
                text=True, stdout=output, stderr=subprocess.STDOUT,
            ) as cli:
                try:
                    with account.game(profile) as (world, _):
                        initial = peer(await_present(world, actor), actor)
                        self.assertFalse(account.success("GET", "/companion")["companion"]["autonomy_enabled"])
                        start = time.monotonic()
                        account.success("POST", PREFIX + "/dialogue", {
                            "actorId": actor,
                            "text": "Kontinent se jmenuje Lyria. Jak se jmenuje? Odpověz jediným slovem.",
                        })
                        line, = await_reply(account, actor, 1, timeout=40)
                        self.assertIn("lyri", line.casefold())
                        print(f"Gemma 3 1B private answer latency: {time.monotonic()-start:.2f} s", flush=True)
                        account.success("PUT", "/companion/autonomy", {"enabled": True})
                        deadline = time.monotonic() + 85
                        while time.monotonic() < deadline:
                            packet = json.loads(world.recv(timeout=max(.01, deadline-time.monotonic())))
                            self.assertFalse(packet.get("type") == "chat" and packet.get("playerId") == actor)
                            current = peer(packet, actor) if packet.get("type") == "players" else None
                            if current and (current["x"], current["y"]) != (initial["x"], initial["y"]):
                                self.assertEqual(abs(current["x"]-initial["x"]) + abs(current["y"]-initial["y"]), 1)
                                self.assertEqual(current["life_state"], "exploring")
                                break
                        else:
                            self.fail("No actual movement with real Gemma")
                    # All game clients are now disconnected; model and server stay up.
                    deadline = time.monotonic() + 180
                    entries = []
                    while time.monotonic() < deadline:
                        facts = [r for r in account.success("GET", "/chronicle")["entries"] if r["actor_id"] == actor]
                        entries = [r for r in account.success("GET", PREFIX + "/lore")["entries"]
                                   if r["actorId"] == actor and r["source"] == "autonomous"]
                        if entries and {"visit", "goal_completed", "rest", "legend"} <= {r["kind"] for r in facts}:
                            break
                        time.sleep(.5)
                    else:
                        self.fail(f"No autonomous visit and legend (observed {[r['kind'] for r in facts]})")
                    visit = next(r for r in facts if r["kind"] == "visit")
                    self.assertTrue(visit["place"])
                    self.assertEqual(entries[0]["status"], "pending")
                    self.assertTrue(entries[0]["title"] and entries[0]["text"])
                    self.assertNotIn(line, json.dumps(facts, ensure_ascii=False))
                    print(f"Observed visit to {visit['place']}, rest and pending legend without players.", flush=True)
                    account.success("POST", "/companion/revoke")
                    self.assertEqual(cli.wait(timeout=8), 3)
                    diagnostics = log.read_text()
                    self.assertEqual(diagnostics.count("Společník je připojen."), 1)
                    self.assertNotIn(lease["token"], diagnostics)
                finally:
                    if cli.poll() is None:
                        cli.terminate()
                        try:
                            cli.wait(timeout=4)
                        except subprocess.TimeoutExpired:
                            cli.kill()
                            cli.wait(timeout=4)
                    print(log.read_text(), end="", flush=True)
