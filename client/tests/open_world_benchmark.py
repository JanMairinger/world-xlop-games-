"""Loopback A/B of identical 3D village route, plus the same route outside it."""
import json
import os
import statistics
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright, expect

sys.path.insert(0,str(Path(__file__).resolve().parents[2]/'e2e'))
import test_multiplayer as mp
from retro_benchmark import DRAW, p95, proc
from test_game_mode import DENY_FULLSCREEN, click_mode, route
from test_open_world_3d import READY, step
from test_retro_adventure import CHROMIUM, RETRO, switch, walk

# Retain the old A/B timings, additionally count actual GL draw/mesh operations.
PROBE = DRAW + """;(() => {
  const count = (name, field) => {
    const original = WebGLRenderingContext.prototype[name];
    WebGLRenderingContext.prototype[name] = function(...args) {
      if (window.testDrawing && this.canvas.classList.contains('retro-canvas')) window[field]++;
      return original.apply(this,args);
    };
  };
  count('drawArrays','testCalls');
  count('bufferData','testUploads');
})()"""


def sample(browser, target, label, mobile, outside=False):
    with browser.new_context(viewport={'width':844,'height':390} if mobile else {'width':1280,'height':720},
                             has_touch=mobile,is_mobile=mobile,device_scale_factor=1) as ctx:
        page = ctx.new_page()
        page.add_init_script(DENY_FULLSCREEN)
        page.add_init_script(PROBE)
        sockets, outbound = [], []
        def watch(ws):
            sockets.append(ws)
            ws.on('framesent',lambda s: outbound.append(json.loads(s)))
        page.on('websocket',watch)
        if urlsplit(target).scheme != 'http' or urlsplit(target).hostname not in ('127.0.0.1','localhost','::1'):
            raise RuntimeError('Benchmark requires a disposable loopback stack')
        original, mp.BASE = mp.BASE, target
        try:
            mp.join(page, 'Měření Echo')
        finally:
            mp.BASE = original
        click_mode(page)
        switch(page,hud=True)
        a,b = (14,14),(14,13)
        if outside:
            walk(page,route(mp.pos(page),(14,1)))
            step(page,sockets[0],mp.self_id(page),'ArrowUp',(14,-1),retry=True)
            expect(page.get_by_test_id(RETRO)).to_have_attribute('data-retro-terrain',READY)
            a,b = (14,-1),(14,-2)
        canvas = page.get_by_test_id(RETRO)
        cdp = ctx.new_cdp_session(page)
        cdp.send('Performance.enable')
        cdp.send('HeapProfiler.collectGarbage')
        page.wait_for_timeout(350)
        metrics = lambda: {p['name']:p['value'] for p in cdp.send('Performance.getMetrics')['metrics']}
        begin, apib, framesb = metrics(),proc(),len(outbound)
        page.evaluate("""() => {
          window.testDrawing=true; window.testDraw=[]; window.testSends=[];
          window.testCalls=window.testUploads=0;
        }""")
        start = time.monotonic()
        for i in range(24):
            page.keyboard.press('KeyS' if i%2 else 'KeyW')
            mp.expect_pos(page,*(a if i%2 else b))
            page.wait_for_timeout(265)
        elapsed = time.monotonic()-start
        result = page.evaluate("""() => {
          window.testDrawing=false;
          return [window.testDraw,window.testSends,window.testCalls,window.testUploads];
        }""")
        frame, sends, calls, uploads = result
        after, apia = metrics(),proc()
        assert len(outbound)-framesb == len(sends) == 24, outbound[framesb:]
        all_spacing = [end-begin for begin,end in zip(frame,frame[1:])]
        spacing = [duration for duration in all_spacing if 0 < duration < 140]
        assert spacing, frame
        visual = canvas.evaluate('c => ({size:[c.width,c.height],...c.dataset})')
        return dict(build=label,quality='mobile Low' if mobile else 'desktop Normal',
                    scene='signed north' if outside else 'Gemma Village', frames=len(frame),
                    elapsed_s=round(elapsed,2), median_active_frame_ms=round(statistics.median(spacing),2),
                    p95_active_frame_ms=round(p95(spacing),2),
                    p95_all_frame_ms=round(p95(all_spacing),2), max_frame_ms=round(max(all_spacing),2),
                    webgl_draws_per_frame=round(calls/len(frame),2),
                    static_uploads_during_route=uploads,
                    task_s=round(after['TaskDuration']-begin['TaskDuration'],3),
                    heap_mib=round(after['JSHeapUsedSize']/2**20,2), moves=len(sends), actor=mp.pos(page),
                    api_cpu_s=round(apia[0]-apib[0],3) if apib else None,
                    api_rss_mib=round(apia[1],1) if apia else None, canvas=visual)


if __name__ == '__main__':
    base = os.environ['XLOP_BENCH_BASE_URL']
    with sync_playwright() as pw, pw.chromium.launch(executable_path=mp.EXEC,args=CHROMIUM) as browser:
        print(json.dumps([
            sample(browser,url,label,mobile,outside)
            for mobile in (True,False)
            for url,label,outside in ((base,'baseline',False),(mp.BASE,'candidate',False),(mp.BASE,'candidate',True))
        ],indent=2))
