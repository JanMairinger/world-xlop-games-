import asyncio
from collections import Counter
import io
from contextlib import contextmanager, redirect_stdout
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import tempfile
import sys
import threading
import time
import unittest
from unittest.mock import patch

from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from xlop_bridge import (
    BridgeError, Diagnostics, IDLE, ProtocolError, Revoked, context_packet, load_state, origin, pair, propose, run,
    validated_action,
)

TOKEN = "fixture_" + "x" * 36
CODE = "test-code"
CONTEXT = {"world": "Gemma Village", "name": "Paprsek", "personality": "", "x": 4, "y": 2,
           "exits": [{"dx": 0, "dy": 1}]}


@contextmanager
def mock_http(reply):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            data = self.rfile.read(int(self.headers["Content-Length"]))
            calls.append((self.path, dict(self.headers), json.loads(data)))
            status, headers, body = reply(self.path)
            self.send_response(status)
            for name, value in headers.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            thread.join()


def encoded(body):
    return json.dumps(body).encode()


class ValidationTests(unittest.TestCase):
    def test_only_configured_origins(self):
        self.assertEqual(origin("https://world.example/"), "https://world.example")
        self.assertEqual(origin("http://[::1]:8000", provider=True), "http://[::1]:8000")
        for value in ("http://world.example", "https://u@world.example", "https://world.example/a",
                      "https://world.example?key=1", "https://world.example#",
                      "http://127.0.0.1\n.test", "https://world.example\\@other.example"):
            with self.subTest(value=value), self.assertRaises(BridgeError):
                origin(value)
        with self.assertRaises(BridgeError):
            origin("https://world.example", provider=True)

    def test_proposal_has_no_tools_and_bounded_chat_and_movement(self):
        for raw in (
            '{"type":"shell","command":"say something"}',
            '{"type":"move","dx":true,"dy":0}',
            '{"type":"move","dx":0,"dy":-1}',
            '{"type":"chat","text":"x","url":"https://world.example"}',
            '{"type":"chat","type":"chat","text":"x"}',
            '{"type":"chat","text":"x\\n"}',
            '{"type":"chat","text":"\\ud800"}',
            encoded({"type": "chat", "text": "a" * 201}).decode(),
            '{"type":"chat","text":',
            "x" * 4200,
        ):
            with self.subTest(raw=raw[:55]):
                self.assertEqual(validated_action(raw, CONTEXT), IDLE)
        self.assertEqual(validated_action('{"type":"move","dx":0,"dy":1}', CONTEXT),
                         {"type": "move", "dx": 0, "dy": 1})
        self.assertEqual(validated_action('{"type":"chat","text":" Ahoj "}', CONTEXT),
                         {"type": "chat", "text": "Ahoj"})

    def test_context_does_not_forward_unexpected_fields(self):
        fixture = {"type": "context", "version": 1, "requestId": "request1",
                   "context": {**CONTEXT, "privateChat": ["do not forward"]}}
        self.assertEqual(context_packet(json.dumps(fixture)), ("request1", CONTEXT))
        fixture["context"]["exits"] = [{"dx": 999, "dy": 0}]
        self.assertIsNone(context_packet(json.dumps(fixture)))


