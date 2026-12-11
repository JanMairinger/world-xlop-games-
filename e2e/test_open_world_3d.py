"""Echo's shared region stream and real WebGL, guarded to the loopback stack."""
from collections import deque
import json
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from test_game_mode import DENY_FULLSCREEN, click_mode, route, touches
from test_multiplayer import EXEC, OUT, WORLD, expect_peer, expect_pos, game, join, pos, self_id
from test_profiles_ai import AccountClient
from retro_browser import CHROMIUM, RETRO, WALK, switch, walk

STEPS = tuple(zip(('ArrowUp','ArrowDown','ArrowLeft','ArrowRight'), ((0,-1),(0,1),(-1,0),(1,0))))
READY = re.compile(r'^(forest|meadow|mountain|wetland|desert|snow|mystic)$')


def step(page, socket, sid, key, expected, *, retry=False, may_block=False):
    before = pos(page)
    def answer(payload):
        packet = json.loads(payload)
        return packet['type'] == 'error' or (packet['type'] == 'players' and any(
            row['id'] == sid and (row['x'], row['y']) != before for row in packet['players']))
    for _ in range(12 if retry else 1):
        with socket.expect_event('framereceived', predicate=answer, timeout=6000) as response:
            page.keyboard.press(WALK[key])
        reply = json.loads(response.value)
        if reply['type'] == 'players':
            expect_pos(page,*expected)
            page.wait_for_timeout(265)
            return True
        if may_block and reply['code'] == 'blocked':
            expect_pos(page,*before)
            page.wait_for_timeout(265)
            return False
        assert retry and reply['code'] in ('region_preparing','move_rate'), reply
        expect_pos(page,*before)
        page.wait_for_timeout(265)
    raise AssertionError(f'No admission from {before} to {expected}')


def goto(page, ws, sid, terrain, target, region=None):
    """Walk known server-provided tiles, advancing only at an observed frontier."""
    seen_frontiers = set()
    for _ in range(40):
        at = pos(page)
        if at == target:
            return
        q, seen, options = deque([(at,())]), {at}, []
        best = None
        while q:
            p, path = q.popleft()
            if p == target:
                best = path
                break
            for key, (dx,dy) in STEPS:
                end = (p[0]+dx,p[1]+dy)
                if end in seen:
                    continue
                seen.add(end)
                if terrain.get(end) in ('.','='):
                    q.append((end,(*path,(key,end))))
                elif path and end not in terrain and p not in seen_frontiers and (
                        region is None or region[0] <= end[0] < region[2] and region[1] <= end[1] < region[3]):
                    options.append((abs(p[0]-target[0])+abs(p[1]-target[1]), len(path), p, path))
        if best is None:
            assert options, (at,target)
            _,_,p,best = min(options)
            seen_frontiers.add(p)
        for key,dest in best:
            step(page,ws,sid,key,dest)
    raise AssertionError(f'No route from {pos(page)} to {target}')


