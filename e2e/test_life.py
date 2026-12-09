"""Loopback acceptance of the real v3 server, database, and mobile camera.

The WebSocket fixture plays the local model here. Real Gemma has its own opt-in
suite; this test never contacts a provider.
"""
import json
import re
import shlex
import subprocess
import time
import unittest
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import expect, sync_playwright
from websockets.sync.client import connect

from test_imagination import PREFIX, SECOND, await_lore, persona
from test_isolation import safe_origin
from test_multiplayer import BASE, EXEC, OUT, RESTART, WORLD, expect_peer, game, wait_message
from test_profiles_ai import AccountClient, BRIDGE, propose

AUTONOMY = "/companion/autonomy"
CHRONICLE = "/chronicle"


def task(socket, mode, timeout=16):
    packet = wait_message(socket, "context", timeout=timeout)
    assert packet["version"] == 3 and packet["mode"] == mode, (packet["version"], packet["mode"])
    return packet


def result(socket, packet, action):
    propose(socket, packet, action)
    response = wait_message(socket, "result", timeout=8)
    assert response["requestId"] == packet["requestId"]
    assert response.keys() <= {"type", "requestId", "status", "reason"}
    return response["status"]


def local_bridge(lease):
    return connect(BRIDGE, subprotocols=["xlop.bridge.v3"], proxy=None,
                   additional_headers={"Authorization": f"Bearer {lease['token']}"},
                   max_size=4096, open_timeout=8, close_timeout=1)


def public_entries():
    return AccountClient().success("GET", CHRONICLE, origin=None)["entries"]


def mobile_account(phone, owner, profile):
    name, value = owner.cookie_header().split("=", 1)
    phone.add_cookies([{"name": name, "value": value, "url": BASE}])
    page = phone.new_page()
    page.goto(BASE, wait_until="domcontentloaded")
    page.get_by_test_id("open-profile").tap()
    expect(page.get_by_test_id("profile-nickname")).to_have_value(profile["nickname"])
    page.get_by_test_id("profile-enter").tap()
    expect(page.get_by_test_id("connection")).to_have_attribute("data-state", "online")
    return page


