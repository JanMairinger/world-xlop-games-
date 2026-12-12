"""Public Dream navigation on loopback; real browser, model HTTP is a fixture."""
import hashlib
import json
import math
import os
import unittest

from playwright.sync_api import expect, sync_playwright

from dream_mock_provider import BLUEPRINT
from retro_browser import CHROMIUM, RETRO, switch, walk
from test_dream_play import path, point
from test_game_mode import DENY_FULLSCREEN, click_mode, route, touches
from test_multiplayer import EXEC, OUT, expect_pos, join, pos, self_id
from test_open_world_3d import step


@unittest.skipUnless(os.environ.get("XLOP_E2E_DREAM")=="1","requires a fresh isolated Dream fixture")
class AdventureNavigation(unittest.TestCase):
    def test_mobile_landscape_last_witness_gate_and_return(self):
        from world.dream_land import compile_land
        OUT.mkdir(exist_ok=True,parents=True)
        with sync_playwright() as pw,pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
            context=browser.new_context(viewport={"width":844,"height":390},is_mobile=True,
                                        has_touch=True,device_scale_factor=1)
            page=context.new_page()
            page.add_init_script(DENY_FULLSCREEN)
            page.add_init_script("""(() => {
                const Native=window.WebSocket;
                window.WebSocket=class extends Native {constructor(...args) {
                    super(...args); if(new URL(this.url).pathname==='/ws') window.fixtureSocket=this;
                }};
            })()""")
            wires,received,sent=[],[],[]
            def watch(ws):
                wires.append(ws)
                ws.on("framereceived",lambda p:received.append(json.loads(p)))
                ws.on("framesent",lambda p:sent.append(json.loads(p)))
            page.on("websocket",watch)
            join(page,"Kartografka")
            actor=self_id(page)
            button=page.get_by_test_id
            journal=button("dream-dialog")
            guide=button("adventure-guidance")
            local_map=button("adventure-map-dialog")
            def interact(id):
                with wires[-1].expect_event("framereceived",
                        predicate=lambda p:json.loads(p)["type"]=="dream",timeout=10000) as incoming:
                    button(id).tap()
                return json.loads(incoming.value)
            def open_journal():
                button("mode-tools").tap()
                button("mode-dream").tap()
                expect(journal).to_be_visible()
            def select_map(id):
                button("mode-map").tap()
                expect(local_map).to_be_visible()
                button("adventure-map-target-"+id).tap()
                expect(local_map).to_be_hidden()
                expect(guide).to_have_attribute("data-target",id)
            def move_to(where,retro=True,closed=True):
                walk(page,path(land,pos(page),where,closed=closed),relative=retro)
            guided = {"2D": 0, "3D": 0}
            route_keys={0:("ArrowUp",0,-1),90:("ArrowRight",1,0),
                        -90:("ArrowLeft",-1,0),-180:("ArrowDown",0,1)}
            def gather(slot,retro=True):
                destination=point(sites[slot])
                # Keep the camera aligned north here. Where the guide has a known
                # path, use its displayed compass direction rather than the fixture.
                for _ in range(90):
                    x,y=pos(page)
                    kind=guide.get_attribute("data-route")
                    if kind=="near":
                        break
                    if kind=="known":
                        key,dx,dy=route_keys[int(guide.get_attribute("data-angle"))]
                        walk(page,[(key,x+dx,y+dy)],relative=retro)
                        guided["3D" if retro else "2D"]+=1
                    else:
                        # Supply one safe fixture waypoint where fog hides the route.
                        walk(page,path(land,(x,y),destination)[:1],relative=retro)
                else:
                    self.fail("navigation did not arrive at witness")
                expect(guide).to_have_attribute("data-route","near")
                if retro:
                    expect(button("adventure-witness-name")).to_contain_text(sites[slot]["actor"]["name"])
                button("mode-action").tap()
                expect(journal).to_be_visible()
                result=interact("dream-primary")
                button("dream-close").tap()
                return result

            walk(page,route(pos(page),(13,10)),relative=False)
            button("open-dream").tap()
            p=interact("dream-primary")
            expect_pos(page,*point(p["exit"]))
            self.assertTrue(p["inside"])
            start=point(p["exit"])
            scope=next(x for x in received if x["type"]=="welcome")["worldId"]
            seed_pin=os.environ.get("WORLD_GENESIS_SEED","fixture")
            engine_seed=hashlib.sha256(f"{scope}:{seed_pin}".encode()).hexdigest()
            seed=hashlib.sha256(f"Dream A1:{scope}:{engine_seed}".encode()).hexdigest()
            land=compile_land(BLUEPRINT,*point(p["area"]),seed)
            sites={s["id"]:s for s in p["sites"]}

            click_mode(page)
            button("mode-map").tap()
            expect(local_map).to_be_visible()
            expect(button("adventure-map-player")).to_be_visible()
            expect(button("adventure-map-target-finale")).to_have_count(0)
            expect(button("adventure-map-target-site:south")).to_contain_text("Nenalezeno")
            page.screenshot(path=OUT/"adventure-nav-mobile-map.png",animations="disabled")
            # Exercise the marker itself, not just the list.
            button("adventure-map-marker-site:south").tap()
            expect(local_map).to_be_hidden()
            expect(guide).to_have_attribute("data-target","site:south")
            self.assertAlmostEqual(float(guide.get_attribute("data-distance")),
                                   math.dist(start,point(sites["south"]))/4,delta=.0051)
            self.assertEqual(len(gather("south",retro=False)["clues"]),1)

            switch(page,hud=True)
            expect(guide).to_have_attribute("data-target","site:south")
            select_map("site:east")
            self.assertEqual(len(gather("east")["clues"]),2)
            open_journal()
            expect(button("dream-progress")).to_contain_text("2/3")
            expect(button("dream-sites")).to_contain_text("Dosud nenalezeno")
            expect(button("dream-nav-nearest")).to_contain_text(sites["west"]["actor"]["name"])
            page.screenshot(path=OUT/"adventure-nav-mobile-journal.png",animations="disabled")
            button("dream-nav-nearest").tap()
            expect(journal).to_be_hidden()
            expect(guide).to_have_attribute("data-target","site:west")
            old=guide.get_attribute("data-angle")
            count=len(sent)
            cdp=context.new_cdp_session(page)
            touches(cdp,"touchStart",(620,170))
            touches(cdp,"touchMove",(675,170))
            expect(guide).not_to_have_attribute("data-angle",old)
            touches(cdp,"touchCancel")
            self.assertEqual(len(sent),count)
            samples=page.evaluate("""() => new Promise(resolve => {
                const stamps=[]; const step=t=>{
                  stamps.push(t); if(stamps.length<41) requestAnimationFrame(step);
                  else resolve(stamps.slice(1).map((v,i)=>v-stamps[i]));
                }; requestAnimationFrame(step);
            })""")
            page.screenshot(path=OUT/"adventure-nav-mobile-hud.png",animations="disabled")

            # Swap once to 2D and back to 3D (reset yaw), keeping the target.
            button("retro-hud-toggle").tap()
            expect(button(RETRO)).to_have_count(0)
            expect(guide).to_have_attribute("data-target","site:west")
            switch(page,hud=True)
            # Same resume token and selected objective after a real WS reconnect.
            count=len(wires)
            page.evaluate("window.fixtureSocket.close(4000,'local fixture reconnect')")
            page.wait_for_function("() => window.fixtureSocket.readyState === WebSocket.OPEN")
            expect(button("connection")).to_have_attribute("data-state","online",timeout=15000)
            self.assertGreater(len(wires),count)
            self.assertEqual(self_id(page),actor)
            expect(guide).to_have_attribute("data-target","site:west")
            self.assertEqual(len(gather("west")["clues"]),3)

            select_map("gate")
            gx,gy=point(p["door"])
            move_to((gx,gy+1))
            self.assertFalse(step(page,wires[-1],actor,"ArrowUp",(gx,gy),may_block=True))
            button("mode-action").tap()
            expect(journal).to_be_visible()
            for id in BLUEPRINT["order"]:
                button("dream-symbol-"+id).tap()
            self.assertTrue(interact("dream-solve")["open"])
            button("dream-close").tap()
            select_map("finale")
            move_to(point(p["finale"]),closed=False)
            button("mode-action").tap()
            expect(journal).to_be_visible()
            self.assertTrue(interact("dream-primary")["done"])
            button("dream-nav-exit").tap()
            expect(guide).to_have_attribute("data-target","exit")
            move_to(start,closed=False)
            button("mode-action").tap()
            expect(journal).to_be_visible()
            self.assertFalse(interact("dream-return")["inside"])
            expect_pos(page,13,10)
            expect(guide).to_be_hidden()
            expect(button(RETRO)).to_be_visible()
            self.assertFalse(any("order" in f or "blueprint" in f for f in received if f["type"]=="dream"))
            self.assertTrue(all(guided.values()), guided)
            stats={"guided_steps":guided,"viewport":[844,390],"renderer":"Chromium SwiftShader",
                   "raf_p95_ms":round(sorted(samples)[int(.95*(len(samples)-1))],2),
                   "raf_scope":"40 idle intervals, guide visible; not device FPS",
                   "model":"mock","clues":3,"return_verified":True}
            (OUT/"adventure-nav-mobile-metrics.json").write_text(json.dumps(stats,indent=2)+"\n")
