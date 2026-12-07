"""Create synthetic test-only administrator credentials for this loopback world."""
import argparse
import json
import os
from pathlib import Path
from uuid import uuid4

from test_profiles_ai import AccountClient, BASE, PASSWORD


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("state")
    args = parser.parse_args()
    account = AccountClient()
    username, profile = account.register("Správce zkoušky")
    actor = account.companion("Živá starostka")
    lease = AccountClient().success("POST", "/bridge/exchange", {"code": account.pair()}, origin=None)
    with os.fdopen(os.open(Path(args.state), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump({"world": BASE, "username": username, "password": PASSWORD,
                   "profileId": profile["id"], "mayorId": actor["id"], "token": lease["token"]}, file)
    # UUIDs, not credentials. The caller configures only its disposable container.
    print(f"XLOP_ADMIN_PROFILE_IDS={profile['id']}")
    print(f"XLOP_MAYOR_ACTOR_ID={actor['id']}")


if __name__ == "__main__":
    main()
