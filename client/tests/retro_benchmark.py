"""Non-gating 2D/3D comparison on the same Gemma Village route (loopback only)."""
import json
import os
import statistics
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'e2e'))
from test_game_mode import DENY_FULLSCREEN, click_mode
from test_multiplayer import EXEC, game, join, pos
from test_retro_adventure import CHROMIUM, switch

DRAW = """(() => {
    window.testDraw = [];
    function measure(proto, method, shouldCount) {
        const original = proto[method];
        proto[method] = function(...args) {
            if (window.testDrawing && shouldCount(this, ...args)) window.testDraw.push(performance.now());
            return original.apply(this, args);
        };
    }
    const original = WebSocket.prototype.send;
    WebSocket.prototype.send = function(message) {
        if (window.testDrawing && typeof message === 'string') {
            if (JSON.parse(message).type === 'move') window.testSends.push(performance.now());
        }
        return original.call(this, message);
    };
    measure(WebGLRenderingContext.prototype, 'clear', ctx => ctx.canvas.classList.contains('retro-canvas'));
    measure(CanvasRenderingContext2D.prototype, 'clearRect', ctx =>
        ctx.canvas.parentElement?.id === 'game-canvas' && !document.documentElement.dataset.retroView);
})()"""


def proc():
    pid = os.getenv('XLOP_BENCH_API_PID')
    if not pid:
        return None
    d = Path('/proc') / str(int(pid))
    stat = (d / 'stat').read_text().rsplit(')', 1)[1].split()
    rss = next(line for line in (d / 'status').read_text().splitlines() if line.startswith('VmRSS:')).split()[1]
    return (int(stat[11]) + int(stat[12])) / os.sysconf('SC_CLK_TCK'), int(rss) / 1024


def p95(items):
    return sorted(items)[int(.95*(len(items)-1))] if items else 0


def sample(browser, width, height, mobile, mode, low=False):
    with browser.new_context(viewport={'width':width,'height':height}, has_touch=mobile,
                             is_mobile=mobile, device_scale_factor=1) as ctx:
        page = ctx.new_page()
        page.add_init_script(DENY_FULLSCREEN)
        page.add_init_script(DRAW)
        join(page, 'Měření')
        click_mode(page)
        if mode:
            switch(page, hud=True)
            if low and not mobile:
                page.get_by_test_id('mode-tools').click()
                page.get_by_test_id('retro-quality').select_option('low')
                page.get_by_test_id('mode-tools').click()
        cdp = ctx.new_cdp_session(page)
        cdp.send('Performance.enable')
        cdp.send('HeapProfiler.collectGarbage')
        page.wait_for_timeout(300)
        metrics = lambda: {p['name']:p['value'] for p in cdp.send('Performance.getMetrics')['metrics']}
        a = metrics()
        api_a = proc()
        start = time.monotonic()
        page.evaluate("""() => {
            window.testSends = []; window.testAcks = []; window.testDraw = [];
            const canvas = document.querySelector('#game-canvas');
            let before = canvas.dataset.y;
            window.testAckObserver = new MutationObserver(() => {
                if (before !== canvas.dataset.y) {
                    before = canvas.dataset.y;
                    window.testAcks.push(performance.now());
                }
            });
            window.testAckObserver.observe(canvas, {attributes:true, attributeFilter:['data-y']});
            window.testDrawing = true;
        }""")
        for i in range(24):
            y = 13 if i % 2 == 0 else 14
            page.keyboard.press('KeyW' if i % 2 == 0 else 'KeyS')
            page.wait_for_function("y => +document.querySelector('#game-canvas').dataset.y === y", arg=y)
            page.wait_for_timeout(145)
        perf = page.evaluate("""() => {
            window.testDrawing = false; window.testAckObserver.disconnect();
            return [window.testDraw, window.testSends, window.testAcks];
        }""")
        elapsed = time.monotonic()-start
        api_b = proc()
        b = metrics()
        frame, sends, acks = perf
        assert len(sends) == len(acks) == 24 and pos(page) == (14,14), (sends,acks)
        latency = [ack-send for ack,send in zip(acks,sends)]
        spacing = [end-begin for begin,end in zip(frame,frame[1:])]
        canvas = page.get_by_test_id('retro-canvas') if mode else game(page).locator('canvas')
        values = canvas.evaluate('c => [c.width,c.height,c.dataset.retroDraws,c.dataset.retroVertices]')
        return {
            'viewport':[width,height], 'mode':'3D low' if mode and low else '3D normal' if mode else '2D',
            'elapsed_s':round(elapsed,2), 'rendered_per_s':round(len(frame)/elapsed,1), 'frame_median_ms':round(statistics.median(spacing),1),
            'frame_p95_ms':round(p95(spacing),1), 'tab_main_thread_task_pct':round(100*(b['TaskDuration']-a['TaskDuration'])/elapsed,1),
            'js_heap_mib':round(b['JSHeapUsedSize']/2**20,2), 'buffer_and_draws':values,
            'ws_moves':len(sends), 'ws_ack_median_ms':round(statistics.median(latency),1),'ws_ack_p95_ms':round(p95(latency),1),
            'api_cpu_s':round(api_b[0]-api_a[0],3) if api_b else None, 'api_rss_mib':round(api_b[1],1) if api_b else None,
        }


if __name__ == '__main__':
    with sync_playwright() as pw, pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
        print(json.dumps([
            sample(browser,w,h,mobile,mode,low=mobile)
            for w,h,mobile in ((844,390,True),(1280,720,False)) for mode in (False,True)
        ],indent=2))
