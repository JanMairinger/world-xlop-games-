"""Opt-in castle combat over real WebSockets, mobile controls and PostgreSQL."""
import hashlib
import json
import os
import shlex
import subprocess
import unittest

from playwright.sync_api import expect, sync_playwright
from retro_browser import CHROMIUM, DENY_LOCK, RETRO, switch, walk
from test_dream_play import BASE, BLUEPRINT, DENY_FULLSCREEN, EXEC, OUT, RESTART, Game, health, path, point
from test_game_mode import click_mode
from test_multiplayer import expect_pos, pos, self_id


# Emulate the pre-combat client by suppressing only feature negotiation on
# this one page. Everything else uses the real browser, account and sockets.
LEGACY_COMBAT_CLIENT = """(() => {
    const send = WebSocket.prototype.send;
    WebSocket.prototype.send = function (data) {
        if (typeof data === 'string') {
            try { if (JSON.parse(data)?.type === 'dream_combat_enable') return; }
            catch {}
        }
        return send.call(this, data);
    };
})();"""


def reconnect(game):
    game.page = game.context.new_page()
    game.page.add_init_script(DENY_LOCK)
    game.page.add_init_script(DENY_FULLSCREEN)
    game.page.on("websocket",game.watch)
    count = len(game.packets)
    game.page.goto(BASE,wait_until="domcontentloaded")
    if game.button("connection").get_attribute("data-state") == "offline":
        game.button("open-profile").click()
        game.button("profile-enter").click()
    game.ready()
    return count