class TransportTests(unittest.IsolatedAsyncioTestCase):
    async def test_cli_pair_through_stdin_does_not_log_credentials(self):
        with mock_http(lambda _: (200, {}, encoded({"token": TOKEN, "expiresIn": 300}))) as (url, _):
            with tempfile.TemporaryDirectory() as work:
                path = Path(work) / "bridge" / "state.json"
                cli = Path(__file__).resolve().parents[1] / "xlop_bridge.py"
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, str(cli), "--state", str(path), "pair", url,
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout, stderr = await asyncio.wait_for(proc.communicate((CODE + "\n").encode()), 5)
                self.assertEqual(proc.returncode, 0)
                self.assertIn("Spárováno", stdout.decode())
                self.assertNotIn(TOKEN.encode(), stdout + stderr)
                self.assertNotIn(CODE.encode(), stdout + stderr)
                self.assertEqual(load_state(path)["token"], TOKEN)

    async def test_websocket_redirect_never_forwards_access_token(self):
        redirected = []
        async def target(socket):
            redirected.append(socket.request.headers.get("Authorization"))
        async with serve(target, "127.0.0.1", 0) as remote:
            destination = remote.sockets[0].getsockname()[1]
            def reject(_, __):
                return Response(307, "Temporary Redirect",
                                Headers({"Location": f"ws://127.0.0.1:{destination}/capture"}), b"")
            async with serve(target, "127.0.0.1", 0, process_request=reject) as source:
                assigned = source.sockets[0].getsockname()[1]
                state = {"world": f"http://127.0.0.1:{assigned}", "token": TOKEN,
                         "expiresAt": int(time.time()) + 15}
                with self.assertRaisesRegex(BridgeError, "přesměrovává"):
                    await asyncio.wait_for(run(state, None), 3)
        self.assertEqual(redirected, [])

    async def test_real_http_pairing_uses_private_local_state(self):
        with mock_http(lambda _: (200, {}, encoded({"token": TOKEN, "expiresIn": 300}))) as (url, calls):
            with tempfile.TemporaryDirectory() as work:
                path = Path(work) / "bridge" / "state.json"
                await pair(url, path, CODE)
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                self.assertEqual(path.parent.stat().st_mode & 0o777, 0o700)
                state = load_state(path)
                self.assertEqual(state["token"], TOKEN)
                self.assertEqual(calls[0][0], "/api/v1/bridge/exchange")
                self.assertEqual(calls[0][2], {"code": CODE})
                path.chmod(0o644)
                with self.assertRaises(BridgeError):
                    load_state(path)
                path.unlink()
                path.symlink_to("/dev/null")
                with self.assertRaises(BridgeError):
                    load_state(path)

    async def test_http_redirect_cannot_forward_code(self):
        with mock_http(lambda _: (200, {}, b"{}")) as (destination, leaked):
            with mock_http(lambda _: (307, {"Location": destination + "/capture"}, b"")) as (world, original):
                with tempfile.TemporaryDirectory() as work:
                    with self.assertRaises(BridgeError):
                        await pair(world, Path(work) / "state.json", CODE)
                self.assertEqual(len(original), 1)
                self.assertEqual(leaked, [])

    async def test_only_local_ollama_receives_provider_key(self):
        with mock_http(lambda _: (200, {}, encoded({"response": '{"type":"chat","text":"Ahoj"}'}))) as (url, calls):
            action = await propose(CONTEXT, "ollama", origin(url, provider=True), "fixture-model", "test-local-key")
            self.assertEqual(action, {"type": "chat", "text": "Ahoj"})
            self.assertEqual(calls[0][0], "/api/generate")
            self.assertEqual(calls[0][1]["Authorization"], "Bearer test-local-key")
            self.assertEqual(calls[0][2]["stream"], False)
            schema = calls[0][2]["format"]["anyOf"]
            self.assertEqual(len(schema), 3)
            self.assertTrue(all(not branch["additionalProperties"] for branch in schema))
            self.assertEqual(schema[1]["properties"]["text"]["maxLength"], 140)
            self.assertEqual(schema[2]["properties"]["dy"]["enum"], [1])
            self.assertEqual(calls[0][2]["options"]["num_predict"], 128)
        with mock_http(lambda _: (503, {}, b"")) as (url, _):
            self.assertEqual(await propose(CONTEXT, "ollama", url, "fixture", None), IDLE)
        with mock_http(lambda _: (200, {}, b"x" * 40000)) as (url, _):
            self.assertEqual(await propose(CONTEXT, "ollama", url, "fixture", None), IDLE)

    async def test_decision_diagnostics_never_print_model_text_or_credentials(self):
        diagnostics = Diagnostics(verbose=True)
        actions = [
            ({"response": '{"type":"chat","text":"Never log this line"}'}, "accepted"),
            ({"response": '{"type":"chat","text":"Never log this line'}, "rejected"),
            ({"response": '{"type":"idle"}', "done_reason": "length"}, "rejected"),
            ({"response": '{"type":"idle"}'}, "idle"),
        ]
        output = io.StringIO()
        with redirect_stdout(output):
            for response, outcome in actions:
                with patch("xlop_bridge.json_post", return_value=(200, response)):
                    result = await propose(CONTEXT, "ollama", "http://127.0.0.1:99",
                                           "fixture-model", "test-local-key", diagnostics)
                self.assertEqual(result != IDLE, outcome == "accepted")
            with patch("xlop_bridge.json_post", side_effect=TimeoutError):
                self.assertEqual(await propose(CONTEXT, "ollama", "", "", None, diagnostics), IDLE)
            diagnostics.report()
        self.assertEqual(diagnostics.counts, Counter(accepted=1, rejected=2, idle=1, timeout=1))
        for hidden in ("Never log", "test-local-key", "fixture-model", CONTEXT["world"]):
            self.assertNotIn(hidden, output.getvalue())
        for reason in ("invalid_json", "model_truncated", "model_timeout"):
            self.assertIn(f"reason={reason}", output.getvalue())

    async def test_llamacpp_keeps_same_validation_without_ollama_format(self):
        response = {"choices": [{"message": {"content": '{"type":"move","dx":0,"dy":1}'}}]}
        with mock_http(lambda _: (200, {}, encoded(response))) as (url, calls):
            self.assertEqual(await propose(CONTEXT, "llamacpp", url, "fixture", None),
                             {"type": "move", "dx": 0, "dy": 1})
            self.assertEqual(calls[0][0], "/v1/chat/completions")
            self.assertNotIn("format", calls[0][2])

    async def test_wire_and_legacy_policy_errors_are_terminal_but_not_revocations(self):
        for code in (4400, 1008):
            visited = []
            async def close(socket):
                visited.append(True)
                await socket.close(code=code)
            async with serve(close, "127.0.0.1", 0) as server:
                state = {"world": f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}",
                         "token": TOKEN, "expiresAt": int(time.time()) + 15}
                with self.assertRaisesRegex(ProtocolError, str(code)):
                    await asyncio.wait_for(run(state, None), 3)
            self.assertEqual(visited, [True])

    async def test_capacity_is_retried_but_duplicate_is_terminal(self):
        requests = []
        def deny(_, request):
            requests.append(request.path)
            status = 503 if len(requests) == 1 else 409
            return Response(status, "Unavailable", Headers(), b"")

        async def handler(_):
            self.fail("handshake fixture must not open a socket")

        async with serve(handler, "127.0.0.1", 0, process_request=deny) as server:
            state = {"world": f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}",
                     "token": TOKEN, "expiresAt": int(time.time()) + 15}
            with self.assertRaisesRegex(BridgeError, "druhou instanci") as err:
                await asyncio.wait_for(run(state, None), 4)
            self.assertNotIsInstance(err.exception, Revoked)
        self.assertEqual(requests, ["/api/v1/bridge"] * 2)

    async def test_local_websocket_reconnect_and_policy_revocation(self):
        visited = []
        calls = []

        async def route(websocket):
            self.assertEqual(websocket.request.path, "/api/v1/bridge")
            self.assertEqual(websocket.request.headers["Authorization"], f"Bearer {TOKEN}")
            visited.append(True)
            packet = {"type": "context", "version": 1, "requestId": "request-123", "context": CONTEXT}
            await websocket.send(json.dumps(packet))
            reply = json.loads(await asyncio.wait_for(websocket.recv(), 1))
            self.assertEqual(reply["requestId"], packet["requestId"])
            self.assertEqual(reply["action"], {"type": "chat", "text": "Čau"})
            await websocket.close(code=1012 if len(visited) == 1 else 4403)

        async def adapter(context):
            calls.append(context)
            return {"type": "chat", "text": "Čau"}

        async with serve(route, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            state = {"world": f"http://127.0.0.1:{port}", "token": TOKEN, "expiresAt": int(time.time()) + 15}
            with self.assertRaises(Revoked):
                await asyncio.wait_for(run(state, adapter), 5)
        self.assertEqual(len(visited), 2)
        self.assertEqual(calls, [CONTEXT, CONTEXT])


if __name__ == "__main__":
    unittest.main()
