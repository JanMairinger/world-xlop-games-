"""Desktop and touch pickup/drop through a real browser with an isolated WS fixture.

Run with WORLD_URL=http://127.0.0.1:4179 and a local Vite preview.
"""
import json
import os
from pathlib import Path
from uuid import UUID

from playwright.sync_api import expect, sync_playwright

from genesis_ui import BASE, PLAYER, PROFILE
from infinite_ui import INFINITE, WEST

WELL_ID = "72bdd1d5-78ea-572a-bbe5-4db7265f18e7"
ITEM = {"id": "snow-1", "kind": "snow_bloom", "x": -2, "y": 11}
SETTLEMENT = {"version": 1, "name": "Květinový Brod", "kind": "village",
              "buildings": [{"kind": "house", "x": -6, "y": 12}, {"kind": "well", "x": -4, "y": 12, "id": WELL_ID}],
              "paths": [{"x": x, "y": 11} for x in range(-7, 0)]}


def exercise(browser, mobile, guest=False):
    width = 360 if mobile else 1280
    page = browser.new_page(viewport={"width": width, "height": 840}, has_touch=mobile, is_mobile=mobile)
    packets, errors = [], []
    hero = {**PLAYER, "x": -4, "y": 11}
    page.on("pageerror", lambda error: errors.append(str(error)))

    def ws(socket):
        def send(**packet):
            socket.send(json.dumps(packet))

        def update(*, carrying, settled=True, request_id=None):
            send(type="civilization", region="west" if settled else None,
                 settlement=SETTLEMENT if settled else None,
                 objects=[ITEM] if settled and not carrying else [],
                 inventory=[{"kind": ITEM["kind"], "count": 1}] if carrying else [],
                 **({"request_id": request_id} if request_id else {}))

        def receive(payload):
            packet = json.loads(payload)
            kind = packet["type"]
            packets.append(packet)
            if kind == "join":
                assert packet.get("civilization") is True
                send(type="welcome", selfId="p1", world=INFINITE, players=[hero],
                     **({"resumeToken": "synthetic-only"} if guest else {}))
                send(type="region", region=WEST)
                update(carrying=False)
            elif kind == "move":
                hero["x"] += packet["dx"]
                send(type="players", players=[hero])
            elif kind == "civilization_inspect":
                assert packet == {"type": kind, "building_id": WELL_ID}
                send(type="civilization_building", region="west", building_id=WELL_ID,
                     label="Studna", text="Společná studna stojí u cesty.")
            elif kind == "civilization_pickup":
                assert packet["object_id"] == ITEM["id"] and not guest
                assert UUID(packet["request_id"]).version == 4
                update(carrying=False)  # unrelated area broadcast, not an ack
                update(carrying=True, request_id=packet["request_id"])
            elif kind == "civilization_drop":
                assert packet["kind"] == ITEM["kind"] and not guest
                assert UUID(packet["request_id"]).version == 4
                if len([p for p in packets if p["type"] == kind]) == 1:
                    send(type="error", code="object_capacity", message="V této osadě už není místo.")
                else:
                    update(carrying=False, request_id=packet["request_id"])

        socket.on_message(receive)

    page.route_web_socket("**/ws", ws)
    if not guest:
        page.route("**/api/v1/auth/me", lambda route: route.fulfill(json={"profile": PROFILE}))
        page.add_init_script("sessionStorage.setItem('xlop-world-join-profile-v1', 'true');")
    page.goto(BASE)
    if guest:
        page.get_by_test_id("nickname").fill("Host")
        page.get_by_test_id("join").click()
    expect(page.get_by_test_id("connection")).to_have_attribute("data-state", "online")
    panel = page.get_by_test_id("civilization-panel")
    expect(panel).to_be_visible()
    page.get_by_test_id("civilization-title").click()
    expect(panel).to_have_attribute("open", "")
    expect(page.get_by_test_id("civilization-title")).to_contain_text(SETTLEMENT["name"])
    expect(page.get_by_test_id("civilization-objects")).to_contain_text("Sněžný květ")
    inspect = panel.get_by_role("button", name="Prohlédnout: Studna")
    expect(inspect).to_be_enabled()
    inspect.tap() if mobile else inspect.click()
    detail = page.get_by_test_id("civilization-building-detail")
    expect(detail).to_have_text("Studna: Společná studna stojí u cesty.")
    pickup = panel.get_by_role("button", name="Sebrat: Sněžný květ")
    if guest:
        expect(pickup).to_have_count(0)
        expect(page.get_by_test_id("civilization-place")).to_contain_text("Jako host")
        assert not errors, errors
        return page.close()
    expect(pickup).to_be_disabled()
    if mobile:
        page.get_by_test_id("move-right").tap()
    else:
        page.get_by_test_id("game-canvas").focus()
        page.keyboard.press("ArrowRight")
    expect(pickup).to_be_enabled()
    expect(inspect).to_be_disabled()
    expect(detail).to_be_empty()
    pickup.click()
    expect(pickup).to_have_count(0)
    inv = page.get_by_test_id("civilization-inventory")
    expect(inv).to_contain_text("Sněžný květ ×1")
    if output := os.environ.get("WORLD_EVIDENCE_DIR"):
        Path(output).mkdir(parents=True, exist_ok=True)
        panel.screenshot(path=str(Path(output) / ("inventory-touch.png" if mobile else "inventory-desktop.png")))
    drop = panel.get_by_role("button", name="Položit: Sněžný květ ×1")
    drop.click()
    expect(page.get_by_test_id("civilization-feedback")).to_contain_text("není místo")
    expect(drop).to_be_enabled()
    drop.click()
    expect(inv).to_contain_text("Inventář je prázdný.")
    expect(pickup).to_be_visible()
    assert len({p["request_id"] for p in packets if "request_id" in p}) == 3
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as runtime:
        with runtime.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), args=["--no-sandbox"]) as browser:
            exercise(browser, False)
            exercise(browser, True)
            exercise(browser, True, guest=True)
            print("Civilization Chromium passed desktop + touch + guest")
