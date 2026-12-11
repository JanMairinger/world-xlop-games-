"""Desktop discovery and touch atlas on the same real staged server."""
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from test_genesis import gateway_route
from test_life import mobile_account
from test_multiplayer import BASE, EXEC, OUT, expect_pos, game, join
from retro_browser import CHROMIUM, RETRO, WALK, switch
from test_profiles_ai import AccountClient


class EvolutionBrowserAcceptance(unittest.TestCase):
    def test_gateway_discovery_and_responsive_shared_atlas(self):
        account = AccountClient()
        _, profile = account.register("Průzkumnice Evolution")
        OUT.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=CHROMIUM) as browser:
                desktop = browser.new_context(viewport={"width": 1280, "height": 900}, has_touch=True)
                mobile = browser.new_context(viewport={"width": 390, "height": 844}, is_mobile=True,
                                             has_touch=True, device_scale_factor=1)
                human = mobile_account(desktop, account, profile)
                phone = mobile.new_page()
                join(phone, "Poutnik")
                expect(human.get_by_test_id("open-overview")).to_be_visible()
                phone.get_by_test_id("open-overview").tap()
                atlas = phone.get_by_test_id("overview-map")
                expect(atlas.locator('[data-area="village"]')).to_be_visible()
                switch(human)
                view = human.get_by_test_id(RETRO)
                view.evaluate('c => { c.dataset.fixture="legacy-transition"; }')
                for key, x, y in (*gateway_route(), *(("ArrowRight", x, 11) for x in range(31, 63))):
                    human.keyboard.press(WALK[key])
                    expect_pos(human, x, y)
                    human.wait_for_timeout(265)
                human.keyboard.press("KeyD")
                expect_pos(human, 64, 11)
                expect(game(human)).to_have_attribute("data-gate-markers", re.compile(r"(?:^| )64,11:←(?: |$)"))
                expect(view).to_have_attribute('data-retro-terrain',re.compile(r'^(?!pending|legacy)[a-z]+$'))
                expect(view).to_have_attribute('data-fixture','legacy-transition')
                expect(view).to_have_attribute('data-retro-pending','0')
                game(human).screenshot(path=OUT / "return-gate-evolution-3d.png")
                expect(human.get_by_test_id("genesis-hint")).to_have_text(
                    "Návrat · Brána mezi staršími kraji: X 64 / Y 11, krok doleva."
                )
                expect(game(human)).to_have_attribute("data-region-id", re.compile(r"^[0-9a-f]{64}$"))
                region = game(human).get_attribute("data-region-id")
                expect(atlas.locator(f'[data-area="{region}"]')).to_be_visible()
                human.get_by_test_id("region-name-form").locator("#region-name").fill("Pohraniční Lyria")
                human.get_by_test_id("region-name-form").get_by_role("button", name="Uložit název").click()
                expect(human.get_by_test_id("region-location")).to_have_text("Pohraniční Lyria")
                expect(phone.get_by_test_id("overview-dialog").get_by_role("list", name="Objevené oblasti")).to_contain_text("Pohraniční Lyria")
                phone.get_by_test_id("overview-zoom-in").tap()
                expect(atlas).to_have_attribute("data-zoom", "1.5")
                phone.get_by_test_id("overview-fit").tap()
                expect(atlas).to_have_attribute("data-zoom", "1")
                human.screenshot(path=OUT / "evolution-frontier-desktop.png")
                phone.get_by_test_id("overview-dialog").screenshot(path=OUT / "evolution-atlas-phone.png")
                game(human).focus()
                human.keyboard.press("KeyA")
                expect_pos(human,62,11)
                expect(view).to_have_attribute('data-retro-terrain','legacy')
                expect(view).to_have_attribute('data-fixture','legacy-transition')
