"""Genesis browser contract smoke against an isolated Vite preview.

WORLD_URL=http://127.0.0.1:4179 CHROMIUM_PATH=/usr/bin/chromium python client/tests/genesis_ui.py
Protocol fixtures here isolate the real Phaser canvas/client; server integration is separate.
"""
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright


BASE = os.environ.get("WORLD_URL", "http://127.0.0.1:4179")
PROFILE = {"id": "p1", "nickname": "Test", "kind": "human", "worldId": "world", "avatar": "moon"}
WORLD = json.loads((Path(__file__).resolve().parents[2] / "shared/world.json").read_text())
WORLD["genesis"] = {"width": 64, "height": 20}
WORLD["tiles"][11] = WORLD["tiles"][11][:-1] + "="
PLAYER = {"id": "p1", "nickname": "Test", "x": 29, "y": 11}
AI = {"id": "a1", "nickname": "Gemma", "kind": "ai", "x": 48, "y": 11}
CHUNK = {"id": "abc001", "x": 30, "y": 0, "width": 13, "height": 20,
         "tiles": ["." * 13] * 20}
AI_CHUNK = {**CHUNK, "id": "abc002", "x": 43, "name": "Lyria"}


def exercise(browser, mobile):
    page = browser.new_page(viewport={"width": 390 if mobile else 1280, "height": 850},
                            is_mobile=mobile, has_touch=mobile)
    packets, errors = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    state = {"player": PLAYER.copy()}

    def ws(socket):
        def send(**message):
            socket.send(json.dumps(message))

        def on_message(raw):
            value = json.loads(raw)
            packets.append(value)
            if value["type"] == "join":
                assert value["genesis"] is True
                send(type="welcome", selfId="p1", world=WORLD, players=[state["player"], AI])
                send(type="region", region={**CHUNK, "tiles": ["impossible"] * 20})
                send(type="region", region={**CHUNK, "x": 20})  # overlaps village, invalid
                send(type="region", region=CHUNK)
                send(type="region", region=AI_CHUNK)
            elif value["type"] == "move":
                state["player"]["x"] = 31
                send(type="players", players=[state["player"], AI])
                send(type="region", region={**CHUNK, "discovered": True, "suggestedName": "Lyrská louka"})
            elif value["type"] == "name_region":
                send(type="region", region={**CHUNK, "discovered": True, "name": value["name"]})

        socket.on_message(on_message)

    page.route("**/api/v1/auth/me", lambda route: route.fulfill(json={"profile": PROFILE}))
    page.route("**/api/v1/**", lambda route: route.fallback() if route.request.url.endswith("/auth/me")
               else route.fulfill(json={"entries": [], "actors": []}))
    page.route_web_socket("**/ws", ws)
    page.add_init_script("sessionStorage.setItem('xlop-world-join-profile-v1', 'true');")
    page.goto(BASE)
    board = page.get_by_test_id("game-canvas")
    expect(board.locator("canvas")).to_be_visible()
    place = page.get_by_test_id("region-location")
    expect(place).to_have_text("Gemma Village")
    expect(board).to_have_attribute("data-x", "29")
    before = int(board.get_attribute("data-camera-x"))
    if mobile:
        page.get_by_test_id("move-right").tap()
    else:
        page.keyboard.press("ArrowRight")
    expect(board).to_have_attribute("data-x", "31")
    expect(board).to_have_attribute("data-region-id", CHUNK["id"])
    page.wait_for_function(
        "before => Number(document.querySelector('#game-canvas').dataset.cameraX) > before", arg=before)
    expect(place).to_have_text("Objevená oblast bez názvu")
    # Terrain around the centered avatar is visible in the actual canvas. Sample
    # a point near the avatar rather than a marker or text overlay.
    assert board.locator("canvas").evaluate("""c => {
      const px = c.getContext('2d').getImageData(c.width/2 + 19, c.height/2 + 16, 1, 1).data;
      return px[1] > px[0] + 8;
    }""")
    form = page.get_by_test_id("region-name-form")
    expect(form).to_be_visible()
    expect(page.get_by_test_id("region-proposal")).to_have_text("Návrh AI: Lyrská louka")
    form.get_by_label("Pojmenuj objevenou oblast").fill("Údolí Aethel")
    form.get_by_role("button", name="Uložit název").click()
    expect(place).to_have_text("Údolí Aethel")
    expect(form).to_be_hidden()
    page.get_by_test_id("follow-ai").click()
    expect(place).to_have_text("Lyria")
    expect(board).to_have_attribute("data-follow-id", "a1")
    page.get_by_test_id("return-camera").click()
    expect(place).to_have_text("Údolí Aethel")
    assert [p for p in packets if p["type"] == "name_region"] == [
        {"type": "name_region", "name": "Údolí Aethel", "region_id": CHUNK["id"]}
    ]
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), args=["--no-sandbox"])
        for mobile in (False, True):
            exercise(browser, mobile)
            print(f"Genesis {'touch' if mobile else 'desktop'} Chromium passed")
