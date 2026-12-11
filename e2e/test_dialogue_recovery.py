"""Loopback real world + CLI + PostgreSQL; only the local Ollama HTTP API is a fixture."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Thread
import time
import unittest

from test_imagination import PREFIX, await_reply, persona, thread
from test_profiles_ai import AccountClient, BASE, await_present

OLD = ("Kolik dní má rok na planetě Echo?", "Kolik satelitů má planeta?")
CURRENT = "Popiš noční oblohu nad Echo."
RECOVERED = "Noční oblohou plují stříbrné mraky."


class EchoProvider(BaseHTTPRequestHandler):
    def do_POST(self):
        request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        data = json.loads(request["prompt"])
        history = data["history"]
        self.server.calls.append((self.path, data))
        text = RECOVERED if history == [{"role": "human", "text": CURRENT}] else "365"
        raw = json.dumps({"type": "chat", "text": text})
        payload = json.dumps({"done": True, "response": raw}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *_):
        pass


class DialogueRecoveryAcceptance(unittest.TestCase):
    def test_scoped_recovery_preserves_previous_postgres_memory_and_pairing(self):
        owner, owner_profile, actor, lease = persona("Gemma obnova")
        visitor, other = AccountClient(), AccountClient()
        visitor.register("Kartografka Echo")
        other.register("Druhý pozorovatel")
        for account in (visitor, other):
            account.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})

        def ask(account, question, count):
            account.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": question})
            return await_reply(account, actor, count, timeout=15)

        def memory(account):
            return {row["id"]: row for row in account.success("GET", PREFIX + "/memory")["entries"]}

        cli = Path(__file__).resolve().parents[1] / "bridge" / "xlop_bridge.py"
        with ThreadingHTTPServer(("127.0.0.1", 0), EchoProvider) as model, tempfile.TemporaryDirectory() as tmp:
            model.calls = []
            worker = Thread(target=model.serve_forever)
            worker.start()
            try:
                state = Path(tmp) / "bridge.json"
                with os.fdopen(os.open(state, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
                    json.dump({"world": BASE, "token": lease["token"],
                               "expiresAt": int(time.time()) + lease["expiresIn"]}, file)
                cmd = [sys.executable, str(cli), "--state", str(state), "run", "--diagnostics",
                       "--provider", "ollama", "--model", "fixture", "--model-url",
                       f"http://127.0.0.1:{model.server_port}"]
                with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as process:
                    try:
                        with owner.game(owner_profile) as (socket, _):
                            await_present(socket, actor)
                            self.assertEqual(ask(visitor, OLD[0], 1), ["365"])
                            time.sleep(2.1)
                            self.assertEqual(ask(visitor, OLD[1], 2), ["365", "365"])
                            prior = memory(visitor)
                            self.assertEqual(len(prior), 4)
                            self.assertFalse(thread(other, actor)["messages"])
                            time.sleep(2.1)
                            self.assertEqual(ask(visitor, CURRENT, 3), ["365", "365", RECOVERED])
                            after = memory(visitor)
                            self.assertEqual(len(after), 6)
                            self.assertEqual({key: after[key] for key in prior}, prior)
                            self.assertEqual(ask(other, "Řekni mi pouze číslo.", 1), ["365"])
                            self.assertEqual(len(memory(other)), 2)
                            self.assertEqual(memory(visitor), after)
                            self.assertFalse(memory(owner))
                            profile = owner.success("GET", "/companion")["companion"]
                            self.assertEqual(profile["id"], actor)
                            self.assertTrue(profile["paired"])
                    finally:
                        process.terminate()
                        try:
                            log, _ = process.communicate(timeout=5)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            log, _ = process.communicate()
                self.assertIn("reason=dialogue_recovered", log)
                self.assertNotIn(CURRENT, log)
                self.assertNotIn(lease["token"], log)
                self.assertEqual([path for path, _ in model.calls], ["/api/generate"] * 5)
                before, fresh, separate = [packet for _, packet in model.calls[-3:]]
                self.assertEqual(len(before["history"]), 5)
                self.assertEqual(fresh, before | {"history": before["history"][-1:]})
                self.assertEqual(separate["history"], [{"role": "human", "text": "Řekni mi pouze číslo."}])
            finally:
                model.shutdown()
                worker.join(timeout=3)
