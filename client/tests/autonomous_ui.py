"""Client smoke against Vite preview with routed fixtures (requires Python Playwright).

    WORLD_URL=http://127.0.0.1:4173 python client/tests/autonomous_ui.py

Backend/inference regressions run separately in e2e; this exercises the actual Phaser
renderer and browser UI without touching a world, account, model, or host server.
"""
import json
import os

from playwright.sync_api import expect, sync_playwright


BASE = os.environ.get("WORLD_URL", "http://127.0.0.1:4173")
PROFILE = {"id": "p1", "nickname": "Test", "kind": "human", "worldId": "world", "avatar": "moon"}
WORLD = {
    "id": "world", "name": "Gemma Village", "tileSize": 24, "width": 40, "height": 24,
    "tiles": ["." * 40] * 24, "spawn": {"x": 5, "y": 5},
    "mayor": {"x": 8, "y": 10, "name": "Gemma", "dialogue": "Původní pověst."},
    "sign": {"x": 6, "y": 6, "population": 1, "text": "1B?"},
}
PLAYER = {"id": "p1", "nickname": "Test", "x": 5, "y": 5}
AI = {"id": "a1", "nickname": "Gemma", "kind": "ai", "role": "mayor",
      "x": 22, "y": 12, "life_state": "exploring", "goal_label": "Rozcestí"}
STAMP = "2026-12-07T10:00:00Z"


