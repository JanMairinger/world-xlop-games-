"""Phase A: opt-in real WebGL, unchanged authoritative local multiplayer and 2D fallback."""
import json
import re
import time
import unittest

from playwright.sync_api import expect, sync_playwright

from test_game_mode import DENY_FULLSCREEN, click_mode, route, touches
from test_imagination import persona
from test_multiplayer import EXEC, OUT, expect_peer, expect_pos, game, join, pos, screenshot_on_failure, self_id
from test_profiles_ai import bridge, context, propose

CHROMIUM = ['--disable-dev-shm-usage', '--use-gl=angle', '--use-angle=swiftshader', '--enable-unsafe-swiftshader']
RETRO = 'retro-canvas'
WALK = {'ArrowUp': 'KeyW', 'ArrowDown': 'KeyS', 'ArrowLeft': 'KeyA', 'ArrowRight': 'KeyD'}
DENY_LOCK = """Element.prototype.requestPointerLock = () => Promise.reject(new Error('fixture: denied'));"""


def switch(page, hud=False):
    selector = 'retro-hud-toggle' if hud else 'retro-toggle'
    button = page.get_by_test_id(selector)
    button.tap() if page.evaluate('matchMedia("(any-pointer: coarse)").matches') else button.click()
    try:
        expect(page.get_by_test_id(RETRO)).to_have_attribute('data-retro-draws', re.compile('[12]'))
    except AssertionError:
        print([msg.text for msg in page.console_messages() if msg.type in ('error','warning')], flush=True)
        raise


def walk(page, path, *, relative=True):
    for key, x, y in path:
        page.keyboard.press(WALK[key] if relative else key)
        expect_pos(page, x, y)
        page.wait_for_timeout(146)


def cross_north_gate(page, socket, player_id, outbound):
    """Retry a rejected move, never a move with a delayed position response."""
    def result(payload):
        packet = json.loads(payload)
        if packet['type'] == 'error':
            return True
        return packet['type'] == 'players' and any(
            p['id'] == player_id and (p['x'], p['y']) != (14, 1)
            for p in packet['players']
        )

    deadline = time.monotonic() + 10
    replies = []
    while time.monotonic() < deadline:
        count = len(outbound)
        with socket.expect_event('framereceived', predicate=result,
                                 timeout=max(1, (deadline - time.monotonic()) * 1000)) as incoming:
            page.keyboard.press('KeyW')
        # A tap must issue one northbound movement, never two.
        assert outbound[count:] == [{'type': 'move', 'dx': 0, 'dy': -1}], outbound[count:]
        reply = json.loads(incoming.value)
        if reply['type'] == 'players':
            player = next(p for p in reply['players'] if p['id'] == player_id)
            assert (player['x'], player['y']) == (14, -1), player
            expect_pos(page, 14, -1)
            return
        replies.append(reply['code'])
        assert reply['code'] in ('region_preparing', 'move_rate'), reply
        expect_pos(page, 14, 1)
        # Rate limit / async region admission. Only a rejection permits a retry.
        page.wait_for_timeout(175)
    raise AssertionError(f'North gate never admitted a move: {replies}')


