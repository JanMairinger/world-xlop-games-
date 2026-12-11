"""Loopback Chromium input and projection checks for the existing retro renderer."""
import json
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from test_game_mode import DENY_FULLSCREEN, click_mode, touches
from test_multiplayer import EXEC, OUT, expect_pos, game, join, pos, self_id
from test_retro_adventure import CHROMIUM, DENY_LOCK, RETRO, switch

UPLOAD_PROBE = """(() => {
    window.testUploads = 0;
    const upload = WebGLRenderingContext.prototype.bufferSubData;
    WebGLRenderingContext.prototype.bufferSubData = function (...args) {
        if (this.canvas.classList.contains('retro-canvas')) window.testUploads++;
        return upload.apply(this, args);
    };
})()"""


def angle(page, match):
    expect(page.get_by_test_id(RETRO)).to_have_attribute('data-retro-pitch', match)


def picture(page, device, what):
    page.screenshot(path=OUT / f'retro-pitch-{device}-{what}.png', animations='disabled', scale='css')


def mouse_drag(page, dx, dy):
    b = page.get_by_test_id(RETRO).bounding_box()
    x, y = round(b['x'] + b['width'] * .57), round(b['y'] + b['height'] * .5)
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=4)
    page.mouse.up()


def camera_only(page, frames, before):
    assert (pos(page), len(frames), page.evaluate('window.testUploads')) == before