def exercise(browser, mobile):
    page = browser.new_page(viewport={"width": 390 if mobile else 1280, "height": 850},
                            is_mobile=mobile, has_touch=mobile)
    errors, public, private = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))
    state = {"share": False, "remember": False, "canReview": False}
    companion = {"id": "a1", "name": "Gemma", "model": "gemma3:1b", "personality": "", "avatar": "moon",
                 "autonomy_enabled": False, "paused": False, "sharing": True, "connected": True}
    messages = []
    dialogue = {"pending": False}
    routes = []

    def rest(route):
        path = route.request.url.split("/api/v1/", 1)[1].split("?", 1)[0]
        if path == "auth/me":
            value = {"profile": PROFILE}
        elif path == "companion":
            value = {"companion": companion}
        elif path == "companion/autonomy":
            companion["autonomy_enabled"] = route.request.post_data_json["enabled"]
            value = {"companion": companion}
        elif path == "imagination/state":
            if route.request.method == "PATCH":
                state.update(route.request.post_data_json)
            value = state
        elif path == "imagination/targets":
            value = {"actors": [{"id": "a1", "name": "Gemma", "role": "mayor", "ready": True, "owned": True}]}
        elif path == "imagination/dialogue":
            if route.request.method == "POST":
                private.append(route.request.post_data_json)
                messages[:] = [{"id": "m", "role": "human", "text": private[-1]["text"], "at": STAMP}]
                dialogue.clear()
                dialogue["pending"] = True
            value = {"messages": messages, **dialogue}
        elif path in ("imagination/lore", "imagination/memory"):
            value = {"entries": []}
        elif path == "chronicle":
            value = {"entries": [{"id": "v", "actor_id": "a1", "actor_name": "Gemma", "kind": "visit",
                                   "place": "Rozcestí", "created_at": STAMP}]}
        else:
            raise AssertionError(path)
        route.fulfill(json=value)

    def ws(socket):
        routes.append(socket)

        def message(raw):
            value = json.loads(raw)
            if value["type"] == "join":
                socket.send(json.dumps({"type": "welcome", "selfId": "p1",
                                        "world": WORLD, "players": [PLAYER, AI]}))
            else:
                public.append(value)

        socket.on_message(message)

    page.route("**/api/v1/**", rest)
    page.route_web_socket("**/ws", ws)
    page.add_init_script("sessionStorage.setItem('xlop-world-join-profile-v1', 'true');")
    page.goto(BASE)
    board = page.get_by_test_id("game-canvas")
    expect(board.locator("canvas")).to_be_visible()
    expect(page.get_by_test_id("actor-life")).to_have_text("X 22 / Y 12 · Zkoumá · Rozcestí")
    expect(page.get_by_test_id("mayor-label")).to_have_text("Původní pověst")
    page.get_by_test_id("interact-mayor").click()
    expect(page.locator("#lore-body")).to_have_text("Původní pověst.")
    page.locator("#lore-dialog button[type=submit]").click()

    click = lambda control: page.get_by_test_id(control).tap() if mobile else page.get_by_test_id(control).click()
    click("follow-ai")
    expect(board).to_have_attribute("data-follow-id", "a1")
    expect(board).to_have_attribute("data-camera-x", "540")  # (22 + .5) * 24
    routes[0].send(json.dumps({"type": "players", "players": [PLAYER, {**AI, "x": 23}]}))
    expect(board).to_have_attribute("data-camera-x", "564")  # tracked position, not an unchanged self position
    expect(board).to_have_attribute("data-x", "5")
    click("return-camera")
    expect(board).to_have_attribute("data-follow-id", "")
    expect(board).not_to_have_attribute("data-camera-x", "564")

    page.get_by_test_id("chat-input").fill("Nesdílej veřejný koncept")
    click("chat-address")
    expect(page.get_by_test_id("imagination-dialog")).to_be_visible()
    expect(page.get_by_test_id("dialogue-text")).to_be_disabled()
    assert not public and not private
    click("open-ai-settings")
    page.get_by_test_id("dialogue-sharing").check()
    click("memory-save")
    expect(page.locator("#imagination-feedback")).to_have_text("Nastavení souhlasu je uložené.")
    click("imagination-tab-dialogue")
    expect(page.get_by_test_id("dialogue-actor")).to_have_value("a1")
    expect(page.get_by_test_id("dialogue-text")).to_have_value("")
    page.get_by_test_id("dialogue-text").fill("Kde je Lyria?")
    click("dialogue-send")
    expect(page.get_by_test_id("dialogue-availability")).to_contain_text("zpracovává")
    dialogue.update(pending=False, outcome="timeout")
    expect(page.get_by_test_id("dialogue-availability")).to_contain_text("neodpověděla včas")
    page.get_by_test_id("dialogue-text").fill("Je Lyria za řekou?")
    click("dialogue-send")
    expect(page.get_by_test_id("dialogue-availability")).to_contain_text("zpracovává")
    dialogue.update(pending=False)
    messages.append({"id": "a", "actorId": "a1", "role": "ai", "text": "Za Modrou řekou.", "at": STAMP})
    expect(page.get_by_test_id("dialogue-log")).to_contain_text("Za Modrou řekou.")
    page.get_by_test_id("dialogue-text").fill("Jak se jmenuje řeka?")
    click("dialogue-send")
    expect(page.get_by_test_id("dialogue-availability")).to_contain_text("zpracovává")
    dialogue.update(pending=False, outcome="offline")
    expect(page.get_by_test_id("dialogue-availability")).to_contain_text("offline")
    assert [payload["text"] for payload in private] == [
        "Kde je Lyria?", "Je Lyria za řekou?", "Jak se jmenuje řeka?"
    ]
    assert all(payload["actorId"] == "a1" for payload in private) and not public

    click("imagination-tab-chronicle")
    expect(page.get_by_test_id("chronicle-entry")).to_contain_text("navštívila místo: Rozcestí")
    click("close-imagination")
    expect(page.get_by_test_id("chat-input")).to_have_value("Nesdílej veřejný koncept")
    click("open-profile")
    expect(page.get_by_test_id("ai-autonomy-status")).to_have_text("Vypnuta")
    click("ai-autonomy-toggle")
    expect(page.get_by_test_id("ai-autonomy-status")).to_have_text("Povolena")
    click("ai-autonomy-toggle")
    expect(page.get_by_test_id("ai-autonomy-status")).to_have_text("Vypnuta")
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    with sync_playwright() as runtime:
        browser = runtime.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH"), args=["--no-sandbox"])
        for mobile in (False, True):
            exercise(browser, mobile)
            print("touch Chromium passed" if mobile else "desktop Chromium passed")
