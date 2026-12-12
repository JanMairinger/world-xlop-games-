"""Loopback-only Ollama-shaped fixture; no real inference and no production data."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
import time
from urllib.request import urlopen

BLUEPRINT = {
    "title": "Hrad stříbrného přílivu",
    "biome": "mystic",
    "legend": [
        "Pod hradem se kdysi zvedl příliv. Hlídač uslyšel zvon dřív, než voda dosáhla první brány.",
        "Víla při záchraně lidí zhasla hladinu kapkou, ale zůstala zamčená spolu s ostatními vzpomínkami.",
        "Vydra vynesla měsíc na suchý kámen. Teprve tehdy voda opadla a její obyvatelé spatřili cestu domů.",
    ],
    "sites": [
        {"name": "Jeskyně vracejících se hlasů", "slot": "east", "kind": "cave",
         "actor": {"name": "Mlčenlivá vydra", "kind": "animal",
                   "line": "Na suchý kámen jsem vynesla Měsíc až po ústupu vody."}, "rune": "Měsíc"},
        {"name": "Háj bez odrazu", "slot": "south", "kind": "grove",
         "actor": {"name": "Víla Klidná hladina", "kind": "fairy",
                   "line": "Po prvním zvonění jsem stiskla Kapku. Voda znehybněla."}, "rune": "Kapka"},
        {"name": "Kaple neslyšných zvonů", "slot": "west", "kind": "chapel",
         "actor": {"name": "Stín hlídače", "kind": "ghost",
                   "line": "Dřív než se kdokoli pohnul, poprvé zazněl Zvon."}, "rune": "Zvon"},
    ],
    "gate": "Brána tichého proudu",
    "ending": "Voda ustoupila od pamětní desky a na nádvoří znovu zaznělo jméno každého zachráněného člověka.",
    "order": ["west", "south", "east"],
}


READY = b"xlop-dream-fixture-ready"


class MockOllama(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/healthz":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(READY)))
        self.end_headers()
        self.wfile.write(READY)

    def do_POST(self):
        try:
            assert self.path == "/api/generate"
            size = int(self.headers["Content-Length"])
            assert 0 < size <= 32_768
            data = json.loads(self.rfile.read(size))
            assert data["model"] == "gemma4:e2b" and data["think"] is False
            assert data["stream"] is False
            options = data["options"]
            assert options["num_predict"] <= 1152
            kind = "hint" if options["num_predict"] == 12 else "author"
            body = json.dumps({
                "response": json.dumps({"index": 1} if kind == "hint" else BLUEPRINT, ensure_ascii=False),
                "done": True, "done_reason": "stop", "eval_count": 1,
            }).encode()
        except (AssertionError, KeyError, TypeError, ValueError):
            self.send_error(400)
            return
        self.send_response(200)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        print(f"mock-ollama: {kind}", flush=True)

    def log_message(self, _format, *args):
        pass


def wait_ready(port, pid, timeout=15):
    """Wait for this fixture to serve HTTP; never issue a model request."""
    deadline = time.monotonic() + timeout
    last = "no health response"
    while (remaining := deadline-time.monotonic()) > 0:
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            raise SystemExit(f"mock-ollama: process {pid} exited before readiness ({last})") from None
        try:
            with urlopen(f"http://127.0.0.1:{port}/healthz", timeout=min(.4, remaining)) as response:
                if response.status == 200 and response.read(len(READY)+1) == READY:
                    print(f"mock-ollama: readiness confirmed on loopback:{port}", flush=True)
                    return
            last = "unexpected health response"
        except OSError as exc:
            last = str(exc)
        time.sleep(min(.10,max(0,deadline-time.monotonic())))
    raise SystemExit(f"mock-ollama: not ready on loopback:{port} after {timeout:g}s ({last})")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=19050)
    parser.add_argument("--wait-ready", type=int, metavar="PID", help="Wait for the fixture process and HTTP readiness.")
    parser.add_argument("--json", action="store_true", help="Print operator-supplied fixture instead of listening.")
    args = parser.parse_args()
    if args.wait_ready is not None:
        if args.wait_ready <= 1:
            parser.error("--wait-ready requires a child process PID")
        wait_ready(args.port,args.wait_ready)
    elif args.json:
        print(json.dumps(BLUEPRINT, ensure_ascii=False))
    else:
        with HTTPServer(("127.0.0.1", args.port), MockOllama) as httpd:
            print("mock-ollama: ready", flush=True)
            httpd.serve_forever()
