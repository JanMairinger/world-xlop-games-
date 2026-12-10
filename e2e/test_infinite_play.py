"""Desktop and 320 px phone through the same authoritative signed world."""
from collections import deque
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from test_life import mobile_account
from test_multiplayer import EXEC, WORLD, OUT, expect_pos, game, join
from test_profiles_ai import AccountClient


def north_route():
    start = WORLD["spawn"]["x"], WORLD["spawn"]["y"]
    pending = deque([(start, ())])
    seen = {start}
    while pending:
        (x, y), path = pending.popleft()
        if (x, y) == (14, 1):
            return path
        for key, dx, dy in (("ArrowRight", 1, 0), ("ArrowLeft", -1, 0),
                             ("ArrowDown", 0, 1), ("ArrowUp", 0, -1)):
            nx, ny = x+dx, y+dy
            if (0 <= nx < WORLD["width"] and 0 <= ny < WORLD["height"]
                    and (nx, ny) not in seen and WORLD["tiles"][ny][nx] in ".="):
                seen.add((nx, ny))
                pending.append(((nx, ny), (*path, (key, nx, ny))))
    raise AssertionError("Original village lost its north gate")


class InfiniteBrowserAcceptance(unittest.TestCase):
    def test_signed_world_reaches_north_and_shares_actual_320px_atlas(self):
        account = AccountClient()
        _, profile = account.register("Průzkumnice severu")
        OUT.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=["--disable-dev-shm-usage"]) as browser:
                desktop = browser.new_context(viewport={"width": 1280, "height": 900}, has_touch=True)
                phone = browser.new_context(viewport={"width": 320, "height": 800}, is_mobile=True,
                                            has_touch=True, device_scale_factor=1)
                scout = mobile_account(desktop, account, profile)
                guest = phone.new_page()
                join(guest, "Sever")
                guest.get_by_test_id("open-overview").tap()
                atlas = guest.get_by_test_id("overview-map")
                expect(atlas.locator('[data-area="village"]')).to_be_visible()
                for key, x, y in north_route():
                    scout.keyboard.press(key)
                    expect_pos(scout, x, y)
                    scout.wait_for_timeout(145)
                # Creation starts only on a real move; wait with normal input.
                for _ in range(10):
                    scout.keyboard.press("ArrowUp")
                    try:
                        expect(game(scout)).to_have_attribute("data-y", "-1", timeout=375)
                        break
                    except AssertionError:
                        continue
                expect_pos(scout, 14, -1)
                expect(game(scout)).to_have_attribute("data-region-id", re.compile(r"^[0-9a-f]{64}$"))
                region = game(scout).get_attribute("data-region-id")
                expect(atlas.locator(f'[data-area="{region}"]')).to_have_attribute("y", "-32")
                form = scout.get_by_test_id("region-name-form")
                form.locator("#region-name").fill("Severní záře")
                form.get_by_role("button", name="Uložit název").click()
                expect(guest.get_by_test_id("overview-dialog").get_by_role("list")).to_contain_text("Severní záře")
                guest.get_by_test_id("overview-zoom-in").tap()
                expect(atlas).to_have_attribute("data-zoom", "1.5")
                guest.get_by_test_id("overview-dialog").screenshot(path=OUT / "infinite-atlas-320.png")
