"""Opt-in browser acceptance: isolated fixture only, no claim of model inference."""
from collections import deque
import hashlib
import json
import os
import shlex
import subprocess
import time
import unittest

from playwright.sync_api import expect, sync_playwright

from dream_mock_provider import BLUEPRINT
from explorer_acceptance import health
from retro_browser import CHROMIUM, RETRO, DENY_LOCK, switch, walk
from test_game_mode import DENY_FULLSCREEN, click_mode, route, touches
from test_multiplayer import BASE, EXEC, OUT, RESTART, expect_peer, expect_pos, pos, self_id
from test_open_world_3d import step
from test_profiles_ai import AccountClient


def point(row):
    return row["x"], row["y"]


def path(land, start, end, *, closed=True):
    """Plan fixture waypoints from compiled tiles, not teleport or bypass the game."""
    q = deque([(start, [])])
    seen = {start}
    while q:
        (x, y), steps = q.popleft()
        if (x, y) == end:
            return steps
        for key,dx,dy in (("ArrowUp",0,-1),("ArrowDown",0,1),("ArrowLeft",-1,0),("ArrowRight",1,0)):
            p = x+dx,y+dy
            if (p not in seen and land.inside(*p) and (not closed or p != land.door)
                    and land.tiles[p[1]-land.y][p[0]-land.x] in ".="):
                seen.add(p)
                q.append((p, [*steps, (key,*p)]))
    raise AssertionError((start,end,closed))


class Game:
    def __init__(self, browser, name, *, mobile=False, init_script=None):
        self.packets, self.sockets, self.outgoing = [], [], []
        self.account = AccountClient()
        _, profile = self.account.register(name)
        self.actor = profile["id"]
        self.context = browser.new_context(
            viewport={"width":844,"height":390} if mobile else {"width":1280,"height":850},
            is_mobile=mobile,has_touch=mobile,device_scale_factor=1)
        cookie,value = self.account.cookie_header().split("=",1)
        self.context.add_cookies([{"name":cookie,"value":value,"url":BASE}])
        self.page = self.context.new_page()
        self.page.add_init_script(DENY_LOCK)
        if mobile: self.page.add_init_script(DENY_FULLSCREEN)
        if init_script: self.page.add_init_script(init_script)
        self.page.add_init_script("""(() => {
            const metrics = window.dreamFixtureMetrics = {meshes:0,props:0,walls:0,draws:0,bytes:0};
            const read = () => {
                const canvas = document.querySelector('[data-testid=retro-canvas]');
                if (canvas?.dataset.retroTerrain !== 'mystic') return;
                for (const [k,v] of Object.entries({meshes:'retroMeshes',props:'retroDreamProps',
                  walls:'retroDreamWalls',draws:'retroDraws',bytes:'retroMeshBytes'}))
                    metrics[k] = Math.max(metrics[k], Number(canvas.dataset[v]) || 0);
            };
            new MutationObserver(read).observe(document, {subtree:true,attributes:true,
                attributeFilter:['data-retro-meshes','data-retro-terrain','data-retro-dream-props',
                  'data-retro-dream-walls','data-retro-draws','data-retro-mesh-bytes']});
        })()""")
        self.page.on("websocket", self.watch)
        self.page.goto(BASE,wait_until="domcontentloaded")
        self.page.get_by_test_id("open-profile").click()
        self.page.get_by_test_id("profile-enter").click()
        self.ready()

    def watch(self, ws):
        self.sockets.append(ws)
        ws.on("framereceived",lambda p:self.packets.append(json.loads(p)))
        ws.on("framesent",lambda p:self.outgoing.append(json.loads(p)))

    def ready(self):
        expect(self.page.get_by_test_id("connection")).to_have_attribute("data-state","online",timeout=20000)
        expect(self.page.get_by_test_id("open-dream")).to_be_visible(timeout=20000)
        assert self_id(self.page)==self.actor

    def button(self,name):
        return self.page.get_by_test_id(name)

    def packet(self):
        return next(p for p in reversed(self.packets) if p["type"]=="dream")

    def exchange(self, action):
        with self.sockets[-1].expect_event("framereceived",
             predicate=lambda p: json.loads(p)["type"]=="dream",timeout=10000) as response:
            action()
        packet = json.loads(response.value)
        assert "order" not in packet and "blueprint" not in packet
        return packet

    def dialog(self):
        self.button("open-dream").click()
        expect(self.button("dream-dialog")).to_be_visible()

    def close(self):
        self.button("dream-close").click()
        expect(self.button("dream-dialog")).to_be_hidden()

    def hint(self, command):
        self.button("chat-input").fill(command)
        with self.sockets[-1].expect_event("framereceived",
             predicate=lambda p: json.loads(p)["type"]=="dream_hint",timeout=10000) as msg:
            self.button("chat-send").click()
        reply = json.loads(msg.value)
        self.hint_source = reply.get("source")
        text = reply["text"]
        expect(self.button("chat-log").locator("[data-private=dream]").last).to_contain_text(text)
        return text

    def enter(self, *, retro=False):
        if retro:
            switch(self.page)
        walk(self.page,route(pos(self.page),(13,10)),relative=retro)
        self.dialog()
        packet = self.exchange(self.button("dream-primary").click)
        assert packet["inside"] and not packet["open"] and not packet["done"] and packet["clues"]==[]
        expect_pos(self.page,*point(packet["exit"]))
        self.page.wait_for_timeout(275)
        return packet

    def solve(self, order):
        for slot in order:
            self.button(f"dream-symbol-{slot}").click()
        return self.exchange(self.button("dream-solve").click)


