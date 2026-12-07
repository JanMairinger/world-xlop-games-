"""Opt-in real Gemma smoke: world events, private dialogue, and manual canon review."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
import tempfile
import time
import unittest
from urllib.request import build_opener, ProxyHandler, Request

from test_imagination import ADMIN_FILE, PREFIX, admin_account, await_lore, await_reply, persona
from test_isolation import safe_origin
from test_multiplayer import RESTART, wait_message
from test_profiles_ai import BASE, await_present, peer

OLLAMA = os.getenv("XLOP_E2E_OLLAMA_URL")


@unittest.skipUnless(OLLAMA and ADMIN_FILE, "Opt in with a local Ollama and a synthetic world admin")
class LiveHallucinationAcceptance(unittest.TestCase):
    def test_gemma_replies_remembers_moves_and_proposes_legend(self):
        model_url = safe_origin(OLLAMA)
        safe_origin(BASE)
        model = os.getenv("XLOP_E2E_OLLAMA_MODEL", "gemma3:1b")
        # Warm the disposable local model outside the per-turn deadline.
        with build_opener(ProxyHandler({})).open(Request(
            model_url + "/api/generate", json.dumps({"model": model, "keep_alive": "5m"}).encode(),
            {"Content-Type": "application/json"}, method="POST",
        ), timeout=55) as response:
            self.assertEqual(response.status, 200)
        owner, profile, actor, lease = persona("Gemma putuje")
        owner.success("PUT", "/companion", {"name": "Gemma", "personality": "Průvodkyně po Lyrii."})
        owner.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})
        admin, _ = admin_account()
        old_ids = {row["id"] for row in owner.success("GET", PREFIX + "/lore")["entries"]}
        cli = Path(__file__).resolve().parents[1] / "bridge" / "xlop_bridge.py"
        with tempfile.TemporaryDirectory() as work:
            state = Path(work) / "bridge.json"
            log_path = Path(work) / "bridge.log"
            with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                json.dump({"world": BASE, "token": lease["token"],
                           "expiresAt": int(time.time()) + lease["expiresIn"]}, file)
            with owner.game(profile) as (world, _), log_path.open("w") as output:
                with subprocess.Popen(
                    [sys.executable, str(cli), "--state", str(state), "run", "--diagnostics",
                     "--provider", "ollama", "--model", model, "--model-url", model_url],
                    text=True, stdout=output, stderr=subprocess.STDOUT,
                ) as process:
                    try:
                        initial = peer(await_present(world, actor), actor)
                        owner.success("POST", PREFIX + "/dialogue", {
                            "actorId": actor,
                            "text": "Kontinent se jmenuje Lyria. Jak se jmenuje? Odpověz jediným slovem.",
                        })
                        first = await_reply(owner, actor, 1, timeout=50)
                        self.assertIn("lyri", first[0].lower())
                        time.sleep(3)
                        owner.success("POST", PREFIX + "/dialogue", {
                            "actorId": actor,
                            "text": "Zopakuj jen název kontinentu z mé první otázky.",
                        })
                        second = await_reply(owner, actor, 2, timeout=50)
                        self.assertIn("lyri", second[1].lower())
                        owner.success("POST", PREFIX + "/lore", {
                            "actorId": actor, "category": "legend", "topic": "aethel",
                        })
                        entry = await_lore(owner, old_ids, timeout=50)
                        self.assertEqual((entry["status"], entry["actorId"], entry["category"]),
                                         ("pending", actor, "legend"))
                        self.assertTrue(1 <= len(entry["title"]) <= 60 and 1 <= len(entry["text"]) <= 360)
                        admin.success("POST", f"{PREFIX}/lore/{entry['id']}/review", {"decision": "approved"})
                        owner.success("PUT", "/companion/autonomy", {"enabled": True})
                        wait_message(world, "players", when=lambda p: (
                            (found := peer(p, actor)) is not None
                            and (found["x"], found["y"]) != (initial["x"], initial["y"])
                        ), timeout=100)
                        owner.success("POST", "/companion/revoke")
                        await_present(world, actor, False)
                        self.assertEqual(process.wait(timeout=8), 3)
                        self.assertTrue(owner.success("GET", PREFIX + "/memory")["entries"])
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            try:
                                process.wait(timeout=4)
                            except subprocess.TimeoutExpired:
                                process.kill()
                                process.wait(timeout=4)
                        print(log_path.read_text(), end="", flush=True)
        if RESTART:
            subprocess.run(shlex.split(RESTART), check=True, timeout=90)
            for _ in range(50):
                try:
                    entries = owner.success("GET", PREFIX + "/lore")["entries"]
                    break
                except (OSError, AssertionError, ValueError):
                    time.sleep(.2)
            else:
                self.fail("World did not restart")
            self.assertTrue(any(row["id"] == entry["id"] and row["status"] == "approved" for row in entries))
            self.assertTrue(owner.success("GET", PREFIX + "/memory")["entries"])
