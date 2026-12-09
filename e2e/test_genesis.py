"""New terrain through the real browser and two authoritative game sessions."""
from collections import deque
import unittest

from playwright.sync_api import expect, sync_playwright

from test_profiles_ai import AccountClient
from test_multiplayer import BASE, EXEC, WORLD, expect_peer, expect_pos, game, join, pos, self_id


def gateway_route():
    start = WORLD["spawn"]["x"], WORLD["spawn"]["y"]
    pending = deque([(start, ())])
    seen = {start}
    while pending:
        (x, y), path = pending.popleft()
        if (x, y) == (28, 11):
            return (*path, ("ArrowRight", 29, 11), ("ArrowRight", 30, 11))
        for key, dx, dy in (("ArrowRight", 1, 0), ("ArrowLeft", -1, 0),
                            ("ArrowDown", 0, 1), ("ArrowUp", 0, -1)):
            nx, ny = x + dx, y + dy
            if ((nx, ny) not in seen and 0 <= nx < WORLD["width"]
                    and 0 <= ny < WORLD["height"] and WORLD["tiles"][ny][nx] in ".="):
                seen.add((nx, ny))
                pending.append(((nx, ny), (*path, (key, nx, ny))))
    raise AssertionError("Village lost its Genesis exit")


class GenesisBrowserAcceptance(unittest.TestCase):
    def test_mobile_scout_sees_same_world_as_desktop(self):
        account = AccountClient()
        _, profile = account.register("Průzkumník Genesis")
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                desktop = browser.new_context(viewport={"width": 1280, "height": 900})
                phone = browser.new_context(viewport={"width": 390, "height": 844},
                                            has_touch=True, is_mobile=True, device_scale_factor=1)
                name, value = account.cookie_header().split("=", 1)
                desktop.add_cookies([{"name": name, "value": value, "url": BASE}])
                human = desktop.new_page()
                human.goto(BASE, wait_until="domcontentloaded")
                human.get_by_test_id("open-profile").click()
                expect(human.get_by_test_id("profile-nickname")).to_have_value(profile["nickname"])
                human.get_by_test_id("profile-enter").click()
                expect(human.get_by_test_id("connection")).to_have_attribute("data-state", "online")
                guest = phone.new_page()
                join(guest, "Genesis")
                expect_peer(guest, self_id(human), pos(human))
                human.locator("body").click(position={"x": 1, "y": 1})
                for key, x, y in gateway_route():
                    human.keyboard.press(key)
                    expect_pos(human, x, y)
                    human.wait_for_timeout(145)
                expect_peer(guest, self_id(human), (30, 11))
                region = game(human).get_attribute("data-region-id")
                self.assertRegex(region or "", r"^[0-9a-f]{64}$")
                name = human.get_by_test_id("region-name-form")
                expect(name).to_be_visible()
                name.locator("#region-name").fill("Lyrijská stráž")
                name.get_by_role("button", name="Uložit název").click()
                expect(human.get_by_test_id("region-location")).to_contain_text("Lyrijská stráž")
                for key, x, y in gateway_route():
                    guest.get_by_test_id("move-" + key.removeprefix("Arrow").lower()).tap()
                    expect_pos(guest, x, y)
                    guest.wait_for_timeout(145)
                expect(game(guest)).to_have_attribute("data-region-id", region)
                expect(guest.get_by_test_id("region-location")).to_have_text(
                    human.get_by_test_id("region-location").inner_text())
                expect(guest.get_by_test_id("region-name-form")).to_be_hidden()
