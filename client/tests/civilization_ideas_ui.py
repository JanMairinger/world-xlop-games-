"""Desktop and touch Chromium, UI contract fixture against a loopback web server."""
import os
from urllib.parse import urlsplit

from playwright.sync_api import expect, sync_playwright
from autonomous_ui import PROFILE, STAMP


def verify(browser, width, available):
    mobile = width < 600
    page = browser.new_page(viewport={"width": width, "height": 850}, has_touch=mobile, is_mobile=mobile)
    entries, requests, errors = [], [], []
    page.on("pageerror", lambda error: errors.append(str(error)))

    def respond(route):
        path = urlsplit(route.request.url).path.split("/api/v1/", 1)[1]
        method = route.request.method
        if path == "auth/me":
            return route.fulfill(json={"profile": PROFILE})
        if path == "imagination/state":
            return route.fulfill(json={"share": False, "remember": False, "canReview": True,
                                       **({"civilizationIdeas": True} if available else {})})
        if path == "imagination/targets":
            return route.fulfill(json={"actors": [{"id": "ai", "name": "Gemma", "role": "companion",
                                                   "ready": True, "owned": True}]})
        if path == "imagination/lore":
            if method == "POST":
                requests.append(route.request.post_data_json)
                if len(requests) == 1:
                    return route.fulfill(status=409, json={"detail": "civilization_settlement_required"})
                entries.append({"id": "1", "actorId": "ai", "actorName": "Gemma", "category": "dream",
                                "title": "Kamenná píšťala", "text": "Mohla by volat poutníky.",
                                "status": "pending", "at": STAMP, "reactions": 0,
                                "civilization": {"kind": "object", "regionId": "fixture"}})
                return route.fulfill(status=202, json={"id": "1", "pending": True})
            return route.fulfill(json={"entries": entries})
        if path == "imagination/lore/1/review":
            assert route.request.post_data_json == {"decision": "approved"}
            entries[0]["status"] = "approved"
            return route.fulfill(json={"id": "1", "status": "approved"})
        return route.fulfill(status=404, json={})

    page.route("**/api/v1/**", respond)
    page.goto(BASE)
    interact = lambda item: page.get_by_test_id(item).tap() if mobile else page.get_by_test_id(item).click()
    interact("open-worldbook")
    picker = page.get_by_test_id("lore-topic")
    expect(page.get_by_test_id("lore-actor").locator('option[value="ai"]')).to_have_count(1)
    if not available:
        expect(picker.locator('option[value="object_idea"]')).to_have_attribute("disabled", "")
        page.close()
        return
    page.get_by_test_id("lore-actor").select_option("ai")
    page.get_by_test_id("lore-category").select_option("legend")
    picker.select_option("settlement_idea")
    expect(page.get_by_test_id("lore-category")).to_have_value("dream")
    expect(page.get_by_test_id("lore-category")).to_have_attribute("disabled", "")
    expect(page.get_by_test_id("civilization-idea-hint")).to_be_visible()
    interact("lore-request")
    expect(page.locator("#imagination-feedback")).to_contain_text("Nejdřív dojdi")
    picker.select_option("object_idea")
    interact("lore-request")
    card = page.get_by_test_id("worldbook-entry")
    expect(card).to_contain_text("Nápad na předmět")
    expect(card).to_contain_text("Ani schválení nemění mapu nebo inventář.")
    interact("lore-approve")
    expect(card).to_contain_text("Schválená fikce")
    assert [r["topic"] for r in requests] == ["settlement_idea", "object_idea"]
    assert all(r == {"actorId": "ai", "category": "dream", "topic": r["topic"]} for r in requests)
    assert not errors, errors
    page.close()


if __name__ == "__main__":
    BASE = os.environ.get("WORLD_URL", "http://127.0.0.1:4173")
    assert urlsplit(BASE).hostname in ("127.0.0.1", "localhost", "::1")
    with sync_playwright() as runtime:
        with runtime.chromium.launch(executable_path=os.environ.get("CHROMIUM_PATH")) as browser:
            for width in (360, 1280):
                verify(browser, width, True)
            verify(browser, 360, False)
    print("Civilization idea review passed on Chromium desktop, touch and legacy backend")