class RetroAdventureAcceptance(unittest.TestCase):
    def setUp(self):
        OUT.mkdir(exist_ok=True, parents=True)
        pw = self.enterContext(sync_playwright())
        self.browser = pw.chromium.launch(executable_path=EXEC, args=CHROMIUM)
        self.addCleanup(self.browser.close)

    @screenshot_on_failure
    def test_existing_world_multiplayer_gemma_switch_gate_and_reload(self):
        owner, _, actor, lease = persona('Gemma 3D')
        self.addCleanup(owner.success, 'POST', '/companion/disconnect')
        desktop = self.browser.new_context(viewport={'width': 1280, 'height': 720})
        self.addCleanup(desktop.close)
        other = self.browser.new_context(viewport={'width': 1024, 'height': 680})
        self.addCleanup(other.close)
        scout, classic = desktop.new_page(), other.new_page()
        self.pages_for_evidence.extend([("scout", scout), ("classic", classic)])
        scout.add_init_script(DENY_LOCK)
        sockets, outbound, assets = [], [], []
        errors = []

        def observe(ws):
            sockets.append(ws)
            ws.on('framesent', lambda payload: outbound.append(json.loads(payload)))

        scout.on('websocket', observe)
        scout.on('pageerror', lambda error: errors.append(str(error)))
        scout.on('request', lambda req: assets.append(req.url))
        join(scout, 'Vypravěč')
        join(classic, 'Host')
        self.assertFalse(any('retro-renderer-' in url for url in assets), assets)
        sid = self_id(scout)
        walk(classic, [('ArrowUp', 14, 13), ('ArrowUp', 14, 12)])
        classic_id = self_id(classic)
        expect_peer(scout, classic_id, (14,12))
        click_mode(scout)

        with bridge(lease['token']) as model:
            first = context(model)
            expect_peer(scout, actor)
            expect_peer(classic, actor)
            switch(scout, hud=True)
            self.assertEqual(len([url for url in assets if 'retro-renderer-' in url]), 1)
            canvas = scout.get_by_test_id(RETRO)
            expect(canvas).to_have_attribute('data-retro-actors', '2')
            sample = first['context']
            action = sample['exits'][0]
            moved_ai = (sample['x'] + action['dx'], sample['y'] + action['dy'])
            propose(model, first, {'type': 'move', **action})
            expect_peer(scout, actor, moved_ai)
            expect_peer(classic, actor, moved_ai)
            scout.screenshot(path=OUT / 'retro-adventure-desktop.png', animations='disabled')

            start = pos(scout)
            count = len(outbound)
            # Keyboard look and a mouse drag with denied pointer lock do not send game packets.
            for _ in range(6):
                scout.keyboard.press('ArrowRight')
            expect(scout.locator('#retro-compass')).to_have_text('V')
            b = canvas.bounding_box()
            scout.mouse.move(b['width']*.60, b['height']*.5)
            scout.mouse.down()
            scout.mouse.move(b['width']*.60 + 15, b['height']*.5, steps=3)
            scout.mouse.move(b['width']*.60, b['height']*.5, steps=3)
            scout.mouse.up()
            self.assertIsNone(scout.evaluate('document.pointerLockElement'))
            self.assertEqual(start, pos(scout))
            self.assertEqual(count, len(outbound))
            scout.keyboard.press('KeyW')
            expect_pos(scout, 15, 14)
            expect_peer(classic, sid, (15,14))
            scout.wait_for_timeout(155)
            for _ in range(6):
                scout.keyboard.press('ArrowLeft')
            expect(scout.locator('#retro-compass')).to_have_text('S')
            walk(scout, route((15,14),(14,10)))
            scout.keyboard.press('KeyE')
            expect(scout.locator('#lore-dialog')).to_be_visible()
            scout.locator('#lore-dialog').get_by_role('button', name='Rozumím').click()

            scout.get_by_test_id('mode-chat').click()
            chat = scout.get_by_test_id('chat-input')
            chat.fill('Ahoj z 3D')
            scout.get_by_test_id('chat-send').click()
            expect(classic.get_by_test_id('chat-log')).to_contain_text('Ahoj z 3D')
            scout.get_by_test_id('mode-chat').click()
            for _ in range(3):
                scout.get_by_test_id('retro-hud-toggle').click()
                expect(scout.get_by_test_id(RETRO)).to_have_count(0)
                expect(game(scout).locator('canvas')).to_be_visible()
                switch(scout, hud=True)
                expect(game(scout).locator('canvas')).to_have_count(2)
                expect_pos(scout, 14, 10)
            self.assertEqual(len(sockets), 1)
            desktop.set_offline(True)
            expect(scout.locator('#mode-feedback')).to_contain_text('Obnovuji spojení')
            desktop.set_offline(False)
            expect(scout.locator('#mode-feedback')).to_be_hidden(timeout=15_000)
            expect(scout.get_by_test_id(RETRO)).to_be_visible()
            expect_pos(scout, 14, 10)
            self.assertEqual(self_id(scout), sid)
            count = len(sockets)
            self.assertEqual(count, 2)
            walk(scout, route(pos(scout),(14,1)))
            cross_north_gate(scout, sockets[-1], sid, outbound)
            expect(scout.get_by_test_id(RETRO)).to_have_count(0)
            expect(scout.locator('#mode-feedback')).to_contain_text('Za branou')
            expect(scout.get_by_test_id('retro-hud-toggle')).to_be_disabled()
            scout.wait_for_timeout(170)
            scout.keyboard.press('ArrowDown')
            expect_pos(scout,14,1)
            self.assertEqual(len(sockets), count)
            scout.reload(wait_until='domcontentloaded')
            expect(game(scout)).to_have_attribute('data-self-id', sid)
            expect_pos(scout,14,1)
            expect(scout.get_by_test_id(RETRO)).to_have_count(0)
            self.assertFalse(errors, errors)

    def test_touch_look_joystick_quality_cancel_and_gpu_loss(self):
        phone = self.browser.new_context(viewport={'width':844,'height':390}, is_mobile=True,
                                         has_touch=True, device_scale_factor=2)
        self.addCleanup(phone.close)
        page = phone.new_page()
        page.add_init_script(DENY_FULLSCREEN)
        page.add_init_script("""(() => {
            const original = HTMLCanvasElement.prototype.getContext;
            HTMLCanvasElement.prototype.getContext = function(kind, ...rest) {
                const ctx = original.call(this, kind, ...rest);
                if (kind === 'webgl' && this.classList.contains('retro-canvas')) window.fixtureGL = ctx;
                return ctx;
            };
        })()""")
        outbound, sockets = [], []
        def watch(ws):
            sockets.append(ws)
            ws.on('framesent', lambda payload: outbound.append(json.loads(payload)))
        page.on('websocket', watch)
        join(page,'Dotyk')
        click_mode(page)
        switch(page, hud=True)
        gl = page.get_by_test_id(RETRO)
        self.assertEqual(gl.evaluate('c => [c.width,c.height]'), [640,296])
        page.screenshot(path=OUT / 'retro-adventure-mobile.png', animations='disabled')
        page.get_by_test_id('mode-tools').tap()
        expect(page.get_by_test_id('retro-quality')).to_have_value('low')
        page.get_by_test_id('retro-quality').select_option('normal')
        page.wait_for_function("() => document.querySelector('.retro-canvas').width === 844")
        page.get_by_test_id('retro-quality').select_option('low')
        page.get_by_test_id('mode-tools').tap()

        cdp = phone.new_cdp_session(page)
        stick = page.get_by_test_id('mode-joystick').bounding_box()
        x,y = round(stick['x']+stick['width']/2), round(stick['y']+stick['height']/2)
        touches(cdp,'touchStart',(x,y))
        touches(cdp,'touchMove',(x,y-28))
        touches(cdp,'touchStart',(x,y-28),(510,235))
        touches(cdp,'touchMove',(x,y-28),(615,235))
        expect(page.locator('#retro-compass')).to_have_text('V')
        page.wait_for_timeout(225)
        touches(cdp,'touchCancel')
        snapshot = len(outbound)
        page.wait_for_timeout(420)
        self.assertEqual(len(outbound),snapshot)
        moves = [f for f in outbound if f['type']=='move']
        self.assertTrue(moves and all(abs(f['dx'])+abs(f['dy']) == 1 for f in moves), moves)
        here = pos(page)
        page.set_viewport_size({'width':800,'height':360})
        page.wait_for_function("() => document.querySelector('.retro-canvas').height === 288")
        page.evaluate("window.fixtureGL.getExtension('WEBGL_lose_context').loseContext()")
        expect(gl).to_have_count(0)
        expect(page.locator('#mode-feedback')).to_contain_text('3D ztratilo přístup')
        expect_pos(page,*here)
        self.assertEqual(len(sockets),1)
        switch(page,hud=True)
        page.get_by_test_id('mode-exit').tap()
        expect(page.get_by_test_id(RETRO)).to_be_visible()

    def test_failed_webgl_stays_in_classic_without_reconnect(self):
        page = self.browser.new_page()
        self.addCleanup(page.close)
        page.add_init_script("""(() => {
            const original = HTMLCanvasElement.prototype.getContext;
            HTMLCanvasElement.prototype.getContext = function(kind, ...rest) {
                return kind === 'webgl' && this.classList.contains('retro-canvas')
                    ? null : original.call(this, kind, ...rest);
            };
        })()""")
        join(page,'Bez WebGL')
        sid = self_id(page)
        page.get_by_test_id('retro-toggle').click()
        expect(page.locator('#retro-feedback')).to_contain_text('Pokračuješ ve 2D')
        expect(page.get_by_test_id(RETRO)).to_have_count(0)
        page.keyboard.press('ArrowUp')
        expect_pos(page,14,13)
        self.assertEqual(self_id(page),sid)
