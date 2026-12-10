"""Chromium coverage of Evolution rendering and negotiation with synthetic WS data.

Run from the repo root after starting `npm run preview` in client:
  WORLD_URL=http://127.0.0.1:4179 CHROMIUM_PATH=/path/to/chromium python client/tests/evolution_ui.py
"""
import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from genesis_ui import AI, BASE, PLAYER, PROFILE, WORLD

EVOLVED = {**WORLD, "genesis": {"width": 128, "height": 64}, "evolution": True,
           "gateway": {"x": 62, "y": 11}}

LANDS = (
    ("desert", "Zlaté duny", 64, 0, 24, 16, ("........", "..~.....", ".~~~....", "..~.....",
       "========", "...TT...", "........", "..T..T..")),
    ("snow", "Sněžná koruna", 88, 0, 16, 24, ("###.##..", ".##..#..", "...===..", ".....=..",
       "...T.=..", "..TT.=..", "...T.=..", ".....=..")),
    ("wetland", "Modré mokřady", 64, 16, 24, 24, ("~~..~...", ".~~.~~..", "..~..~~.", "==~=====",
       "....~~..", "...~~...", ".~~~....", ".~~..T..")),
    ("mystic", "Šeptající les", 88, 24, 40, 16, ("..T.....", "..TT.##.", "...T.##.", "===..#..",
       "..=....T", "..=..TTT", "..=...TT", "..======")),
)


def chunk(i):
    biome, name, x, y, _, _, tiles = LANDS[i]
    if i == 0:
        y = 8
    return {"id": f"chunk-{i}", "regionId": f"region-{i}", "x": x, "y": y,
            "width": 8, "height": 8, "tiles": tiles, "biome": biome,
            "discovered": True, **({"name": name} if i else {})}


def outlines():
    return [{"id": f"region-{i}", "biome": biome, **({"name": name} if i else {}),
             "x": x, "y": y, "width": w, "height": h, "discovered": True, "version": 2}
            for i, (biome, name, x, y, w, h, _) in enumerate(LANDS)]


