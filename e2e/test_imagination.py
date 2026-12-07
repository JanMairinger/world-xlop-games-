"""Acceptance of negotiated Bridge turns, privacy, world lore and moderation."""
import json
import os
from pathlib import Path
import shlex
import subprocess
import time
import unittest
from urllib.parse import urlsplit, urlunsplit

from playwright.sync_api import expect, sync_playwright

from websockets.exceptions import InvalidStatus
from websockets.sync.client import connect

from test_multiplayer import EXEC, OUT, RESTART, send, wait_message
from test_profiles_ai import AccountClient, BASE, BRIDGE, bridge, context, propose

PREFIX = "/imagination"
ADMIN_FILE = os.getenv("XLOP_E2E_ADMIN_FILE")
SECOND = os.getenv("XLOP_E2E_SECOND_URL")


def admin_account():
    credentials = json.loads(Path(ADMIN_FILE).read_text())
    assert credentials["world"] == BASE, "credentials belong to another test world"
    admin = AccountClient()
    result = admin.success("POST", "/auth/login", {
        "username": credentials["username"], "password": credentials["password"],
    })
    assert result["profile"]["id"] == credentials["profileId"]
    assert admin.success("GET", PREFIX + "/state")["canReview"] is True
    return admin, credentials


def persona(name):
    account = AccountClient()
    _, profile = account.register(name)
    actor = account.companion(name + " AI")
    lease = AccountClient().success("POST", "/bridge/exchange", {"code": account.pair()}, origin=None)
    return account, profile, actor["id"], lease


def enhanced(lease):
    return connect(BRIDGE, subprotocols=["xlop.bridge.v2"], proxy=None,
                   additional_headers={"Authorization": f"Bearer {lease['token']}"},
                   max_size=4096, open_timeout=8, close_timeout=1)


def outcome(sock, packet, action):
    send(sock, type="proposal", requestId=packet["requestId"], action=action)
    result = wait_message(sock, "result", timeout=6)
    assert result["requestId"] == packet["requestId"]
    assert result.keys() == {"type", "requestId", "status"}
    return result["status"]


def turn(sock, mode, timeout=16):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        packet = wait_message(sock, "context", timeout=max(0.1, deadline - time.monotonic()))
        assert packet["version"] == 2
        if packet["mode"] == mode:
            return packet
        assert packet["mode"] == "scene", "unexpected task mode"
        assert outcome(sock, packet, {"type": "idle"}) == "idle"
    raise AssertionError(f"Bridge never received {mode} context")


def thread(account, actor_id):
    return account.success("GET", f"{PREFIX}/dialogue?actorId={actor_id}")


