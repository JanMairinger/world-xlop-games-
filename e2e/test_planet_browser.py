"""Echo's atlas on Chromium desktop/mobile with separate guest sessions."""
import json
import unittest

from playwright.sync_api import expect, sync_playwright

from test_multiplayer import EXEC, OUT, expect_pos, game, join, pos, self_id
from test_retro_adventure import CHROMIUM, RETRO, switch


class PlanetBrowser(unittest.TestCase):
    def test_echo_metadata_shared_and_retro_mode_unchanged(self):
        OUT.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=CHROMIUM) as b:
                desk = b.new_context(viewport={"width": 1280, "height": 800})
                phone = b.new_context(viewport={"width": 320, "height": 800},
                                      is_mobile=True, has_touch=True, device_scale_factor=1)
                pages = [desk.new_page(), phone.new_page()]
                ids, metadata = [], []
                for i, p in enumerate(pages):
                    p.bring_to_front()
                    visible = {"village"}
                    def remember(payload):
                        packet = json.loads(payload)
                        if packet["type"] == "overview":
                            visible.update(r["id"] for r in packet["regions"] if r.get("discovered"))

                    p.on("websocket", lambda socket: socket.on("framereceived", remember))
                    join(p, "Kartograf Echo")
                    ids.append(self_id(p))
                    before = pos(p)
                    button = p.get_by_test_id("open-overview")
                    with p.expect_response(lambda r: r.url.endswith("/api/v1/planet")) as response:
                        button.tap() if i else button.click()
                    payload = response.value.json()
                    panel = p.get_by_test_id("planet-dna")
                    expect(panel).to_be_visible()
                    expect(panel).to_contain_text("Echo")
                    expect(panel).to_contain_text("480 km")
                    expect(panel).to_contain_text("25 cm")
                    expect(panel).to_contain_text("384 × 320")
                    map_ = p.get_by_test_id("overview-map")
                    expect(map_.locator('[data-area="village"]')).to_be_visible()
                    actual = map_.locator("[data-area]").evaluate_all("(nodes) => nodes.map(n => n.dataset.area)")
                    self.assertTrue(set(actual) <= visible, (actual, visible))
                    assert not {"terrain", "tiles", "regions"}.intersection(payload)
                    metadata.append(payload)
                    p.screenshot(path=OUT / ("echo-atlas-mobile.png" if i else "echo-atlas-desktop.png"))
                    p.get_by_test_id("close-overview").click()
                    expect_pos(p, *before)
                self.assertNotEqual(*ids)
                self.assertEqual(*metadata)
                desktop = pages[0]
                desktop.bring_to_front()
                before = pos(desktop)
                switch(desktop)
                expect(desktop.get_by_test_id(RETRO)).to_be_visible()
                desktop.get_by_test_id("retro-toggle").click()
                expect(game(desktop).locator("canvas")).to_be_visible()
                expect_pos(desktop, *before)
                self.assertEqual(self_id(desktop), ids[0])