def exercise(browser, mobile):
    page = browser.new_page(viewport={"width": 390 if mobile else 1280, "height": 850},
                            is_mobile=mobile, has_touch=mobile)
    packets, errors = [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    state = {"player": {**PLAYER, "x": 62}, "ai": {**AI, "x": 90, "y": 27},
             "overview": outlines()}

    def ws(socket):
        def send(**message):
            socket.send(json.dumps(message))

        def on_message(raw):
            value = json.loads(raw)
            packets.append(value)
            if value["type"] == "join":
                assert value["genesis"] is True and value["evolution"] is True
                send(type="welcome", selfId="p1", world=EVOLVED, players=[state["player"], state["ai"]])
                send(type="overview", regions=state["overview"])
                send(type="region", region={"id": "v1", "x": 59, "y": 0, "width": 5, "height": 20,
                    "tiles": ["." * 5] * 20, "discovered": True, "name": "Stará oblast"})
            elif value["type"] == "move":
                state["player"].update(x=64)
                send(type="region", region=chunk(0))
                send(type="players", players=[state["player"], state["ai"]])
            elif value["type"] == "name_region":
                send(type="region", region={**chunk(0), "name": value["name"]})
                state["overview"][0]["name"] = value["name"]
                send(type="overview", regions=state["overview"])
            elif value["type"] == "follow_region" and value["actor_id"]:
                send(type="region", region=chunk(3))

        socket.on_message(on_message)

    page.route("**/api/v1/auth/me", lambda route: route.fulfill(json={"profile": PROFILE}))
    page.route("**/api/v1/**", lambda route: route.fallback() if route.request.url.endswith("/auth/me")
               else route.fulfill(json={"entries": [], "actors": []}))
    page.route_web_socket("**/ws", ws)
    page.add_init_script("sessionStorage.setItem('xlop-world-join-profile-v1', 'true');")
    page.goto(BASE)
    board = page.get_by_test_id("game-canvas")
    expect(board.locator("canvas")).to_be_visible()
    expect(board).to_have_attribute("data-x", "62")
    if mobile:
        page.get_by_test_id("move-right").tap()
    else:
        page.keyboard.press("ArrowRight")
    expect(board).to_have_attribute("data-x", "64")
    expect(board).to_have_attribute("data-region-id", "region-0")
    expect(page.get_by_test_id("region-location")).to_have_text("Poušť")
    form = page.get_by_test_id("region-name-form")
    expect(form).to_be_visible()
    form.get_by_label("Pojmenuj objevenou oblast").fill("Zlaté duny")
    form.get_by_role("button", name="Uložit název").click()
    expect(page.get_by_test_id("region-location")).to_have_text("Zlaté duny")
    assert [p for p in packets if p["type"] == "name_region"] == [
        {"type": "name_region", "name": "Zlaté duny", "region_id": "region-0"}
    ]

    page.get_by_test_id("open-overview").click()
    atlas = page.get_by_test_id("overview-dialog")
    svg = page.get_by_test_id("overview-map")
    expect(atlas).to_be_visible()
    expect(atlas.get_by_role("list", name="Objevené oblasti")).to_contain_text("Zlaté duny · 24 × 16")
    expect(atlas.get_by_role("list", name="Objevené oblasti")).to_contain_text("Sněžná koruna · 16 × 24")
    expect(svg.locator('[data-area="region-0"]')).to_have_attribute("width", "24")
    expect(svg.locator('[data-kind="self"]')).to_have_attribute("cx", "64.5")
    expect(svg.locator('[data-kind="ai"]')).to_have_attribute("cy", "27.5")
    page.get_by_test_id("overview-zoom-in").click()
    expect(svg).to_have_attribute("data-zoom", "1.5")
    page.get_by_test_id("overview-zoom-out").click()
    expect(svg).to_have_attribute("data-zoom", "1")
    if evidence := os.environ.get("WORLD_EVIDENCE_DIR"):
        Path(evidence).mkdir(parents=True, exist_ok=True)
        atlas.screenshot(path=str(Path(evidence) / f"atlas-{'mobile' if mobile else 'desktop'}.png"))
    page.get_by_test_id("overview-follow").click()
    expect(atlas).to_be_hidden()
    expect(board).to_have_attribute("data-follow-id", "a1")
    expect(page.get_by_test_id("region-location")).to_have_text("Šeptající les")
    page.get_by_test_id("return-camera").click()
    expect(board).to_have_attribute("data-follow-id", "")
    expect(page.get_by_test_id("region-location")).to_have_text("Zlaté duny")
    assert [p for p in packets if p["type"] == "follow_region"] == [
        {"type": "follow_region", "actor_id": "a1"},
        {"type": "follow_region", "actor_id": None},
    ]
    assert not errors, errors
    page.close()


def negotiate(browser):
    page = browser.new_page()
    attempts = []

    def ws(socket):
        def on_message(raw):
            packet = json.loads(raw)
            if packet["type"] != "join":
                return
            attempts.append(packet)
            if "genesis" in packet or "evolution" in packet:
                socket.send(json.dumps({"type": "error", "code": "invalid_join", "message": "legacy"}))
            else:
                legacy = {key: value for key, value in WORLD.items() if key != "genesis"}
                socket.send(json.dumps({"type": "welcome", "selfId": "p1",
                    "world": legacy, "players": [PLAYER]}))
        socket.on_message(on_message)

    page.route_web_socket("**/ws", ws)
    page.goto(BASE)
    page.get_by_test_id("nickname").fill("Legacy")
    page.get_by_test_id("join").click()
    expect(page.get_by_test_id("connection")).to_have_attribute("data-state", "online")
    assert [(p.get("genesis"), p.get("evolution"), p.get("infinite"), p.get("civilization")) for p in attempts] == [
        (True, True, True, True), (True, True, True, None), (True, True, None, None),
        (True, None, None, None), (None, None, None, None),
    ]
    expect(page.get_by_test_id("open-overview")).to_be_hidden()
    page.close()


if __name__ == "__main__":
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), args=["--no-sandbox"])
        for mobile in (False, True):
            exercise(browser, mobile)
            print(f"Evolution {'touch' if mobile else 'desktop'} Chromium passed")
        negotiate(browser)
        print("Evolution negotiation with legacy server passed")