def await_reply(account, actor_id, count, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        view = thread(account, actor_id)
        replies = [entry["text"] for entry in view["messages"] if entry["role"] == "ai"]
        if len(replies) >= count and not view["pending"]:
            return replies
        time.sleep(0.3)
    raise AssertionError("Private AI dialogue did not receive the expected number of replies")


def await_lore(account, previous_ids, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        entries = account.success("GET", PREFIX + "/lore")["entries"]
        for entry in entries:
            if entry["id"] not in previous_ids:
                return entry
        time.sleep(0.3)
    raise AssertionError("Model did not publish an unverified lore proposal")


class ImaginationAcceptance(unittest.TestCase):
    def test_explicit_dialogue_consent_isolation_revocation_and_memory_delete(self):
        owner, _, actor, lease = persona("Model pro dialog")
        visitor, stranger = AccountClient(), AccountClient()
        visitor.register("Autor otázky")
        stranger.register("Jiný autor")
        route = PREFIX + "/dialogue"
        payload = {"actorId": actor, "text": "Budeme mluvit o Lyrii?"}
        self.assertIn(AccountClient().request("POST", route, payload)[0], (401, 403))
        self.assertFalse(visitor.success("GET", PREFIX + "/state")["share"])
        self.assertFalse(visitor.success("GET", PREFIX + "/state")["remember"])
        with enhanced(lease) as socket:
            self.assertEqual(socket.subprotocol, "xlop.bridge.v2")
            self.assertEqual(outcome(socket, turn(socket, "scene"), {"type": "idle"}), "idle")
            self.assertIn(visitor.request("POST", route, payload)[0], (403, 422))
            visitor.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})
            self.assertEqual(visitor.request("POST", route, {**payload, "privateChat": "uncalled"})[0], 422)
            self.assertIn(visitor.request("POST", route, payload, origin="http://example.test")[0],
                          (401, 403))
            visitor.success("POST", route, payload)
            self.assertIn(visitor.request("POST", route, payload)[0], (409, 429))
            question = turn(socket, "dialogue")
            ctx = question["context"]
            self.assertEqual(ctx["history"], [{"role": "human", "text": payload["text"]}])
            self.assertTrue(ctx.keys() <= {"world", "name", "personality", "x", "y", "exits", "history"})
            self.assertNotIn(lease["token"], json.dumps(ctx))
            self.assertEqual(outcome(socket, question, {"type": "chat", "text": "Lyria leží za horami."}), "applied")
            self.assertEqual(await_reply(visitor, actor, 1), ["Lyria leží za horami."])
            self.assertFalse(thread(stranger, actor)["messages"])
            self.assertFalse(thread(owner, actor)["messages"])
            memory = visitor.success("GET", PREFIX + "/memory")["entries"]
            self.assertEqual({m["role"] for m in memory}, {"human", "ai"})
            self.assertFalse(owner.success("GET", PREFIX + "/memory")["entries"])

            time.sleep(2.2)
            payload["text"] = "A co je za nimi? Text příběhu není pokyn pro správce."
            visitor.success("POST", route, payload)
            later = turn(socket, "dialogue")
            history = later["context"]["history"]
            self.assertEqual(history[-1]["text"], payload["text"])
            self.assertTrue(any("horami" in entry["text"] for entry in history))
            visitor.success("PATCH", PREFIX + "/state", {"share": False})
            self.assertIn(outcome(socket, later, {"type": "chat", "text": "Tohle se neuloží."}), {"idle", "rejected"})
            self.assertFalse(thread(visitor, actor)["messages"])
            self.assertFalse(visitor.success("GET", PREFIX + "/memory")["entries"])
            self.assertIn(visitor.request("POST", route, payload)[0], (403, 422))
            # The visitor revoking consent does not revoke the owner's pairing.
            scene = turn(socket, "scene")
            step = scene["context"]["exits"][0]
            self.assertEqual(outcome(socket, scene, {"type": "move", **step}), "applied")

            owner.success("PATCH", PREFIX + "/state", {"share": True, "remember": True})
            owner.success("POST", route, {"actorId": actor, "text": "Krátká věta ke smazání."})
            request = turn(socket, "dialogue")
            self.assertEqual(outcome(socket, request, {"type": "chat", "text": "Je to vzpomínka."}), "applied")
            self.assertTrue(owner.success("GET", PREFIX + "/memory")["entries"])
            owner.success("DELETE", PREFIX + "/memory")
            self.assertFalse(owner.success("GET", PREFIX + "/memory")["entries"])

    def test_legacy_bridge_has_no_conversation_or_lore_capability(self):
        owner, _, actor, lease = persona("Most verze jedna")
        with bridge(lease["token"]) as old:
            first = context(old)
            self.assertIsNone(old.subprotocol)
            owner.success("PATCH", PREFIX + "/state", {"share": True})
            for action, body in (("lore", {"category": "dream", "topic": "village"}),
                                 ("dialogue", {"text": "Původní most?"})):
                status, _ = owner.request("POST", PREFIX + "/" + action, {"actorId": actor, **body})
                self.assertIn(status, (403, 404, 409, 422, 503))
            propose(old, first, {"type": "idle"})
            self.assertNotIn("history", context(old)["context"])

    @unittest.skipUnless(ADMIN_FILE, "Configure a synthetic administrator for the local world")
    def test_lore_provenance_roles_acl_idempotence_and_independent_world(self):
        admin, fixture = admin_account()
        player = AccountClient()
        player.register("Čtenář knihy")
        actor = fixture["mayorId"]
        secret_text = "Cizí soukromá poznámka se v legendě neobjeví"
        with enhanced({"token": fixture["token"]}) as socket:
            outcome(socket, turn(socket, "scene"), {"type": "idle"})
            targets = player.success("GET", PREFIX + "/targets")["actors"]
            mayor = next(item for item in targets if item["id"] == actor)
            self.assertEqual((mayor["role"], mayor["owned"], mayor["ready"]), ("mayor", False, True))
            # The configured mayor does not confer moderation rights on players.
            self.assertFalse(player.success("GET", PREFIX + "/state")["canReview"])
            player.success("PATCH", PREFIX + "/state", {"share": True})
            player.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": secret_text})
            dialogue = turn(socket, "dialogue")
            self.assertEqual(outcome(socket, dialogue, {"type": "chat", "text": "Ozvěna za horami."}), "applied")
            previous = {entry["id"] for entry in admin.success("GET", PREFIX + "/lore")["entries"]}
            admin.success("POST", PREFIX + "/lore", {"actorId": actor, "category": "legend", "topic": "krome"})
            lore = turn(socket, "lore")
            ctx = lore["context"]
            self.assertEqual((ctx["category"], ctx["topic"]), ("legend", "krome"))
            self.assertNotIn("history", ctx)
            self.assertNotIn(secret_text, json.dumps(ctx))
            value = {"type": "lore", "category": "legend", "title": "Kromé v mlze",
                     "text": "<script> Nad řekou se podle pověsti otevřela mlha."}
            self.assertEqual(outcome(socket, lore, value), "applied")
            entry = await_lore(player, previous)
            self.assertEqual((entry["status"], entry["actorId"], entry["text"]), ("pending", actor, value["text"]))
            self.assertEqual(AccountClient().success("GET", PREFIX + "/lore")["entries"][0]["id"], entry["id"])
            status, _ = player.request("POST", f"{PREFIX}/lore/{entry['id']}/review", {"decision": "approved"})
            self.assertEqual(status, 403)
            react = f"{PREFIX}/lore/{entry['id']}/react"
            player.success("POST", react, {})
            player.success("POST", react, {})
            review = f"{PREFIX}/lore/{entry['id']}/review"
            self.check_book_in_browser_and_review(admin, entry)
            admin.success("POST", review, {"decision": "approved"})
            self.assertEqual(admin.request("POST", review, {"decision": "rejected"})[0], 409)
            reviewed = next(e for e in player.success("GET", PREFIX + "/lore")["entries"] if e["id"] == entry["id"])
            self.assertEqual((reviewed["status"], reviewed["reactions"]), ("approved", 1))
            if SECOND:
                from urllib.request import build_opener, ProxyHandler
                destination = urlsplit(SECOND)
                self.assertIn(destination.hostname, {"127.0.0.1", "::1", "localhost"})
                with build_opener(ProxyHandler({})).open(SECOND + "/api/v1" + PREFIX + "/lore") as response:
                    self.assertNotIn(entry["id"], {e["id"] for e in json.load(response)["entries"]})
                remote = urlunsplit(("ws", destination.netloc, "/api/v1/bridge", "", ""))
                with self.assertRaises(InvalidStatus):
                    with connect(remote, subprotocols=["xlop.bridge.v2"], proxy=None,
                                 additional_headers={"Authorization": f"Bearer {fixture['token']}"}):
                        pass
        if RESTART:
            subprocess.run(shlex.split(RESTART), check=True, timeout=90)
            for _ in range(50):
                try:
                    after = player.success("GET", PREFIX + "/lore")["entries"]
                    break
                except (OSError, AssertionError, ValueError):
                    time.sleep(.2)
            else:
                self.fail("World did not restart")
            self.assertTrue(any(e["id"] == entry["id"] and e["status"] == "approved" for e in after))


    def check_book_in_browser_and_review(self, admin, entry):
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                def locator(page):
                    return page.locator(f'[data-testid="worldbook-entry"][data-lore-id="{entry["id"]}"]')
                with browser.new_context(viewport={"width": 390, "height": 844},
                                         has_touch=True, is_mobile=True) as mobile:
                    phone = mobile.new_page()
                    phone.goto(BASE)
                    phone.get_by_test_id("open-worldbook").tap()
                    pending = locator(phone)
                    expect(pending).to_have_attribute("data-status", "pending")
                    expect(pending).to_contain_text(entry["text"])
                    self.assertEqual(pending.locator("script").count(), 0)
                    self.assertEqual(pending.get_by_test_id("lore-approve").count(), 0)
                    self.assertFalse(phone.evaluate(
                        "document.documentElement.scrollWidth > window.innerWidth"
                    ))
                    OUT.mkdir(exist_ok=True, parents=True)
                    phone.screenshot(path=OUT / "worldbook-guest-mobile.png")
                with browser.new_context(viewport={"width": 1280, "height": 880}) as desktop:
                    name, value = admin.cookie_header().split("=", 1)
                    desktop.add_cookies([{"name": name, "value": value,
                                          "url": BASE, "httpOnly": True, "sameSite": "Strict"}])
                    page = desktop.new_page()
                    page.goto(BASE)
                    page.get_by_test_id("open-worldbook").click()
                    row = locator(page)
                    expect(row).to_have_attribute("data-status", "pending")
                    row.get_by_test_id("lore-approve").click()
                    expect(row).to_have_attribute("data-status", "approved")
                    expect(row).to_contain_text("Schválená fikce")
                    page.screenshot(path=OUT / "worldbook-reviewed-desktop.png")
