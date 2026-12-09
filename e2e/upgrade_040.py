"""0.3.1 → Genesis → 0.3.1, preserving identities, memory, lore and lease."""
import sys
from pathlib import Path
from urllib.parse import urlparse

from websockets.sync.client import connect

from test_isolation import safe_origin
from test_profiles_ai import BASE
from upgrade_031 import seed, check


def check_game(genesis: bool) -> None:
    parsed = urlparse(BASE)
    url = f"{'wss' if parsed.scheme == 'https' else 'ws'}://{parsed.netloc}/ws"
    with connect(url, origin=BASE, proxy=None, open_timeout=5) as ws:
        ws.send('{"type":"join","nickname":"Poutník","genesis":true}' if genesis
                else '{"type":"join","nickname":"Poutník"}')
        import json
        world = json.loads(ws.recv(timeout=5))["world"]
        assert world["id"] == "gemma-village" and (world["width"], world["height"]) == (30, 20)
        assert world["tiles"][11][-1] == ("=" if genesis else "#")
        assert ("genesis" in world) == genesis


if __name__ == "__main__":
    safe_origin(BASE)
    phase, arg = sys.argv[1:]
    path = Path(arg)
    if phase == "seed":
        seed(path)
    elif phase in {"upgrade", "rollback"}:
        # The baseline 0.3.1 already stores the lore source.
        check(path, upgraded=False)
        check_game(phase == "upgrade")
    else:
        raise SystemExit("Expected seed, upgrade or rollback and the fixture path")
    print(f"Genesis transition: {phase} OK")
