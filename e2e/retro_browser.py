"""Common Chromium controls for isolated 3D tests."""
import re

from playwright.sync_api import expect
from test_multiplayer import expect_pos

CHROMIUM = ['--disable-dev-shm-usage', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
RETRO = 'retro-canvas'
WALK = {'ArrowUp': 'KeyW', 'ArrowDown': 'KeyS', 'ArrowLeft': 'KeyA', 'ArrowRight': 'KeyD'}
DENY_LOCK = """Element.prototype.requestPointerLock = () => Promise.reject(new Error('fixture: denied'));"""


def switch(page, hud=False):
    selector = 'retro-hud-toggle' if hud else 'retro-toggle'
    button = page.get_by_test_id(selector)
    button.tap() if page.evaluate('matchMedia("(any-pointer: coarse)").matches') else button.click()
    try:
        expect(page.get_by_test_id(RETRO)).to_have_attribute('data-retro-draws', re.compile(r'^[1-9]\d*$'))
    except AssertionError:
        print([msg.text for msg in page.console_messages() if msg.type in ('error','warning')], flush=True)
        raise


def walk(page, path, *, relative=True):
    for key, x, y in path:
        page.keyboard.press(WALK[key] if relative else key)
        expect_pos(page, x, y)
        page.wait_for_timeout(265)