@unittest.skipUnless(os.environ.get("XLOP_E2E_DREAM")=="1","requires a fresh, isolated opt-in Dream fixture")
class DreamEngineAcceptance(unittest.TestCase):
    def test_castle_silhouette_and_authoritative_uphill_walk_on_touch(self):
        OUT.mkdir(exist_ok=True,parents=True)
        with sync_playwright() as pw, pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
            a = Game(browser,"Hradní vyhlídka",mobile=True)
            pa = a.enter()
            self.assertEqual(pa["castle"],{"version":1,"style":"spire"})
            px,py = point(pa["exit"])
            click_mode(a.page)
            switch(a.page,hud=True)
            view = a.button(RETRO)
            expect(view).to_have_attribute("data-retro-castle-skyline","1")
            expect(view).to_have_attribute("data-retro-pending","0")
            expect(view).to_have_attribute("data-retro-royal-sky","1")
            self.assertLessEqual(int(view.get_attribute("data-retro-royal-lod-bytes")), 64*1024)
            floor = float(view.get_attribute("data-retro-floor"))
            self.assertEqual(view.evaluate("c => [c.width,c.height]"),[640,296])
            heights = [r["region"]["heights"] for r in a.packets if r["type"]=="region" and "heights" in r["region"]]
            self.assertTrue(heights and all(len(h)==8 and all(len(row)==8 for row in h) for h in heights))
            a.page.screenshot(path=OUT/"castle-mobile-approach.png",animations="disabled")
            cdp = a.context.new_cdp_session(a.page)
            stick = a.button("mode-joystick").bounding_box()
            sx,sy = round(stick["x"]+stick["width"]/2),round(stick["y"]+stick["height"]/2)
            touches(cdp,"touchStart",(sx,sy))
            touches(cdp,"touchMove",(sx,sy-29))
            a.page.wait_for_function(
                "(y) => Number(document.querySelector('#game-canvas').dataset.y) <= y",arg=py-2)
            touches(cdp,"touchCancel")
            a.page.wait_for_function(
                "v => Number(document.querySelector('.retro-canvas').dataset.retroFloor) > v",arg=floor)
            self.assertEqual(pos(a.page)[0],px)
            # Right-thumb look must not issue another player action.
            count=len(a.outgoing)
            touches(cdp,"touchStart",(640,159))
            touches(cdp,"touchMove",(645,134))
            expect(view).not_to_have_attribute("data-retro-pitch","0")
            touches(cdp,"touchCancel")
            self.assertEqual(len(a.outgoing),count)
            self.assertLessEqual(int(view.get_attribute("data-retro-meshes")),32)
            expect(view).to_be_visible()
            # Follow the full scenic lane's real signed cardinal steps in the
            # same 3D mobile session. The witness lane and old path stay legal.
            tile=pos(a.page)
            ox,oy=point(pa["area"])
            stubs=((31,54),(26,54),(26,51),(23,51),(23,47),
                   (26,47),(26,42),(31,42),(31,39))
            scenic=[]
            for lx,lz in stubs:
                x,y=ox+lx,oy+lz
                while tile != (x,y):
                    u,v=tile
                    if u!=x:
                        k,d=("ArrowRight",1) if u<x else ("ArrowLeft",-1)
                        tile=u+d,v
                    else:
                        k,d=("ArrowDown",1) if v<y else ("ArrowUp",-1)
                        tile=u,v+d
                    scenic.append((k,*tile))
            a.page.locator("#game-canvas").focus()
            a.page.keyboard.press("Home")
            a.page.wait_for_timeout(265)
            for key,x,y in scenic:
                try:
                    self.assertTrue(step(a.page,a.sockets[-1],a.actor,key,(x,y),retry=True))
                except Exception:
                    print("Royal scenic route:", {"position":pos(a.page),"target":[x,y],"key":key,
                          "outgoing":a.outgoing[-3:],"pending":view.get_attribute("data-retro-pending")},flush=True)
                    raise
            self.assertGreater(float(view.get_attribute("data-retro-floor")),floor+1.6)
            a.page.keyboard.press("PageUp")
            a.page.keyboard.press("PageUp")
            a.page.screenshot(path=OUT/"royal-mobile-scenic-gate.png",animations="disabled")

    def test_authored_fixture_to_3d_completion_private_progress_and_restart(self):
        from world.dream_land import compile_land

        self.assertTrue(RESTART,"set XLOP_E2E_RESTART for durable restart verification")
        OUT.mkdir(exist_ok=True,parents=True)
        started = time.monotonic()
        with sync_playwright() as pw, pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
            a = Game(browser,"Snílek Luna")
            b = Game(browser,"Snílek Slunce")
            welcome = next(p for p in a.packets if p["type"]=="welcome")
            self.assertEqual(a.packet()["title"], BLUEPRINT["title"])
            # This seed is pinned by the isolated fixture, not sent as player input.
            world = welcome["worldId"]
            seed_pin = os.environ.get("WORLD_GENESIS_SEED","fixture")
            engine_seed = hashlib.sha256(f"{world}:{seed_pin}".encode()).hexdigest()
            seed = hashlib.sha256(f"Dream A1:{world}:{engine_seed}".encode()).hexdigest()

            print("Dream fixture: boot profiles and published Dream",flush=True)
            pa = a.enter(retro=True)
            view = a.button(RETRO)
            expect(view).to_have_attribute("data-retro-terrain",BLUEPRINT["biome"])
            expect(view).to_have_attribute("data-retro-pending","0")
            expect(view).to_have_attribute("data-retro-castle-skyline","1")
            approach_floor = float(view.get_attribute("data-retro-floor"))
            a.page.screenshot(path=OUT/"castle-desktop-approach.png",animations="disabled")
            pb = b.enter()
            self.assertEqual(pa["area"],pb["area"])
            expect_peer(a.page,b.actor,point(pb["exit"]))
            expect_peer(b.page,a.actor,point(pa["exit"]))
            land = compile_land(BLUEPRINT,*point(pa["area"]),seed)
            self.assertEqual(land.point(land.finale),point(pa["finale"]))

            print("Dream fixture: both arrived, multiplayer visible",flush=True)
            hint = a.hint("/napoveda dal")
            self.assertIn("Háj bez odrazu",hint)
            expect(b.button("chat-log").locator("[data-private=dream]")).to_have_count(0)
            actor_order = ["south","east","west"]
            lookup = {s["id"]:s for s in pa["sites"]}
            for i,slot in enumerate(actor_order,start=1):
                walk(a.page,path(land,pos(a.page),point(lookup[slot])))
                a.dialog()
                got = a.exchange(a.button("dream-primary").click)
                self.assertEqual(len(got["clues"]),i)
                self.assertIn(slot,[clue["id"] for clue in got["clues"]])
                a.close()
            self.assertEqual(b.packet()["clues"],[])
            pa = a.packet()
            print("Dream fixture: all clues gathered",flush=True)
            gx,gy = point(pa["door"])
            outside = gx,gy+1
            walk(a.page,path(land,pos(a.page),outside))
            self.assertFalse(step(a.page,a.sockets[-1],a.actor,"ArrowUp",(gx,gy),may_block=True))
            self.assertGreater(float(view.get_attribute("data-retro-floor")),approach_floor+2)
            a.page.keyboard.press("PageUp")
            a.page.keyboard.press("PageUp")
            a.page.screenshot(path=OUT/"castle-desktop-gate.png",animations="disabled")
            a.page.keyboard.press("Home")
            a.dialog()
            bad = a.solve(["east","west","south"])
            self.assertFalse(bad["open"])
            expect(a.button("dream-message")).to_contain_text("neotevřelo")
            a.page.screenshot(path=OUT/"dream50-mock-puzzle.png",animations="disabled")
            a.close()
            gentle = a.hint("/napoveda")
            self.assertNotIn("→",gentle)
            if os.environ.get("XLOP_E2E_DREAM_MOCK_HTTP")=="1":
                self.assertEqual(a.hint_source,"gemma")  # This is the mocked selector, not inference.
            solution = a.hint("/napoveda reseni")
            tokens = solution.split(": ",1)[1].rstrip(".").split(" → ")
            runes = {r["rune"]:r["id"] for r in pa["clues"]}
            self.assertEqual(set(tokens),set(runes))
            different = b.hint("/napoveda dal")
            self.assertNotEqual(solution,different)
            self.assertEqual(b.hint_source,"fallback")
            self.assertNotIn("→",different)
            self.assertFalse(any(p["type"]=="chat" and p.get("text") in (solution,hint) for p in b.packets))
            print("Dream fixture: wrong gate and private solution verified",flush=True)
            a.dialog()
            good = a.solve([runes[r] for r in tokens])
            self.assertTrue(good["open"])
            a.close()
            walk(a.page,path(land,pos(a.page),(gx,gy-5),closed=False))
            a.page.keyboard.press("PageUp")
            a.page.keyboard.press("PageUp")
            a.page.screenshot(path=OUT/"castle-desktop-courtyard.png",animations="disabled")
            a.page.keyboard.press("Home")
            walk(a.page,path(land,pos(a.page),point(good["finale"]),closed=False))
            expect(view).to_be_visible()
            a.page.screenshot(path=OUT/"castle-desktop-keep.png",animations="disabled")
            a.dialog()
            with b.sockets[-1].expect_event("framereceived",timeout=10000,
                 predicate=lambda payload: (p:=json.loads(payload))["type"]=="dream" and p["resolved"]):
                ending = a.exchange(a.button("dream-primary").click)
            self.assertTrue(ending["done"] and ending["resolved"])
            self.assertEqual(ending["message"],BLUEPRINT["ending"])
            a.close()
            self.assertFalse(b.packet()["open"])
            self.assertFalse(b.packet()["done"])
            self.assertTrue(b.packet()["resolved"])
            self.assertEqual(b.packet()["clues"],[])
            last = pos(a.page)
            renderer = a.page.evaluate("window.dreamFixtureMetrics")
            self.assertGreater(renderer["props"],0)
            self.assertGreater(renderer["walls"],0)
            self.assertLessEqual(renderer["meshes"],32)

            print("Dream fixture: story resolved for first profile only",flush=True)
            # The shared memorial does not consume any other player's route.
            b.page.bring_to_front()
            for i,slot in enumerate(actor_order,start=1):
                walk(b.page,path(land,pos(b.page),point(lookup[slot])),relative=False)
                b.dialog()
                got = b.exchange(b.button("dream-primary").click)
                self.assertEqual(len(got["clues"]),i)
                b.close()
            walk(b.page,path(land,pos(b.page),outside),relative=False)
            self.assertFalse(step(b.page,b.sockets[-1],b.actor,"ArrowUp",(gx,gy),may_block=True))
            b.dialog()
            self.assertTrue(b.solve([runes[r] for r in tokens])["open"])
            b.close()
            walk(b.page,path(land,pos(b.page),point(good["finale"]),closed=False),relative=False)
            b.dialog()
            second = b.exchange(b.button("dream-primary").click)
            self.assertTrue(second["open"] and second["done"] and second["resolved"])
            print("Dream fixture: second profile solved separately in 2D",flush=True)

            # Close clients first; reuse registered browser cookies and connect again after real API restart.
            a.page.close()
            b.context.close()
            subprocess.run(shlex.split(RESTART),check=True,timeout=90)
            health()
            a.page = a.context.new_page()
            a.page.on("websocket",a.watch)
            a.page.goto(BASE,wait_until="domcontentloaded")
            if a.page.get_by_test_id("open-profile").is_visible() and not a.page.get_by_test_id("open-dream").is_visible():
                if a.page.get_by_test_id("connection").get_attribute("data-state")=="offline":
                    a.button("open-profile").click()
                    a.button("profile-enter").click()
            a.ready()
            expect_pos(a.page,*last)
            self.assertTrue(a.packet()["done"] and a.packet()["open"] and a.packet()["resolved"])
            self.assertEqual(len(a.packet()["clues"]),3)
            print("Dream fixture: API restarted, progress and position retained",flush=True)
            switch(a.page)
            walk(a.page,path(land,pos(a.page),point(a.packet()["exit"]),closed=False))
            a.dialog()
            back = a.exchange(a.button("dream-return").click)
            self.assertFalse(back["inside"])
            expect_pos(a.page,13,10)
            expect(a.button(RETRO)).to_have_attribute("data-retro-terrain","legacy")
            self.assertEqual(self_id(a.page),a.actor)
            evidence = json.dumps({"test":"mock Dream A1","author":"synthetic fixture, not inference",
                              "browser":"Chromium SwiftShader","seconds":round(time.monotonic()-started,2),
                              "terrain":"64x64","profile_id_preserved":True,
                              "actions":sum(p.get("type","").startswith("dream_") for p in a.outgoing),
                              "move_frames":sum(p.get("type")=="move" for p in a.outgoing),
                              "second_move_frames":sum(p.get("type")=="move" for p in b.outgoing),
                              "second_profile_completed":True,
                              "renderer_peaks":renderer},ensure_ascii=False)
            (OUT/"dream50-mock-metrics.ndjson").write_text(evidence+"\n",encoding="utf-8")
            print(evidence,flush=True)