@unittest.skipUnless(os.environ.get("XLOP_E2E_COMBAT")=="1","requires opt-in combat in a disposable Dream world")
class CastleCombatAcceptance(unittest.TestCase):
    def test_completed_profile_mobile_combat_and_private_treasure_survive_restart(self):
        from world.dream_land import compile_land
        OUT.mkdir(exist_ok=True,parents=True)
        self.assertTrue(RESTART,"set XLOP_E2E_RESTART for durable restart verification")
        with sync_playwright() as pw,pw.chromium.launch(executable_path=EXEC,args=CHROMIUM) as browser:
            a=Game(browser,"Strážce pokladu",mobile=True,init_script=LEGACY_COMBAT_CLIENT)
            b=Game(browser,"Poutník vně boje")
            a.page.bring_to_front()
            p=a.enter()
            world=next(q["worldId"] for q in a.packets if q["type"]=="welcome")
            engine=hashlib.sha256(f"{world}:{os.environ.get('WORLD_GENESIS_SEED','fixture')}".encode()).hexdigest()
            seed=hashlib.sha256(f"Dream A1:{world}:{engine}".encode()).hexdigest()
            land=compile_land(BLUEPRINT,*point(p["area"]),seed)
            for site in p["sites"]:
                walk(a.page,path(land,pos(a.page),point(site)),relative=False)
                a.dialog()
                a.exchange(a.button("dream-primary").click)
                a.close()
            gx,gy=point(p["door"])
            walk(a.page,path(land,pos(a.page),(gx,gy+1)),relative=False)
            a.dialog()
            self.assertTrue(a.solve(BLUEPRINT["order"])["open"])
            a.close()
            # Produce a genuine already-completed save on the old client.
            # Do not backfill progress via test SQL or repeat it after rejoin.
            finale=point(a.packet()["finale"])
            walk(a.page,path(land,pos(a.page),finale,closed=False),relative=False)
            a.dialog()
            completed=a.exchange(a.button("dream-primary").click)
            self.assertTrue(completed["open"] and completed["done"] and completed["resolved"])
            self.assertEqual(completed["message"],BLUEPRINT["ending"])
            clues=completed["clues"]
            self.assertEqual({q["id"] for q in clues},set(BLUEPRINT["order"]))
            a.close()
            walk(a.page,path(land,pos(a.page),(gx,gy+1),closed=False),relative=False)
            self.assertIn("dream_finish",{q["type"] for q in a.outgoing})
            self.assertFalse(any(q["type"]=="dream_combat_enable" for q in a.outgoing))
            self.assertFalse(any(q["type"]=="dream_combat" for q in a.packets))
            a.page.close()
            original_actions=len(a.outgoing)
            count=reconnect(a)
            expect_pos(a.page,gx,gy+1)
            restored=next(q for q in reversed(a.packets[count:]) if q["type"]=="dream")
            self.assertTrue(restored["open"] and restored["done"] and restored["resolved"])
            self.assertEqual(restored["clues"],clues)
            self.assertFalse(any(q["type"]=="dream_combat" for q in a.packets[count:]))
            click_mode(a.page)
            switch(a.page,hud=True)
            walk(a.page,path(land,pos(a.page),(gx,gy-1),closed=False))
            swing=a.button("mode-action")
            canvas=a.button(RETRO)
            expect(a.button("retro-combat-sword")).to_be_visible(timeout=12000)
            expect(canvas).to_have_attribute("data-retro-combat-phase","fight")
            expect(a.button("combat-kills")).to_have_text("0/10")
            expect(a.button("combat-hp")).to_have_text("6/6")
            a.page.screenshot(path=OUT/"combat-mobile-courtyard.png",animations="disabled")

            def latest():
                return next(q for q in reversed(a.packets) if q["type"]=="dream_combat")

            def exchange(button, events):
                initial=latest().get("seq",-1)
                # Listen before input; a patrol frame can carry the last event,
                # which must not be mistaken for this action.
                def updated(raw):
                    q=json.loads(raw)
                    return (q["type"]=="dream_combat" and q["seq"]>initial
                            and q["event"] in events)
                with a.sockets[-1].expect_event("framereceived",predicate=updated,timeout=7000) as response:
                    button.tap()
                return json.loads(response.value)

            def shot_possible(start,target):
                x,y=start
                dx,dy=target[0]-x,target[1]-y
                if dx and dy or abs(dx)+abs(dy)>2:
                    return False
                return abs(dx)+abs(dy)<2 or land.tiles[y+(dy//2)-land.y][x+(dx//2)-land.x] in ".="

            strikes,move_frames=0,0
            for _ in range(250):
                active=latest()
                if active["phase"]!="fight":
                    break
                here=pos(a.page)
                if any(shot_possible(here,point(e)) for e in active["enemies"]):
                    exchange(swing,{"hit","kill","miss"})
                    strikes+=1
                    a.page.wait_for_timeout(355)
                    continue
                routes=[path(land,here,point(e),closed=False) for e in active["enemies"]]
                best=min(routes,key=len)
                if not best:
                    continue
                # One input and a new snapshot at each step; targets really
                # move, so a stale full route would be a different test.
                if (best[0][1],best[0][2])==point(active["chest"]):
                    alternative=[route for route in routes if route and tuple(route[0][1:])!=point(active["chest"])]
                    self.assertTrue(alternative,"no route around the locked chest")
                    best=min(alternative,key=len)
                walk(a.page,best[:1])
                move_frames+=1
            unlocked=latest()
            self.assertEqual((unlocked["phase"],unlocked["kills"],unlocked["enemies"]),("treasure",10,[]))
            self.assertGreaterEqual(strikes,20)
            self.assertFalse(any(q["type"]=="dream_combat" for q in b.packets))
            expect(canvas).to_have_attribute("data-retro-combat-phase","treasure")
            expect(a.button("combat-kills")).to_have_text("10/10")
            a.button("mode-map").tap()
            expect(a.button("adventure-map-target-treasure")).to_be_visible()
            a.button("adventure-map-target-treasure").tap()
            tx,ty=point(unlocked["chest"])
            walk(a.page,path(land,pos(a.page),(tx,ty+1),closed=False))
            expect(swing).to_be_enabled()
            a.page.screenshot(path=OUT/"combat-mobile-treasure.png",animations="disabled")
            claimed=exchange(swing,{"claim"})
            self.assertEqual((claimed["phase"],claimed["kills"]),("claimed",10))
            a.page.screenshot(path=OUT/"combat-mobile-reward.png",animations="disabled")
            self.assertTrue(a.packet()["open"] and a.packet()["done"] and a.packet()["resolved"])
            self.assertEqual(a.packet()["clues"],clues)
            after_rejoin={q["type"] for q in a.outgoing[original_actions:]}
            self.assertIn("dream_combat_enable",after_rejoin)
            self.assertFalse(after_rejoin & {"dream_inspect","dream_solve","dream_finish"})

            last=pos(a.page)
            a.page.close()
            b.context.close()
            subprocess.run(shlex.split(RESTART),check=True,timeout=90)
            health()
            count=reconnect(a)
            expect_pos(a.page,*last)
            expect(a.button("combat-hud")).to_have_attribute("data-phase","claimed")
            after=next(q for q in a.packets[count:] if q["type"]=="dream_combat")
            self.assertEqual((after["phase"],after["kills"],after["enemies"]),("claimed",10,[]))
            restored=next(q for q in reversed(a.packets[count:]) if q["type"]=="dream")
            self.assertTrue(restored["open"] and restored["done"] and restored["resolved"])
            self.assertEqual(restored["clues"],clues)
            self.assertEqual(self_id(a.page),a.actor)
            print(json.dumps({"strikes":strikes,"fight_steps":move_frames,
                              "kills":10,"private":True,"legacy_story_after_restart":True,
                              "legacy_clues_after_restart":3,"reward_after_restart":True}),flush=True)
