"""Examine the same synthetic account, world and token across upgrade and rollback."""
import argparse
import json
import os
from pathlib import Path
from uuid import UUID

from test_profiles_ai import AccountClient, BASE, PASSWORD, bridge, context, propose


def seed(state):
    owner = AccountClient()
    username, profile = owner.register("Profil z původní verze")
    companion = owner.companion("Původní AI")
    profile = owner.success("PATCH", "/profile", {"bio": "Původní zápis se zachová."})["profile"]
    token = AccountClient().success("POST", "/bridge/exchange", {"code": owner.pair()}, origin=None)["token"]
    with bridge(token) as model:
        propose(model, context(model), {"type": "idle"})
    with os.fdopen(os.open(state, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump({"username": username, "password": PASSWORD, "profile": profile,
                   "actor": companion["id"], "token": token, "origin": BASE}, file)


def check(state, enhanced):
    saved = json.loads(state.read_text())
    assert saved["origin"] == BASE, "use the same isolated world"
    owner = AccountClient()
    profile = owner.success("POST", "/auth/login", {"username": saved["username"],
                                                   "password": saved["password"]})["profile"]
    assert profile == saved["profile"], "profile or world identity changed"
    actor = owner.success("GET", "/companion")["companion"]
    assert actor["id"] == saved["actor"] and actor["paired"], "existing AI lost its pairing"
    with bridge(saved["token"]) as model:
        propose(model, context(model), {"type": "idle"})
        context(model)
    if enhanced:
        assert owner.success("GET", "/imagination/state")["share"] is False
        assert owner.success("GET", "/imagination/memory")["entries"] == []


def ids(state):
    fixture = json.loads(state.read_text())
    for name in ("id", "worldId"):
        print(UUID(fixture["profile"][name]))
    print(UUID(fixture["actor"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("seed", "upgrade", "rollback", "ids"))
    parser.add_argument("state", type=Path)
    args = parser.parse_args()
    if args.phase == "seed":
        seed(args.state)
    elif args.phase == "ids":
        ids(args.state)
    else:
        check(args.state, args.phase == "upgrade")
    if args.phase != "ids":
        print(f"Upgrade test: {args.phase} OK")


if __name__ == "__main__":
    main()
