"""Fullscreen controls on a real loopback Nginx/API socket, with synthetic identities."""
import json
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from test_infinite_play import north_route, reach_collectible
from test_multiplayer import BASE, EXEC, OUT, WORLD, expect_pos, game, join, pos, self_id
from test_profiles_ai import AccountClient

DENY_FULLSCREEN = """Object.defineProperty(Element.prototype, 'requestFullscreen', {
    value: () => Promise.reject(new Error('fullscreen denied by fixture'))
});"""


def click_mode(page):
    button = page.get_by_test_id('mode-enter')
    if page.evaluate('matchMedia("(any-pointer: coarse)").matches'):
        button.tap()
    else:
        button.click()
    expect(page.locator('html')).to_have_attribute('data-game-mode', 'true')
    expect(game(page).locator('canvas')).to_be_visible()


def assert_full_viewport(page):
    box = game(page).bounding_box()
    v = page.viewport_size
    assert abs(box['x']) <= 1 and abs(box['y']) <= 1, box
    assert abs(box['width'] - v['width']) <= 1 and abs(box['height'] - v['height']) <= 1, (box, v)
    page.wait_for_function("""() => {
        const canvas = document.querySelector('#game-canvas canvas');
        return canvas && canvas.width === innerWidth && canvas.height === innerHeight;
    }""")


def touches(session, phase, *points):
    session.send('Input.dispatchTouchEvent', {
        'type': phase, 'touchPoints': [{'x': x, 'y': y, 'id': i + 1} for i, (x, y) in enumerate(points)],
    })