class RetroPitchAcceptance(unittest.TestCase):
    def setUp(self):
        OUT.mkdir(exist_ok=True, parents=True)
        pw = self.enterContext(sync_playwright())
        self.browser = pw.chromium.launch(executable_path=EXEC, args=CHROMIUM)
        self.addCleanup(self.browser.close)

    def test_mouse_drag_limits_level_and_walk_without_network_from_look(self):
        desktop = self.browser.new_context(viewport={'width': 1280, 'height': 720})
        self.addCleanup(desktop.close)
        page = desktop.new_page()
        page.add_init_script(DENY_LOCK)
        page.add_init_script(UPLOAD_PROBE)
        frames = []
        page.on('websocket', lambda ws: ws.on('framesent', lambda data: frames.append(json.loads(data))))
        join(page, 'Kartograf')
        sid = self_id(page)
        click_mode(page)
        switch(page, hud=True)
        angle(page, '0')
        picture(page, 'desktop', 'horizon')
        before = (pos(page), len(frames), page.evaluate('window.testUploads'))
        mouse_drag(page, 0, -65)
        angle(page, re.compile(r'^33(?:\.\d)?$'))
        picture(page, 'desktop', 'sky')
        mouse_drag(page, 0, -52)
        angle(page, re.compile(r'^60(?:\.\d)?$'))
        mouse_drag(page, 0, -220)
        angle(page, '85')
        mouse_drag(page, 0, 318)
        angle(page, '-79')
        mouse_drag(page, 0, 120)
        angle(page, '-85')
        page.keyboard.press('Home')
        angle(page, '0')
        mouse_drag(page, 0, 107)
        angle(page, re.compile(r'^-55(?:\.\d)?$'))
        picture(page, 'desktop', 'ground')
        mouse_drag(page, 115, -29)
        expect(page.locator('#retro-compass')).to_have_text('V')
        angle(page, re.compile(r'^-40(?:\.\d)?$'))
        camera_only(page, frames, before)
        page.keyboard.press('PageDown')
        angle(page, re.compile(r'^-50(?:\.\d)?$'))
        page.keyboard.press('Home')
        angle(page, '0')
        expect(page.locator('#retro-compass')).to_have_text('V')

        # One east step despite large pitch. No extra wire action is accepted.
        mouse_drag(page, 0, -190)
        angle(page, '85')
        page.keyboard.press('KeyW')
        expect_pos(page, 15, 14)
        self.assertEqual(frames[-1], {'type': 'move', 'dx': 1, 'dy': 0})
        page.get_by_test_id('mode-chat').click()
        page.get_by_test_id('chat-input').focus()
        page.keyboard.press('PageDown')
        angle(page, '85')
        self.assertEqual(pos(page), (15, 14))
        page.get_by_test_id('mode-chat').click()
        page.get_by_test_id('retro-hud-toggle').click()
        expect(page.get_by_test_id(RETRO)).to_have_count(0)
        switch(page, hud=True)
        angle(page, '0')
        self.assertEqual(self_id(page), sid)
        expect_pos(page, 15, 14)

    def test_mobile_vertical_diagonal_simultaneous_walk_and_cancel(self):
        phone = self.browser.new_context(viewport={'width': 844, 'height': 390},
                                         is_mobile=True, has_touch=True, device_scale_factor=2)
        self.addCleanup(phone.close)
        page = phone.new_page()
        page.add_init_script(DENY_FULLSCREEN)
        page.add_init_script(UPLOAD_PROBE)
        frames = []
        page.on('websocket', lambda ws: ws.on('framesent', lambda data: frames.append(json.loads(data))))
        join(page, 'Dotyk')
        click_mode(page)
        switch(page, hud=True)
        angle(page, '0')
        picture(page, 'mobile', 'horizon')
        before = (pos(page), len(frames), page.evaluate('window.testUploads'))
        cdp = phone.new_cdp_session(page)
        touches(cdp, 'touchStart', (520, 208))
        touches(cdp, 'touchMove', (520, 147))
        angle(page, re.compile(r'^31(?:\.\d)?$'))
        picture(page, 'mobile', 'sky')
        touches(cdp, 'touchMove', (520, 94))
        touches(cdp, 'touchEnd')
        angle(page, re.compile(r'^58(?:\.\d)?$'))
        touches(cdp, 'touchStart', (520, 86))
        touches(cdp, 'touchMove', (520, 316))
        touches(cdp, 'touchEnd')
        angle(page, re.compile(r'^-59(?:\.\d)?$'))
        picture(page, 'mobile', 'ground')
        touches(cdp, 'touchStart', (520, 224))
        touches(cdp, 'touchMove', (625, 165))
        touches(cdp, 'touchCancel')
        expect(page.locator('#retro-compass')).to_have_text('V')
        angle(page, re.compile(r'^-29(?:\.\d)?$'))
        camera_only(page, frames, before)

        page.get_by_test_id('mode-tools').tap()
        page.get_by_test_id('retro-level').tap()
        angle(page, '0')
        expect(page.locator('#retro-compass')).to_have_text('V')
        page.get_by_test_id('mode-tools').tap()
        stick = page.get_by_test_id('mode-joystick').bounding_box()
        x, y = round(stick['x']+stick['width']/2), round(stick['y']+stick['height']/2)
        # Start right-hand look first; adding the joystick must not seize it.
        touches(cdp, 'touchStart', (510, 210))
        touches(cdp, 'touchStart', (510, 210), (x, y))
        touches(cdp, 'touchMove', (510, 135), (x, y-28))
        angle(page, re.compile(r'^38(?:\.\d)?$'))
        page.wait_for_function("() => +document.querySelector('#game-canvas').dataset.x > 14")
        touches(cdp, 'touchCancel')
        frame_count = len(frames)
        page.wait_for_timeout(400)
        angle(page, re.compile(r'^38(?:\.\d)?$'))
        self.assertEqual(len(frames), frame_count)
        self.assertTrue(all(f['dy'] == 0 and f['dx'] == 1 for f in frames[before[1]:]))

    def test_pointer_lock_vertical_mouse_path_and_escape(self):
        page = self.browser.new_page(viewport={'width': 1280, 'height': 720})
        self.addCleanup(page.close)
        join(page, 'Myš')
        click_mode(page)
        switch(page, hud=True)
        b = page.get_by_test_id(RETRO).bounding_box()
        x, y = b['width']*.58, b['height']*.52
        page.mouse.click(x, y)
        page.wait_for_function("() => document.pointerLockElement?.classList.contains('retro-canvas')",
                               timeout=4000)
        # Headless CDP absolute moves do not supply native relative deltas.
        # With the real browser lock held, deliver the relative input packet.
        page.get_by_test_id(RETRO).dispatch_event('mousemove', {
            'bubbles': True, 'movementX': 0, 'movementY': -95,
        })
        angle(page, re.compile(r'^[1-9]\d*(?:\.\d)?$'))
        expect_pos(page, 14, 14)
        # A native Escape or the application's Escape handler must release.
        page.keyboard.press('Escape')
        page.wait_for_function('() => document.pointerLockElement === null')
