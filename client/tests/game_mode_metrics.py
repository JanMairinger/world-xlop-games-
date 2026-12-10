"""Non-gating idle rendering comparison, using the same real local world on both layouts."""
import json
import statistics
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "e2e"))
from test_multiplayer import EXEC, game, join


def sample(browser, width, height, mobile, mode):
    with browser.new_context(viewport={"width": width, "height": height}, has_touch=mobile,
                             is_mobile=mobile, device_scale_factor=1) as context:
        page = context.new_page()
        # Hold viewport dimensions fixed for comparable normal/fullscreen samples.
        page.add_init_script("Element.prototype.requestFullscreen = undefined;")
        join(page, "Měření")
        if mode:
            button = page.get_by_test_id("mode-enter")
            button.tap() if mobile else button.click()
            page.wait_for_function("""() => {
                const c = document.querySelector('#game-canvas canvas');
                return document.documentElement.dataset.gameMode === 'true'
                    && c.width === innerWidth && c.height === innerHeight;
            }""")
        page.wait_for_timeout(500)
        cdp = context.new_cdp_session(page)
        cdp.send("Performance.enable")
        cdp.send("HeapProfiler.collectGarbage")
        read = lambda: {item["name"]: item["value"] for item in cdp.send("Performance.getMetrics")["metrics"]}
        a = read()
        frame = page.evaluate("""() => new Promise(resolve => {
            const deltas = [];
            let start, previous;
            const sample = t => {
                if (start === undefined) start = t;
                if (previous !== undefined) deltas.push(t - previous);
                previous = t;
                if (t - start < 4000) requestAnimationFrame(sample);
                else resolve({elapsed: (t - start) / 1000, deltas});
            };
            requestAnimationFrame(sample);
        })""")
        b = read()
        deltas = sorted(frame["deltas"])
        assert page.evaluate("document.documentElement.dataset.gameMode === 'true'") == mode
        canvas = game(page).locator("canvas").evaluate("c => [c.width, c.height]")
        return {
            "viewport": [width, height], "layout": "game mode" if mode else "normal",
            "raf_per_s": round(len(deltas) / frame["elapsed"], 1),
            "frame_p95_ms": round(deltas[int(.95 * (len(deltas) - 1))], 1),
            "frame_median_ms": round(statistics.median(deltas), 1),
            "renderer_main_thread_task_pct": round(100 * (b["TaskDuration"] - a["TaskDuration"]) / frame["elapsed"], 1),
            "js_heap_mib": round(b["JSHeapUsedSize"] / (1024 ** 2), 1),
            "canvas": canvas, "single_rgba_buffer_mib": round(canvas[0] * canvas[1] * 4 / (1024 ** 2), 2),
        }


if __name__ == "__main__":
    with sync_playwright() as pw, pw.chromium.launch(executable_path=EXEC) as browser:
        print(json.dumps([sample(browser, w, h, mobile, mode)
                          for w, h, mobile in ((844, 390, True), (1280, 720, False))
                          for mode in (False, True)], indent=2))
