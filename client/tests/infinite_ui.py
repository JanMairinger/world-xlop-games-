"""Isolated WebSocket contract and real Chromium responsive/atlas regression.

Run from repository root with Vite preview on 127.0.0.1:4179:
 WORLD_EVIDENCE_DIR=/tmp/infinite-screens python client/tests/infinite_ui.py
"""
import json
import os
import re
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from evolution_ui import EVOLVED
from genesis_ui import AI, BASE, PLAYER, PROFILE

INFINITE = {
    **EVOLVED,
    "infinite": {"minX": -64, "minY": -64, "width": 256, "height": 192},
    "gateways": [{"x": 1, "y": 11, "dx": -1, "dy": 0, "toX": -1, "toY": 11}],
}
LUMI = {"id": "lumi-chunk", "regionId": "lumi", "name": "Lumiflora", "biome": "snow",
        "x": 72, "y": 56, "width": 8, "height": 8, "tiles": ["...==..."] * 8,
        "discovered": True}
WEST = {"id": "west-chunk", "regionId": "west", "name": "Západní kraj", "biome": "mystic",
        "x": -8, "y": 8, "width": 8, "height": 8, "tiles": ["...====."] * 8,
        "version": 3, "discovered": True}
NORTH = {**WEST, "id": "north-chunk", "regionId": "north", "name": "Severní kraj",
         "x": 8, "y": -8, "biome": "snow"}
WEST_OUTLINE = {"id": "west", "version": 3, "x": -32, "y": 0, "width": 32, "height": 32,
                "discovered": True, "name": "Západní kraj", "biome": "mystic"}


def exercise(browser, width):
    mobile = width < 600
    page = browser.new_page(viewport={"width": width, "height": 820},
                            device_scale_factor=1, has_touch=mobile, is_mobile=mobile)
    packets, errors = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    hero = {**PLAYER, "x": 73, "y": 59}
    ai = {**AI, "x": -2, "y": 11}

    def ws(socket):
        def send(**message):
            socket.send(json.dumps(message))

        def on_message(raw):
            packet = json.loads(raw)
            packets.append(packet)
            if packet["type"] == "join":
                if packet.get("civilization"):
                    send(type="error", code="invalid_join", message="Phase A")
                    return
                assert packet == {"type": "join", "genesis": True, "evolution": True, "infinite": True}
                send(type="welcome", selfId="p1", world=INFINITE, players=[hero, ai])
                send(type="region", region=LUMI)
                send(type="overview", regions=[WEST_OUTLINE])
            if packet["type"] == "move":
                if packet.get("dy") == -1:
                    send(type="region", region=NORTH)
                    hero.update(x=14, y=-1)
                else:
                    send(type="region", region={**WEST, "id": "bad-overlap", "x": 0})
                    send(type="region", region=WEST)
                    hero.update(x=-1, y=11)
                send(type="players", players=[hero, ai])

        socket.on_message(on_message)

    page.route("**/api/v1/auth/me", lambda route: route.fulfill(json={"profile": PROFILE}))
    page.route_web_socket("**/ws", ws)
    page.add_init_script("sessionStorage.setItem('xlop-world-join-profile-v1', 'true');")
    page.goto(BASE)
    board = page.get_by_test_id("game-canvas")
    expect(board.locator("canvas")).to_be_visible()
    title = page.get_by_test_id("region-location")
    expect(title).to_have_text("Lumiflora")
    overview = page.get_by_test_id("open-overview")
    if mobile:
        # Measure actual wrapped text rather than the container around it.
        measure = title.evaluate("""el => {
          const r = document.createRange();
          r.selectNodeContents(el);
          return {lines: r.getClientRects().length, width: r.getBoundingClientRect().width};
        }""")
        assert measure["lines"] == 1 and measure["width"] > 35, measure
        name, button = title.bounding_box(), overview.bounding_box()
        assert name["x"] + name["width"] <= button["x"]
        assert button["height"] >= 44 and button["x"] + button["width"] <= width
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        if evidence := os.environ.get("WORLD_EVIDENCE_DIR"):
            Path(evidence).mkdir(exist_ok=True, parents=True)
            page.locator(".world .panel-top").screenshot(path=str(Path(evidence) / f"lumiflora-{width}.png"))
    if mobile:
        page.get_by_test_id("move-left").tap()
    else:
        page.keyboard.press("ArrowLeft")
    expect(board).to_have_attribute("data-x", "-1")
    expect(board).to_have_attribute("data-region-id", "west")
    expect(board).to_have_attribute("data-gate-markers", re.compile(r"(?:^| )-1,11:→(?: |$)"))
    if width == 390 and (evidence := os.environ.get("WORLD_EVIDENCE_DIR")):
        board.screenshot(path=str(Path(evidence) / "return-gate-mobile.png"))
    expect(title).to_have_text("Západní kraj")
    expect(page.get_by_test_id("genesis-hint")).to_have_text(
        "Návrat · Západní brána: X -1 / Y 11, krok doprava."
    )
    expect(board).to_have_attribute("data-camera-x", re.compile(r"^-[1-9]\d*$"))
    overview.click()
    atlas = page.get_by_test_id("overview-map")
    expect(atlas).to_have_attribute("viewBox", "-64 -64 256 192")
    expect(atlas.locator('[data-area="west"]')).to_have_attribute("x", "-32")
    expect(atlas.locator('[data-return-gate="Západní brána"]')).to_have_count(1)
    expect(page.get_by_test_id("overview-gates")).to_contain_text("X -1 / Y 11, krok doprava")
    expect(page.get_by_test_id("overview-gates")).to_contain_text("X 64 / Y 11, krok doleva")

    expect(atlas.locator('[data-kind="self"]')).to_have_attribute("cx", "-0.5")
    page.get_by_test_id("overview-zoom-in").click()
    expect(atlas).to_have_attribute("data-zoom", "1.5")
    atlas.focus()
    zoomed = atlas.get_attribute("viewBox")
    for _ in range(16):
        page.keyboard.press("ArrowRight")
    expect(atlas).not_to_have_attribute("viewBox", zoomed)
    page.get_by_test_id("overview-fit").click()
    expect(atlas).to_have_attribute("viewBox", "-64 -64 256 192")
    if width == 390 and (evidence := os.environ.get("WORLD_EVIDENCE_DIR")):
        page.get_by_test_id("overview-dialog").screenshot(path=str(Path(evidence) / "infinite-atlas-mobile.png"))
    page.get_by_test_id("overview-follow").click()
    expect(board).to_have_attribute("data-follow-id", "a1")
    page.get_by_test_id("return-camera").click()
    expect(board).to_have_attribute("data-follow-id", "")
    assert {"type": "follow_region", "actor_id": "a1"} in packets
    # The west step was confirmed above. The atlas actions can take less
    # than a single 250 ms walk interval on a fast runner; the north tap
    # must begin in the next interval rather than testing a dropped tap.
    page.wait_for_timeout(265)
    sent = sum(packet["type"] == "move" for packet in packets)
    if mobile:
        page.get_by_test_id("move-up").tap()
    else:
        page.keyboard.press("ArrowUp")
    expect(board).to_have_attribute("data-y", "-1")
    assert sum(packet["type"] == "move" for packet in packets) == sent + 1
    expect(board).to_have_attribute("data-region-id", "north")
    expect(title).to_have_text("Severní kraj")
    expect(board).to_have_attribute("data-camera-y", re.compile(r"^-[1-9]\d*$"))
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), args=["--no-sandbox"])
        for width in (320, 360, 390, 1280):
            exercise(browser, width)
            print(f"Infinite Chromium passed at {width}px")
        browser.close()
