"""TLS/Origin/cookie acceptance through a disposable loopback Nginx proxy."""
from base64 import b64encode
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
import json
import os
from pathlib import Path
import ssl
import unittest
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPSHandler, ProxyHandler, Request

from websockets.sync.client import connect

BASE = os.environ.get("XLOP_E2E_TLS_URL")
CA = os.environ.get("XLOP_E2E_TLS_CA")


@unittest.skipUnless(BASE and CA, "Requires the isolated TLS proxy fixture")
class EvolutionTLSAcceptance(unittest.TestCase):
    def setUp(self):
        origin = urlsplit(BASE)
        self.assertEqual(origin.scheme, "https")
        self.assertIn(origin.hostname, ("127.0.0.1", "::1", "localhost"))
        self.assertIsNone(origin.username)
        self.assertEqual(origin.path, "")
        self.assertFalse(origin.query or origin.fragment)
        self.assertTrue(Path(CA).is_file())
        self.ssl = ssl.create_default_context(cafile=CA)
        self.http = build_opener(ProxyHandler({}), HTTPSHandler(context=self.ssl))
        self.origin = origin
        self.ws = f"wss://{origin.netloc}/ws"

    def get(self, path, *, origin=BASE, cookie=None):
        headers = {"Origin": origin} if origin else {}
        if cookie:
            headers["Cookie"] = cookie
        return self.http.open(Request(BASE + path, headers=headers), timeout=5)

    def test_https_cookie_wss_origin_and_profile(self):
        with self.get("/health") as health:
            self.assertEqual(json.load(health)["status"], "ok")
        payload = json.dumps({
            "username": "tls_fixture", "password": "Synthetic TLS only 32!",
            "nickname": "TLS Poutník",
        }).encode()
        with self.http.open(Request(BASE + "/api/v1/auth/register", data=payload, headers={
            "Content-Type": "application/json", "Origin": BASE,
        }), timeout=5) as registered:
            self.assertEqual(registered.status, 201)
            cookies = SimpleCookie(registered.headers["Set-Cookie"])
            self.assertEqual(len(cookies), 1)
            key, morsel = next(iter(cookies.items()))
            self.assertTrue(key.startswith("__Host-xlop_session_"))
            self.assertTrue(morsel["secure"] and morsel["httponly"])
            self.assertEqual(morsel["samesite"].lower(), "strict")
            self.assertEqual(morsel["path"], "/")
            self.assertEqual(morsel["domain"], "")
            record = json.load(registered)["profile"]
        cookie = f"{key}={morsel.value}"
        with self.get("/api/v1/auth/me", cookie=cookie) as profile:
            self.assertEqual(profile.headers["Cache-Control"], "no-store")
            self.assertEqual(json.load(profile)["profile"], record)
        with self.assertRaises(HTTPError) as denied:
            self.get("/api/v1/auth/me", origin="https://separate-origin.invalid", cookie=cookie)
        self.assertEqual(denied.exception.code, 403)
        with connect(self.ws, ssl=self.ssl, proxy=None, origin=BASE,
                     additional_headers={"Cookie": cookie}, open_timeout=5, close_timeout=1) as ws:
            ws.send('{"type":"join","genesis":true,"evolution":true}')
            welcome = json.loads(ws.recv(timeout=5))
            self.assertEqual((welcome["type"], welcome["selfId"]), ("welcome", record["id"]))
        for bad in (None, "https://separate-origin.invalid"):
            with self.subTest(origin=bad):
                # Assert a real HTTP rejection of the upgrade at the TLS edge.
                # A WebSocket client is required for the positive case, but
                # not for an HTTP refusal before the protocol switches.
                headers = {
                    "Connection": "Upgrade", "Upgrade": "websocket",
                    "Sec-WebSocket-Version": "13",
                    "Sec-WebSocket-Key": b64encode(os.urandom(16)).decode("ascii"),
                    "Cookie": cookie,
                }
                if bad is not None:
                    headers["Origin"] = bad
                edge = HTTPSConnection(self.origin.hostname, self.origin.port,
                                       context=self.ssl, timeout=10)
                try:
                    edge.request("GET", "/ws", headers=headers)
                    with edge.getresponse() as rejected:
                        self.assertEqual(rejected.status, 403)
                finally:
                    edge.close()