class AutonomousLifeAcceptance(unittest.TestCase):
    def test_mobile_follow_private_address_and_unattended_chronicle(self):
        safe_origin(BASE)
        owner, profile, actor, lease = persona("Průzkumník")
        self.addCleanup(owner.success, "POST", "/companion/disconnect")
        stranger = AccountClient()
        stranger.register("Jiný majitel")
        self.assertFalse(owner.success("GET", "/companion")["companion"]["autonomy_enabled"])
        self.assertIn(stranger.request("PUT", AUTONOMY, {
            "enabled": True, "actor_id": actor,
        })[0], (400, 403, 404, 422))
        self.assertEqual(stranger.request("PUT", AUTONOMY, {"enabled": True})[0], 404)
        self.assertIn(owner.request("PUT", AUTONOMY, {"enabled": True},
                                    origin="http://example.test")[0], (401, 403))
        self.assertIn(owner.request("PUT", AUTONOMY, {"enabled": "true"})[0], (400, 422))
        self.assertFalse(any(row["actor_id"] == actor for row in public_entries()))

        OUT.mkdir(exist_ok=True, parents=True)
        old_lore = {row["id"] for row in owner.success("GET", PREFIX + "/lore")["entries"]}
        with local_bridge(lease) as socket:
            self.assertEqual(socket.subprotocol, "xlop.bridge.v3")
            # An enabled lease and online model do not enable autonomy. No
            # scene prompt or public speech is forced on a v3 connection.
            with self.assertRaises(TimeoutError):
                socket.recv(timeout=1.5)
            with sync_playwright() as pw:
                with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                    with browser.new_context(viewport={"width": 390, "height": 844}, has_touch=True,
                                             is_mobile=True, device_scale_factor=1) as phone:
                        page = mobile_account(phone, owner, profile)
                        expect_peer(page, actor)
                        row = page.locator(f'[data-player-id="{actor}"]')
                        expect(row.get_by_test_id("actor-life")).to_be_visible()
                        board = game(page)
                        expect(board).to_have_attribute("data-camera-x", re.compile(r"^\d+$"))
                        own_camera = [board.get_attribute(f"data-camera-{axis}") for axis in ("x", "y")]
                        row.get_by_test_id("follow-ai").tap()
                        expect(board).to_have_attribute("data-follow-id", actor)
                        expect(page.get_by_test_id("camera-status")).to_contain_text("Průzkumník AI")
                        expect(board).to_have_attribute("data-camera-x", re.compile(r"^\d+$"))
                        camera = [board.get_attribute(f"data-camera-{axis}") for axis in ("x", "y")]
                        original = next(p for p in json.loads(board.get_attribute("data-players")) if p["id"] == actor)

                        public_text = "Veřejná věta, která nesmí jít modelu."
                        chat = page.get_by_test_id("chat-log")
                        page.get_by_test_id("chat-input").fill(public_text)
                        page.get_by_test_id("chat-send").tap()
                        expect(chat).to_contain_text(public_text)
                        page.get_by_test_id("chat-address").tap()
                        dialog = page.get_by_test_id("imagination-dialog")
                        expect(dialog).to_be_visible()
                        expect(dialog).to_contain_text("ne do veřejného chatu")
                        expect(page.get_by_test_id("dialogue-actor")).to_have_value(actor)
                        expect(page.get_by_test_id("dialogue-send")).to_be_disabled()
                        page.get_by_test_id("open-ai-settings").tap()
                        page.get_by_test_id("dialogue-sharing").check()
                        page.get_by_test_id("memory-save").tap()
                        # Tabs deliberately ignore navigation while a write is in flight.
                        expect(page.locator("#imagination-feedback")).to_have_text("Nastavení souhlasu je uložené.")
                        expect(page.get_by_test_id("memory-save")).to_be_enabled()
                        dialogue_tab = page.get_by_test_id("imagination-tab-dialogue")
                        dialogue_tab.tap()
                        expect(dialogue_tab).to_have_attribute("aria-current", "true")
                        expect(page.get_by_test_id("dialogue-send")).to_be_enabled()

                        self.assertTrue(owner.success("PUT", AUTONOMY, {
                            "enabled": True,
                        })["companion"]["autonomy_enabled"])
                        goal = task(socket, "goal")
                        self.assertNotIn(public_text, json.dumps(goal, ensure_ascii=False))
                        self.assertIn("rest", {c["id"] for c in goal["context"]["choices"]})
                        destination = next(c for c in goal["context"]["choices"] if c["id"] == "sign")
                        self.assertFalse(any(row["actor_id"] == actor for row in public_entries()))
                        private_text = "Jak se jmenuje vesnice?"
                        private_reply = "Vesnice se jmenuje Gemma Village."
                        page.get_by_test_id("dialogue-text").fill(private_text)
                        page.get_by_test_id("dialogue-send").tap()
                        expect(page.get_by_test_id("dialogue-log")).to_contain_text(private_text)
                        expect(page.get_by_test_id("dialogue-availability")).to_contain_text("zpracovává")
                        self.assertEqual(result(socket, goal, {"type": "goal", "goal_id": "sign"}), "applied")
                        direct = task(socket, "dialogue")
                        self.assertEqual(direct["context"]["history"], [{"role": "human", "text": private_text}])
                        self.assertNotIn(public_text, json.dumps(direct, ensure_ascii=False))
                        self.assertEqual(result(socket, direct, {"type": "chat", "text": private_reply}), "applied")
                        expect(page.get_by_test_id("dialogue-log")).to_contain_text(private_reply, timeout=12_000)
                        page.get_by_test_id("close-imagination").tap()
                        expect(chat).not_to_contain_text(private_reply)
                        expect(chat.locator('[data-kind="ai"]')).to_have_count(0)
                        page.wait_for_function(
                            """({camera, actor, nx, ny}) => {
                              const d = document.querySelector('[data-testid=game-canvas]').dataset;
                              const found = JSON.parse(d.players).find(p => p.id === actor);
                              return d.followId === actor && found && (nx !== found.x || ny !== found.y) &&
                                (d.cameraX !== camera[0] || d.cameraY !== camera[1]);
                            }""",
                            arg={"camera": camera, "actor": actor, "nx": original["x"], "ny": original["y"]},
                            timeout=25_000,
                        )
                        page.screenshot(path=OUT / "autonomous-camera-mobile.png")
                        page.get_by_test_id("return-camera").tap()
                        expect(board).to_have_attribute("data-follow-id", "")
                        expect(page.get_by_test_id("camera-controls")).to_be_hidden()
                        for axis, center in zip(("x", "y"), own_camera):
                            expect(board).to_have_attribute(f"data-camera-{axis}", center)
                        # Remove the only game player before trip completion. The
                        # owner session is still usable via HTTP, not via a game WS.
                        page.close()

            self.assertFalse(any(row["actor_id"] == actor and row["kind"] == "visit"
                                 for row in public_entries()))
            # An autonomous lore task follows a genuine visit even in an empty
            # world; there can be no 'scene' or arbitrary chat proposal here.
            creative = task(socket, "lore", timeout=90)
            self.assertEqual(creative["context"]["category"], "legend")
            self.assertEqual(creative["context"]["landmark"], destination["label"])
            self.assertEqual(result(socket, creative, {
                "type": "lore", "category": "legend", "title": "Záhada u cedule",
                "text": "Pod cedulí prý v noci spí malý oblak.",
            }), "applied")
            lore = await_lore(owner, old_lore)
            self.assertEqual((lore["actorId"], lore["status"], lore["category"]),
                             (actor, "pending", "legend"))
            events = [row for row in public_entries() if row["actor_id"] == actor]
            self.assertCountEqual([row["kind"] for row in events], ["visit", "goal_completed", "rest", "legend"])
            self.assertTrue(all(row["place"] == destination["label"] for row in events))
            self.assertFalse(any(private_text in json.dumps(row, ensure_ascii=False) for row in events))
            self.assertEqual(len({row["id"] for row in events}), len(events))
            with owner.game(profile) as (_, welcome):
                companion = next(p for p in welcome["players"] if p["id"] == actor)
                self.assertEqual((companion["x"], companion["y"]), (WORLD["sign"]["x"], WORLD["sign"]["y"]))
            self.assertFalse(owner.success("PUT", AUTONOMY, {"enabled": False})["companion"]["autonomy_enabled"])
            with self.assertRaises(TimeoutError):
                socket.recv(timeout=1.5)

        if SECOND:
            with build_opener(ProxyHandler({})).open(safe_origin(SECOND) + "/api/v1/chronicle", timeout=5) as response:
                foreign = json.load(response)["entries"]
            self.assertFalse(any(row["actor_id"] == actor for row in foreign))

        if RESTART:
            subprocess.run(shlex.split(RESTART), check=True, timeout=90)
            for _ in range(60):
                try:
                    restarted = [row for row in public_entries() if row["actor_id"] == actor]
                    break
                except (OSError, ValueError, AssertionError):
                    time.sleep(.3)
            else:
                self.fail("API did not become ready after restart")
            self.assertEqual(restarted, events)
            self.assertFalse(owner.success("GET", "/companion")["companion"]["autonomy_enabled"])
            self.assertTrue(owner.success("GET", "/companion")["companion"]["paired"])

    def test_owner_stop_rejects_pending_goal_without_revoking_private_dialogue(self):
        owner, profile, actor, lease = persona("Vypínatelná AI")
        self.addCleanup(owner.success, "POST", "/companion/disconnect")
        owner.success("PATCH", PREFIX + "/state", {"share": True, "remember": False})
        owner.success("PUT", AUTONOMY, {"enabled": True})
        with local_bridge(lease) as socket:
            proposed = task(socket, "goal")
            self.assertIn("rest", {c["id"] for c in proposed["context"]["choices"]})
            owner.success("PUT", AUTONOMY, {"enabled": False})
            propose(socket, proposed, {"type": "goal", "goal_id": "rest"})
            packet = wait_message(socket, "result")
            self.assertEqual((packet["requestId"], packet["status"], packet["reason"]),
                             (proposed["requestId"], "rejected", "disabled"))
            self.assertFalse(any(row["actor_id"] == actor for row in public_entries()))
            self.assertTrue(owner.success("GET", "/companion")["companion"]["paired"])

            owner.success("POST", PREFIX + "/dialogue", {"actorId": actor, "text": "Jsi vzhůru?"})
            direct = task(socket, "dialogue")
            self.assertEqual(result(socket, direct, {"type": "chat", "text": "Ano, jsem tady."}), "applied")
            with owner.game(profile) as (_, welcome):
                companion = next(p for p in welcome["players"] if p["id"] == actor)
                self.assertEqual(companion["life_state"], "idle")
                self.assertIsNone(companion.get("goal_label"))
            with self.assertRaises(TimeoutError):
                socket.recv(timeout=1.5)
