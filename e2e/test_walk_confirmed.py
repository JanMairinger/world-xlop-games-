"""One held direction, one request in flight, no movement after release."""
import unittest

from playwright.sync_api import expect, sync_playwright
from test_multiplayer import EXEC, join, pos
from test_game_mode import DENY_FULLSCREEN, click_mode, touches
from test_retro_adventure import CHROMIUM, switch

# Hide confirmations for a controlled round trip without moving the test
# server's real clock or creating errors in its persistence layer.
PROBE = """(() => {
    window.walkFlow = []; window.walkDelay = 0;
    const listen = WebSocket.prototype.addEventListener;
    WebSocket.prototype.addEventListener = function(type, fn, ...rest) {
        if (type !== 'message') return listen.call(this, type, fn, ...rest);
        return listen.call(this, type, ev => {
            const p = JSON.parse(ev.data);
            if (p.type === 'players') {
                const b = document.querySelector('#game-canvas');
                const me = p.players.find(v => v.id === b?.dataset.selfId);
                if (me && (me.x !== +b.dataset.x || me.y !== +b.dataset.y)) {
                    const receive = () => {
                        window.walkFlow.push(['ack', performance.now(), me.x, me.y]);
                        fn.call(this, ev);
                    };
                    if (window.walkDelay) return setTimeout(receive, window.walkDelay);
                    return receive();
                }
            }
            return fn.call(this, ev);
        }, ...rest);
    };
    const send = WebSocket.prototype.send;
    WebSocket.prototype.send = function(data) {
        const p = JSON.parse(data);
        if (p.type === 'move') window.walkFlow.push(['send', performance.now(), p.dx, p.dy]);
        return send.call(this, data);
    };
})()"""


class ConfirmedWalk(unittest.TestCase):
    def setUp(self):
        pw = self.enterContext(sync_playwright())
        self.browser = pw.chromium.launch(executable_path=EXEC, args=CHROMIUM)
        self.addCleanup(self.browser.close)

    def test_desktop_key_reversals_with_delayed_confirmation_and_background(self):
        with self.browser.new_context(viewport={'width': 1280, 'height': 720}) as ctx:
            page = ctx.new_page()
            page.add_init_script(PROBE)
            page.add_init_script(DENY_FULLSCREEN)
            join(page, 'Potvrzovaná chůze')
            click_mode(page)
            # Delay only the browser's observation of the true authoritative
            # change: 100ms first phase, then 300ms with a direction reversal.
            page.evaluate("window.walkDelay = 100")
            page.keyboard.down('KeyW')
            page.wait_for_function("() => window.walkFlow.filter(x=>x[0]==='ack').length >= 2")
            page.evaluate("window.walkDelay = 300")
            page.keyboard.down('KeyS')
            page.keyboard.up('KeyW')
            page.wait_for_function("() => window.walkFlow.filter(x=>x[0]==='send' && x[3]===1).length >= 2")
            page.keyboard.up('KeyS')
            before = len(page.evaluate("window.walkFlow.filter(x=>x[0]==='send')"))
            page.wait_for_timeout(470)
            flow = page.evaluate('window.walkFlow')
            sends = [x for x in flow if x[0] == 'send']
            self.assertEqual(len(sends), before)
            self.assertTrue(all(b[1] - a[1] >= 249 for a, b in zip(sends, sends[1:])), flow)
            self.assertEqual([x[0] for x in flow], ['send', 'ack'] * len(sends), flow)
            page.keyboard.down('KeyW')
            page.wait_for_function("(n) => window.walkFlow.filter(x=>x[0]==='send').length > n", arg=before)
            page.evaluate("""() => {
                Object.defineProperty(document,'hidden',{value:true,configurable:true});
                document.dispatchEvent(new Event('visibilitychange'));
            }""")
            page.wait_for_timeout(550)
            page.evaluate("""() => {
                delete document.hidden; document.dispatchEvent(new Event('visibilitychange'));
            }""")
            page.wait_for_timeout(380)
            self.assertEqual(len(page.evaluate("window.walkFlow.filter(x=>x[0]==='send')")), before + 1)
            page.keyboard.up('KeyW')

    def test_mobile_3d_joystick_ignores_second_finger_camera_input(self):
        with self.browser.new_context(viewport={'width':844,'height':390}, is_mobile=True,has_touch=True) as ctx:
            page = ctx.new_page()
            page.add_init_script(PROBE)
            page.add_init_script(DENY_FULLSCREEN)
            join(page, 'Plynulá chůze')
            click_mode(page)
            switch(page, hud=True)
            page.evaluate("window.walkDelay = 100")
            cdp = ctx.new_cdp_session(page)
            stick = page.get_by_test_id('mode-joystick').bounding_box()
            x, y = round(stick['x'] + stick['width']/2), round(stick['y'] + stick['height']/2)
            touches(cdp, 'touchStart', (x, y))
            touches(cdp, 'touchMove', (x, y-28))
            touches(cdp, 'touchStart', (x, y-28), (520, 200))
            touches(cdp, 'touchMove', (x, y-28), (520, 140))
            page.wait_for_function("() => window.walkFlow.filter(x=>x[0]==='ack').length >= 3")
            touches(cdp, 'touchCancel')
            before = len(page.evaluate("window.walkFlow.filter(x=>x[0]==='send')"))
            page.wait_for_timeout(400)
            flow = page.evaluate("window.walkFlow")
            sends = [x for x in flow if x[0] == 'send']
            self.assertEqual(len(sends), before)
            self.assertTrue(all(s[2:] == [0,-1] for s in sends), flow)
            self.assertTrue(all(b[1] - a[1] >= 249 for a,b in zip(sends,sends[1:])), flow)
            expect(page.get_by_test_id('retro-canvas')).not_to_have_attribute('data-retro-pitch','0')
            self.assertEqual(pos(page), (14,14-len(sends)))