class GameModeAcceptance(unittest.TestCase):
    def setUp(self):
        OUT.mkdir(exist_ok=True, parents=True)
        pw = self.enterContext(sync_playwright())
        self.browser = pw.chromium.launch(executable_path=EXEC, args=['--disable-dev-shm-usage'])
        self.addCleanup(self.browser.close)

    def test_mobile_layout_fallback_joystick_two_fingers_and_back(self):
        phone = self.browser.new_context(viewport={'width': 390, 'height': 844},
                                         is_mobile=True, has_touch=True, device_scale_factor=1)
        self.addCleanup(phone.close)
        page = phone.new_page()
        page.add_init_script(DENY_FULLSCREEN)
        frames, sockets = [], []

        def observe(ws):
            sockets.append(ws)
            ws.on('framesent', lambda payload: frames.append(json.loads(payload)))

        page.on('websocket', observe)
        join(page, 'Mobil')
        board = game(page)
        sid = self_id(page)
        errors = []
        page.on('pageerror', lambda error: errors.append(str(error)))
        click_mode(page)
        assert_full_viewport(page)
        expect(page.locator('#mode-rotate')).to_be_visible()
        for width in (320, 360, 390):
            page.set_viewport_size({'width': width, 'height': 800})
            assert_full_viewport(page)
            assert page.get_by_test_id('mode-exit').bounding_box()['x'] + 44 <= width
        for width, height in ((640, 360), (800, 360), (844, 390), (1024, 768)):
            page.set_viewport_size({'width': width, 'height': height})
            assert_full_viewport(page)
            expect(page.locator('#mode-rotate')).to_be_hidden()
            expect(page.get_by_test_id('mode-joystick')).to_be_visible()
            assert page.get_by_test_id('mode-action').bounding_box()['x'] > width / 2
        page.set_viewport_size({'width': 844, 'height': 390})
        if page.evaluate('matchMedia("(any-pointer: coarse)").matches') is False:
            self.fail('Touch context not active')

        cdp = phone.new_cdp_session(page)
        stick = page.get_by_test_id('mode-joystick').bounding_box()
        x, y = round(stick['x'] + stick['width'] / 2), round(stick['y'] + stick['height'] / 2)
        sx, sy = pos(page)
        touches(cdp, 'touchStart', (x, y))
        page.wait_for_timeout(225)
        expect_pos(page, sx, sy)  # neutral, no drift
        touches(cdp, 'touchMove', (x, y - 28))
        page.wait_for_function("(origin) => +document.querySelector('#game-canvas').dataset.y <= origin - 2", arg=sy)
        touches(cdp, 'touchEnd')
        released = len([f for f in frames if f['type'] == 'move'])
        page.wait_for_timeout(375)
        assert len([f for f in frames if f['type'] == 'move']) == released
        page.wait_for_function("""() => {
            const b = document.querySelector('#game-canvas');
            return +b.dataset.cameraY === (+b.dataset.y + .5) * 24;
        }""")
        # Axis switch and pointer cancellation use a single existing move timer.
        touches(cdp, 'touchStart', (x, y))
        touches(cdp, 'touchMove', (x + 29, y))
        page.wait_for_timeout(215)
        touches(cdp, 'touchMove', (x, y - 29))
        page.wait_for_timeout(210)
        touches(cdp, 'touchCancel')
        snapshot = len(frames)
        page.wait_for_timeout(390)
        assert len(frames) == snapshot
        last_moves = [(f['dx'], f['dy']) for f in frames if f['type'] == 'move']
        assert (1, 0) in last_moves and (0, -1) in last_moves and all(abs(dx)+abs(dy) == 1 for dx,dy in last_moves)

        # Reach the sign via the normal keyboard path, then use an independent
        # second touch for the action while the joystick still owns pointer one.
        here = pos(page)
        for key, nx, ny in route(here, (14, 10)):
            page.keyboard.press(key)
            expect_pos(page, nx, ny)
            page.wait_for_timeout(150)
        sign = page.get_by_test_id('mode-action')
        expect(sign).to_have_accessible_name('Cedule v okolí')
        page.screenshot(path=OUT / 'game-mode-mobile.png', animations='disabled')
        ab = sign.bounding_box()
        ax, ay = round(ab['x'] + ab['width']/2), round(ab['y'] + ab['height']/2)
        touches(cdp, 'touchStart', (x, y))
        touches(cdp, 'touchStart', (x, y), (ax, ay))
        # Change only the second contact; then release the primary touch.
        touches(cdp, 'touchEnd', (x, y))
        touches(cdp, 'touchEnd')
        expect(page.locator('#lore-dialog')).to_be_visible()
        page.locator('#lore-dialog').get_by_role('button', name='Rozumím').click()
        expect_pos(page, 14, 10)

        page.get_by_test_id('mode-map').tap()
        expect(page.get_by_test_id('overview-dialog')).to_be_visible()
        page.get_by_test_id('close-overview').tap()
        page.get_by_test_id('mode-chat').tap()
        chat = page.get_by_test_id('chat-input')
        expect(chat).to_be_visible()
        chat.fill('Zdravím z krajiny')
        page.keyboard.press('KeyW')
        page.get_by_test_id('chat-send').tap()
        expect(page.get_by_test_id('chat-log')).to_contain_text('Zdravím z krajinyw')
        expect_pos(page, 14, 10)
        page.get_by_test_id('mode-chat').tap()
        page.get_by_test_id('mode-tools').tap()
        expect(page.get_by_test_id('leave')).to_be_visible()
        page.get_by_role('button', name='Profil').filter(visible=True).tap()
        expect(page.locator('#profile-dialog')).to_be_visible()
        page.get_by_role('button', name='Zavřít profil').tap()
        page.get_by_test_id('mode-inventory').tap()
        expect(page.locator('#mode-inventory-panel')).to_be_visible()
        page.get_by_test_id('mode-inventory').tap()
        page.go_back()
        expect(page.locator('html')).not_to_have_attribute('data-game-mode', 'true')
        expect(page.get_by_test_id('move-up')).to_be_visible()
        for _ in range(3):
            click_mode(page)
            page.get_by_test_id('mode-exit').tap()
            expect(page.locator('html')).not_to_have_attribute('data-game-mode', 'true')
            page.wait_for_timeout(170)
        assert len(sockets) == 1 and self_id(page) == sid
        assert not errors, errors

        # Backgrounding and disconnect stop a real held joystick even if the
        # browser loses pointer-up; reconnect keeps the same guest and board.
        click_mode(page)
        touches(cdp, 'touchStart', (x, y))
        touches(cdp, 'touchMove', (x, y + 28))
        page.wait_for_timeout(200)
        page.evaluate("""() => {
            Object.defineProperty(document, 'hidden', { value: true, configurable: true });
            document.dispatchEvent(new Event('visibilitychange'));
            delete document.hidden;
        }""")
        snapshot = len(frames)
        page.wait_for_timeout(400)
        assert len(frames) == snapshot
        touches(cdp, 'touchEnd')
        touches(cdp, 'touchStart', (x, y))
        touches(cdp, 'touchMove', (x, y + 28))
        phone.set_offline(True)
        expect(page.locator('#mode-feedback')).to_contain_text('Obnovuji spojení')
        snapshot = len(frames)
        page.wait_for_timeout(360)
        assert len(frames) == snapshot
        phone.set_offline(False)
        expect(page.locator('#mode-feedback')).to_be_hidden(timeout=15_000)
        touches(cdp, 'touchEnd')
        snapshot = len([f for f in frames if f['type'] == 'move'])
        bridge_retries = len(sockets)
        page.wait_for_timeout(400)
        assert len([f for f in frames if f['type'] == 'move']) == snapshot and len(sockets) == bridge_retries
        assert self_id(page) == sid

    def test_desktop_view_and_signed_frontier(self):
        account = AccountClient()
        _, profile = account.register('Kartografka')
        desktop = self.browser.new_context(viewport={'width': 1280, 'height': 720})
        self.addCleanup(desktop.close)
        terrain, civ = {}, {}

        def receive(payload):
            e = json.loads(payload)
            if e['type'] == 'region' and e['region'].get('version') == 3:
                chunk = e['region']
                terrain.update({(chunk['x']+x, chunk['y']+y): tile
                                for y, row in enumerate(chunk['tiles']) for x, tile in enumerate(row)})
            elif e['type'] == 'civilization':
                civ.update(e)
        desktop.on('page', lambda p: p.on('websocket', lambda s: s.on('framereceived', receive)))
        name, value = account.cookie_header().split('=', 1)
        desktop.add_cookies([{'name': name, 'value': value, 'url': BASE}])
        page = desktop.new_page()
        page.goto(BASE, wait_until='domcontentloaded')
        page.get_by_test_id('open-profile').click()
        expect(page.get_by_test_id('profile-nickname')).to_have_value(profile['nickname'])
        page.get_by_test_id('profile-enter').click()
        expect(page.get_by_test_id('connection')).to_have_attribute('data-state', 'online')
        click_mode(page)
        assert_full_viewport(page)
        expect(page.get_by_test_id('mode-joystick')).to_be_hidden()
        page.keyboard.press('KeyW')
        x, y = WORLD['spawn']['x'], WORLD['spawn']['y']
        expect_pos(page, x, y - 1)
        page.wait_for_timeout(155)
        page.keyboard.press('ArrowDown')
        expect_pos(page, x, y)
        page.wait_for_timeout(155)
        page.screenshot(path=OUT / 'game-mode-desktop.png', animations='disabled')
        page.get_by_test_id('mode-map').click()
        expect(page.get_by_test_id('overview-dialog')).to_be_visible()
        page.get_by_test_id('close-overview').click()
        if page.evaluate('document.fullscreenElement === document.documentElement'):
            page.evaluate("document.exitFullscreen()")
            expect(page.locator('html')).not_to_have_attribute('data-game-mode', 'true')
            page.wait_for_timeout(200)
            click_mode(page)
        for key, x, y in north_route():
            page.keyboard.press(key)
            expect_pos(page, x, y)
            page.wait_for_timeout(148)
        for _ in range(12):
            if pos(page) == (14, -1):
                break
            page.keyboard.press('ArrowUp')
            # When the frontier already exists, wait for the real position
            # acknowledgement before sending another step past the gateway.
            try:
                expect(game(page)).to_have_attribute('data-y', '-1', timeout=450)
                break
            except AssertionError:
                continue
        expect_pos(page, 14, -1)
        expect(game(page)).to_have_attribute('data-region-id', re.compile(r'^[0-9a-f]{64}$'))
        page.get_by_test_id('mode-inventory').click()
        expect(page.get_by_test_id('civilization-title')).to_contain_text('· Předměty')
        expect(page.locator('.mode-no-inventory')).to_be_hidden()
        page.screenshot(path=OUT / 'game-mode-desktop-inventory.png', animations='disabled')
        page.get_by_test_id('mode-inventory').click()
        obj = civ['objects'][0]
        reach_collectible(page, terrain, (obj['x'], obj['y']), (0, -32))
        action = page.get_by_test_id('mode-action')
        expect(action).to_be_enabled()
        label = action.get_attribute('aria-label')
        action.click()
        if label == 'Prozkoumat v okolí':
            page.locator(f'[data-item-action="{obj["id"]}"]').click()
        elif page.locator('html').get_attribute('data-game-panel') != 'inventory':
            page.get_by_test_id('mode-inventory').click()
        expect(page.get_by_test_id('civilization-inventory')).to_contain_text('×1')
        page.get_by_test_id('mode-inventory').click()
        reach_collectible(page, terrain, (14, -1), (0, -32), reach=0)
        page.keyboard.press('ArrowDown')
        expect_pos(page, 14, 1)
        page.get_by_test_id('mode-exit').click()
        expect(page.locator('html')).not_to_have_attribute('data-game-mode', 'true')
        assert self_id(page) == profile['id']


def route(start, target):
    queue = [(start, [])]
    seen = {start}
    for (x, y), steps in queue:
        if (x, y) == target:
            return steps
        for key, dx, dy in (('ArrowRight', 1, 0), ('ArrowUp', 0, -1), ('ArrowLeft', -1, 0), ('ArrowDown', 0, 1)):
            nx, ny = x + dx, y + dy
            if (nx, ny) not in seen and 0 <= nx < WORLD['width'] and 0 <= ny < WORLD['height'] and WORLD['tiles'][ny][nx] in '.=':
                seen.add((nx, ny))
                queue.append(((nx, ny), [*steps, (key, nx, ny)]))
    raise AssertionError((start, target))