def seam(page, socket, sid, terrain, target_axis, delta, region):
    """Probe only cardinal moves along received walkable edge tiles."""
    old = pos(page)
    axis = 0 if delta[0] else 1
    other = 1-axis
    key = next(k for k,d in STEPS if d == delta)
    candidates = sorted((p for p,t in terrain.items() if p[axis]==target_axis and
                         p[other]//32==old[other]//32 and t in ('.','=') and 2 <= p[other]%8 <= 5),
                        key=lambda p: (abs(p[other]-old[other]),terrain[p]!='='))
    for gate in candidates:
        candidate = gate[0]+delta[0],gate[1]+delta[1]
        goto(page,socket,sid,terrain,gate,region)
        if step(page,socket,sid,key,candidate,retry=True,may_block=True):
            return gate,candidate
    raise AssertionError(f'No traversable seam from {old}: {candidates}')


class OpenWorld3DAcceptance(unittest.TestCase):
    def setUp(self):
        OUT.mkdir(exist_ok=True, parents=True)
        pw = self.enterContext(sync_playwright())
        self.browser = pw.chromium.launch(executable_path=EXEC,args=CHROMIUM)
        self.addCleanup(self.browser.close)

    def test_mobile_legacy_and_west_return_with_signed_terrain_and_two_fingers(self):
        phone = self.browser.new_context(viewport={'width':844,'height':390},is_mobile=True,
                                         has_touch=True,device_scale_factor=1)
        self.addCleanup(phone.close)
        page = phone.new_page()
        page.add_init_script(DENY_FULLSCREEN)
        sockets, outbound, packets = [], [], []
        def watch(ws):
            sockets.append(ws)
            ws.on('framesent',lambda s: outbound.append(json.loads(s)))
            ws.on('framereceived',lambda s: packets.append(json.loads(s)))
        page.on('websocket',watch)
        join(page,'Západ 3D')
        sid = self_id(page)
        click_mode(page)
        switch(page,hud=True)
        view = page.get_by_test_id(RETRO)
        walk(page,route(pos(page),(6,11)))
        step(page,sockets[0],sid,'ArrowLeft',(-1,11),retry=True)
        expect(view).to_have_attribute('data-retro-terrain', READY)
        expect(view).to_have_attribute('data-retro-pending','0')
        expect(view).to_have_attribute('data-retro-gates', re.compile(r'^[1-9]'))
        signed = next(p['region'] for p in packets if p['type']=='region' and
                      p['region']['x'] == -8 and p['region']['y'] == 8)
        self.assertEqual(view.get_attribute('data-retro-terrain'),signed['biome'])

        cdp = phone.new_cdp_session(page)
        stick = page.get_by_test_id('mode-joystick').bounding_box()
        x,y = round(stick['x']+stick['width']/2), round(stick['y']+stick['height']/2)
        touches(cdp,'touchStart',(x,y))
        # West stays inside the same signed region, independent of right-thumb pitch.
        touches(cdp,'touchMove',(x-29,y))
        touches(cdp,'touchStart',(x-29,y),(540,220))
        touches(cdp,'touchMove',(x-29,y),(540,250))
        expect(view).not_to_have_attribute('data-retro-pitch','0')
        touches(cdp,'touchCancel')
        captured = len(outbound)
        page.wait_for_timeout(430)
        self.assertEqual(len(outbound),captured)
        self.assertTrue(all(f['type']=='move' for f in outbound[1:]))
        self.assertTrue(pos(page)[0] < 0)
        page.keyboard.press('Home')
        for _ in range(6):
            page.keyboard.press('ArrowLeft')
        expect(page.locator('#retro-compass')).to_have_text('Z')
        page.wait_for_timeout(180)
        page.screenshot(path=OUT/'open-world-3d-west-mobile.png',animations='disabled')
        for _ in range(6):
            page.keyboard.press('ArrowRight')
        terrain = {(r['x']+x,r['y']+y):t for p in packets if p['type']=='region'
                   for r in [p['region']] for y,row in enumerate(r['tiles']) for x,t in enumerate(row)}
        goto(page,sockets[0],sid,terrain,(-1,11),(-32,0,0,32))
        step(page,sockets[0],sid,'ArrowRight',(6,11))
        expect(view).to_have_attribute('data-retro-terrain','legacy')
        self.assertEqual(len(sockets),1)

    def test_delayed_region_waits_in_3d_without_request_or_fake_ground(self):
        page = self.browser.new_page(viewport={'width':1280,'height':720})
        self.addCleanup(page.close)
        delayed, outbound = [], []
        route_endpoint = []
        def relay(ws):
            server = ws.connect_to_server()
            route_endpoint.append(ws)
            def rx(payload):
                p = json.loads(payload)
                if p['type']=='region' and p['region'].get('version') == 3:
                    delayed.append(payload)
                else:
                    ws.send(payload)
            def tx(payload):
                outbound.append(json.loads(payload))
                server.send(payload)
            server.on_message(rx)
            ws.on_message(tx)
        page.route_web_socket('**/ws',relay)
        join(page,'Pomalý paket')
        click_mode(page)
        switch(page,hud=True)
        view = page.get_by_test_id(RETRO)
        walk(page,route(pos(page),(14,1)))
        for _ in range(7):
            page.keyboard.press('KeyW')
            page.wait_for_timeout(280)
            if pos(page) == (14,-1):
                break
        expect_pos(page,14,-1)
        expect(view).to_have_attribute('data-retro-terrain','pending')
        expect(view).to_have_attribute('data-retro-tiles','0')
        expect(page.locator('#retro-loading')).to_be_visible()
        count = len(outbound)
        page.keyboard.press('PageDown')
        page.keyboard.press('ArrowRight')
        page.wait_for_timeout(260)
        self.assertEqual(len(outbound),count)
        self.assertGreaterEqual(len(delayed),2)
        for packet in reversed(delayed):
            route_endpoint[0].send(packet)
        expect(view).to_have_attribute('data-retro-terrain',READY)
        expect(page.locator('#retro-loading')).to_be_hidden()
        expect(view).to_have_attribute('data-retro-pending','0')
        expect_pos(page,14,-1)
        self.assertEqual(len(outbound),count)
        page.keyboard.press('Home')
        page.keyboard.press('ArrowLeft')
        page.keyboard.press('KeyS')
        expect_pos(page,14,1)
        expect(view).to_have_attribute('data-retro-terrain','legacy')

    def test_signed_adjacent_exploration_shared_2d_and_gpu_cache(self):
        page = self.browser.new_page(viewport={'width':1280,'height':720})
        peer = self.browser.new_page(viewport={'width':980,'height':700})
        self.addCleanup(page.close); self.addCleanup(peer.close)
        sockets, terrain, packet_ids, biomes = [], dict(
            ((x,y),t) for y,row in enumerate(WORLD['tiles']) for x,t in enumerate(row)), set(), set()
        def rx(payload):
            packet = json.loads(payload)
            if packet['type']=='region' and packet['region'].get('version') == 3:
                r = packet['region']
                packet_ids.add(r['id'])
                terrain.update({(r['x']+x,r['y']+y):t for y,row in enumerate(r['tiles']) for x,t in enumerate(row)})
        def watch(ws):
            sockets.append(ws)
            ws.on('framereceived',rx)
        page.on('websocket',watch)
        owner = AccountClient()
        owner.register('Výprava 3D')
        from test_multiplayer import BASE
        name,value = owner.cookie_header().split('=',1)
        page.context.add_cookies([dict(name=name,value=value,url=BASE)])
        page.goto(BASE,wait_until='domcontentloaded')
        page.get_by_test_id('open-profile').click()
        page.get_by_test_id('profile-enter').click()
        expect(page.get_by_test_id('connection')).to_have_attribute('data-state','online')
        join(peer,'Výprava 2D')
        sid = self_id(page)
        click_mode(page)
        switch(page,hud=True)
        view = page.get_by_test_id(RETRO)
        view.evaluate('c => { c.dataset.fixture="same-gl"; }')
        walk(page,route(pos(page),(14,1)))
        step(page,sockets[0],sid,'ArrowUp',(14,-1),retry=True)
        initial = game(page).get_attribute('data-region-id')
        expect(view).to_have_attribute('data-retro-terrain',READY)
        biomes.add(view.get_attribute('data-retro-terrain'))
        goto(page,sockets[0],sid,terrain,(14,-28),(0,-32,32,0))
        gate, first = seam(page,sockets[0],sid,terrain,-32,(0,-1),(0,-32,32,0))
        expect(view).to_have_attribute('data-retro-terrain',READY)
        biomes.add(view.get_attribute('data-retro-terrain'))
        one = game(page).get_attribute('data-region-id')
        # Next cell is west of the arrived cell, with both axes now signed.
        goto(page,sockets[0],sid,terrain,(4,-36),(0,-64,32,-32))
        gate2, second = seam(page,sockets[0],sid,terrain,0,(-1,0),(0,-64,32,-32))
        expect(view).to_have_attribute('data-retro-terrain',READY)
        biomes.add(view.get_attribute('data-retro-terrain'))
        two = game(page).get_attribute('data-region-id')
        self.assertEqual(len({initial,one,two}),3)
        expect_peer(peer,sid,second)
        expect(view).to_have_attribute('data-fixture','same-gl')
        expect(view).to_have_attribute('data-retro-pending','0')
        self.assertLessEqual(int(view.get_attribute('data-retro-meshes')),32)
        self.assertGreaterEqual(len(packet_ids),12)
        for _ in range(6):
            page.keyboard.press('ArrowLeft')
        expect(page.locator('#retro-compass')).to_have_text('Z')
        expect(view).to_have_attribute('data-retro-pending','0')
        page.wait_for_timeout(170)
        page.screenshot(path=OUT/'open-world-3d-signed-desktop.png',animations='disabled')
        for _ in range(6):
            page.keyboard.press('ArrowRight')
        expect(page.locator('#retro-compass')).to_have_text('S')
        step(page,sockets[0],sid,'ArrowRight',gate2)
        goto(page,sockets[0],sid,terrain,first,(0,-64,32,-32))
        step(page,sockets[0],sid,'ArrowDown',gate)
        goto(page,sockets[0],sid,terrain,(14,-1),(0,-32,32,0))
        step(page,sockets[0],sid,'ArrowDown',(14,1))
        expect(view).to_have_attribute('data-fixture','same-gl')
        expect(view).to_have_attribute('data-retro-terrain','legacy')
        self.assertEqual(len(sockets),1)

    def test_south_and_east_gates_both_directions_on_real_legacy_frontier(self):
        # The same public fixture pins seed and namespace in Compose and the
        # native mirror. A test-only copy of its deterministic v2 generator
        # plans the long route; the game must still obtain and use live chunks.
        from hashlib import sha256
        from pathlib import Path
        import sys
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
        from world.evolution import Evolution
        from test_genesis import gateway_route

        seed = sha256(b'213fb84e-f282-4bc4-a105-32af1cbe6ecc:fixture').hexdigest()
        planner = Evolution(seed)
        for region in planner.regions:
            planner.commit(region,planner.prepare(region,None))

        def path(start,end):
            q, visited = deque([(start,())]), {start}
            while q:
                p, steps = q.popleft()
                if p == end:
                    return steps
                for key,(dx,dy) in STEPS:
                    dest = p[0]+dx,p[1]+dy
                    if dest not in visited:
                        visited.add(dest)
                        if planner.passable(*dest):
                            q.append((dest,(*steps,(key,dest))))
            raise AssertionError((start,end))

        page = self.browser.new_page(viewport={'width':1280,'height':720})
        self.addCleanup(page.close)
        sockets, t2, discovery = [], set(), set()
        def rx(payload):
            e = json.loads(payload)
            if e['type'] == 'region':
                r = e['region']
                if r.get('version') != 3 and r.get('regionId') and r['x'] >= 64:
                    t2.add(r['id'])
                elif r.get('version') == 3:
                    discovery.add(r['regionId'])
        def watch(ws):
            sockets.append(ws); ws.on('framereceived',rx)
        page.on('websocket',watch)
        join(page,'Jih a východ')
        sid = self_id(page)
        click_mode(page)
        switch(page,hud=True)
        view = page.get_by_test_id(RETRO)
        view.evaluate('c => { c.dataset.fixture="no-replacement"; }')
        walk(page, (*gateway_route(), *(('ArrowRight',x,11) for x in range(31,63))))
        step(page,sockets[0],sid,'ArrowRight',(64,11),retry=True)
        expect(view).to_have_attribute('data-retro-terrain',READY)
        previous = (64,11)
        for label, src, dest, outbound, inbound in [
            ('south',(76,60),(76,64),'ArrowDown','ArrowUp'),
            ('east',(124,60),(128,60),'ArrowRight','ArrowLeft'),
        ]:
            for key, where in path(previous,src):
                step(page,sockets[0],sid,key,where,retry=True)
            step(page,sockets[0],sid,outbound,dest,retry=True)
            expect(view).to_have_attribute('data-retro-terrain',READY)
            expect(view).to_have_attribute('data-retro-pending','0')
            self.assertEqual(len(sockets),1)
            expect(view).to_have_attribute('data-fixture','no-replacement')
            step(page,sockets[0],sid,inbound,src)
            expect(view).to_have_attribute('data-retro-terrain',READY)
            previous = src
        self.assertEqual(len(discovery),2)
        self.assertGreaterEqual(len(t2),16)
        self.assertGreater(int(view.get_attribute("data-retro-uploads")),32)
        self.assertLessEqual(int(view.get_attribute('data-retro-meshes')),32)
        # Re-enter old v2 through the same stream after the long exploration;
        # use the existing server packet cache, not a local terrain generator.
        for key,where in path(previous,(64,11)):
            step(page,sockets[0],sid,key,where,retry=True)
        step(page,sockets[0],sid,'ArrowLeft',(62,11))
        expect(view).to_have_attribute('data-retro-terrain','legacy')
        expect(view).to_have_attribute('data-fixture','no-replacement')
