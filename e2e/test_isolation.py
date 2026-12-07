"""Two independent loopback worlds; no federation transport is involved."""
import json
import os
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

FIRST = os.environ.get("XLOP_E2E_URL", "http://127.0.0.1:4173")
SECOND = os.environ.get("XLOP_E2E_SECOND_URL")


def safe_origin(url):
    p = urlsplit(url)
    assert p.scheme == "http" and p.hostname in {"localhost", "127.0.0.1", "::1"}
    assert p.path in {"", "/"} and not (p.username or p.query or p.fragment)
    return url.rstrip("/")


def create(origin, username):
    data = json.dumps({
        "username": username, "nickname": "Stejná Přezdívka",
        "password": "Synthetic-For-Local-Tests-" + uuid4().hex,
    }).encode()
    req = Request(f"{origin}/api/v1/auth/register", data=data,
                  headers={"Content-Type": "application/json", "Origin": origin})
    with urlopen(req, timeout=5) as r:
        return json.load(r)["profile"], r.headers["Set-Cookie"].split(";", 1)[0]


@unittest.skipUnless(SECOND, "Set XLOP_E2E_SECOND_URL to verify isolated worlds")
class WorldIsolation(unittest.TestCase):
    def test_two_worlds_do_not_share_world_ids_accounts_or_credentials(self):
        first, second = safe_origin(FIRST), safe_origin(SECOND)
        self.assertNotEqual(first, second)
        name = "test_" + uuid4().hex[:12]
        profile_a, cookie_a = create(first, name)
        profile_b, cookie_b = create(second, name)
        self.assertEqual(profile_a["nickname"], profile_b["nickname"])
        self.assertNotEqual(profile_a["worldId"], profile_b["worldId"])
        self.assertNotEqual(profile_a["id"], profile_b["id"])
        self.assertNotEqual(cookie_a, cookie_b)
        for request_server, foreign_cookie in [(second, cookie_a), (first, cookie_b)]:
            req = Request(f"{request_server}/api/v1/auth/me", headers={"Cookie": foreign_cookie})
            with self.assertRaises(HTTPError) as error:
                urlopen(req, timeout=5)
            self.assertEqual(error.exception.code, 401)
