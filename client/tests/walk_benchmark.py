"""Loopback A/B walk cadence and render-motion coverage, through a real browser."""
from pathlib import Path
import json
import statistics
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'e2e'))
from test_game_mode import DENY_FULLSCREEN, click_mode, touches
from test_multiplayer import EXEC, join, pos
from test_retro_adventure import CHROMIUM, switch
from test_walk_confirmed import PROBE
from retro_benchmark import proc
from playwright.sync_api import sync_playwright

FRAME = """(() => {
    window.walkFrames = []; window.walkEye = null;
    const proto = WebGLRenderingContext.prototype, loc = proto.getUniformLocation, write = proto.uniform3f;
    const eyes = new WeakSet();
    proto.getUniformLocation = function(p, k) {
        const u = loc.call(this,p,k);
        if (k === 'u_eye' && u) eyes.add(u);
        return u;
    };
    proto.uniform3f = function(u, a,b,c) {
        if (eyes.has(u)) window.walkEye = c;
        return write.call(this,u,a,b,c);
    };
    function frame(ms) {
        const node = document.querySelector('#game-canvas');
        const y = document.documentElement.dataset.retroView ? window.walkEye : Number(node?.dataset.cameraY) / 24;
        if (window.walkSampling && Number.isFinite(y)) window.walkFrames.push([ms,y]);
        requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
})()"""


def q(values, p=.5):
    return round(sorted(values)[int((len(values)-1)*p)],2)


def sample(browser, mobile):
    with browser.new_context(viewport={'width':844,'height':390} if mobile else {'width':1280,'height':720},
                             is_mobile=mobile,has_touch=mobile,device_scale_factor=1) as ctx:
        page=ctx.new_page()
        for code in (DENY_FULLSCREEN,PROBE,FRAME):
            page.add_init_script(code)
        join(page,'Tempo chůze')
        click_mode(page)
        if mobile:
            switch(page,hud=True)
        session=ctx.new_cdp_session(page)
        session.send('Performance.enable')
        session.send('HeapProfiler.collectGarbage')
        if mobile:
            stick=page.get_by_test_id('mode-joystick').bounding_box()
            x,y=stick['x']+stick['width']/2,stick['y']+stick['height']/2
        metrics=lambda: {p['name']:p['value'] for p in session.send('Performance.getMetrics')['metrics']}
        since=time.monotonic()
        m0,mapi=metrics(),proc()
        active=0
        all_frames=[]; all_steps=[]; sends=acks=0
        for to,delta in ((8,-1),(14,1))*3:
            page.evaluate("() => {window.walkSampling=true; window.walkFrames=[]; window.walkFlow=[]}")
            if mobile:
                touches(session,'touchStart',(x,y))
                touches(session,'touchMove',(x,y+28*delta))
            else:
                page.keyboard.down('KeyW' if delta<0 else 'KeyS')
            page.wait_for_function("(y) => +document.querySelector('#game-canvas').dataset.y === y",arg=to)
            if mobile:
                touches(session,'touchEnd')
            else:
                page.keyboard.up('KeyW' if delta<0 else 'KeyS')
            data,trace=page.evaluate("() => [window.walkFrames,window.walkFlow]")
            page.evaluate("window.walkSampling=false")
            assert pos(page)==(14,to) and len(trace)>=12,(to,trace)
            stamps=[a[1] for a in trace if a[0]=='ack']
            sent=[a[1] for a in trace if a[0]=='send']
            assert len(stamps)==6 and len(sent)==6,(stamps,sent)
            sends+=len(sent);acks+=len(stamps)
            all_steps += [b-a for a,b in zip(stamps,stamps[1:])]
            for (a,y1),(b,y2) in zip(data,data[1:]):
                if stamps[0]<=a<b<=stamps[-1]:
                    all_frames.append(b-a)
                    if abs(y2-y1)>.0005:
                        active+=1
            page.wait_for_timeout(330)
        elapsed=time.monotonic()-since
        m1,mend=metrics(),proc()
        return dict(view='3D touch Low' if mobile else '2D keyboard',
                    elapsed_s=round(elapsed,2), confirmed_steps=acks, sent_moves=sends,
                    step_ms_p50=q(all_steps),step_ms_p95=q(all_steps,.95),
                    observed_frame_ms_p50=q(all_frames),observed_frame_ms_p95=q(all_frames,.95),
                    seconds_of_step_motion_window=round(sum(all_frames)/1000,3),
                    frames_with_motion_percent=round(active/len(all_frames)*100,1),
                    browser_task_percent=round(100*(m1['TaskDuration']-m0['TaskDuration'])/elapsed,2),
                    js_heap_MiB=round(m1['JSHeapUsedSize']/2**20,2),
                    api_cpu_s=round(mend[0]-mapi[0],3) if mapi else None,
                    api_rss_MiB=round(mend[1],1) if mend else None)


if __name__=='__main__':
    with sync_playwright() as pw, pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
        print(json.dumps([sample(browser,False),sample(browser,True)],indent=2))
