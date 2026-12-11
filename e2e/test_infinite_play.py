"""Desktop and 320 px phone through the same authoritative signed world."""
from collections import deque
import json
import re
import unittest

from playwright.sync_api import expect, sync_playwright

from test_life import mobile_account
from test_multiplayer import EXEC, WORLD, OUT, expect_pos, game, join, pos
from test_profiles_ai import AccountClient
from retro_browser import CHROMIUM, RETRO, WALK, switch


def north_route():
    start = WORLD["spawn"]["x"], WORLD["spawn"]["y"]
    pending = deque([(start, ())])
    seen = {start}
    while pending:
        (x, y), path = pending.popleft()
        if (x, y) == (14, 1):
            return path
        for key, dx, dy in (("ArrowRight", 1, 0), ("ArrowLeft", -1, 0),
                             ("ArrowDown", 0, 1), ("ArrowUp", 0, -1)):
            nx, ny = x+dx, y+dy
            if (0 <= nx < WORLD["width"] and 0 <= ny < WORLD["height"]
                    and (nx, ny) not in seen and WORLD["tiles"][ny][nx] in ".="):
                seen.add((nx, ny))
                pending.append(((nx, ny), (*path, (key, nx, ny))))
    raise AssertionError("Original village lost its north gate")


STEPS = (("ArrowRight", 1, 0), ("ArrowLeft", -1, 0), ("ArrowDown", 0, 1), ("ArrowUp", 0, -1))


def reach_collectible(page, terrain, target, region_origin, reach=1, retro=False):
    board = game(page)
    board.focus()
    start = (int(board.get_attribute('data-x')), int(board.get_attribute('data-y')))
    # The portal crossing was also a move; let the authoritative 125 ms interval elapse.
    page.wait_for_timeout(265)
    explored = set()
    left, top = region_origin

    def inside(point):
        x, y = point
        return left <= x < left + 32 and top <= y < top + 32

    def distance(point):
        return abs(point[0]-target[0]) + abs(point[1]-target[1])

    for _ in range(16):
        pending = deque([(start, ())])
        visited = {start}
        frontiers = []
        route = None
        while pending:
            point, path = pending.popleft()
            if distance(point) <= reach:
                route = path
                break
            for key, dx, dy in STEPS:
                near = (point[0]+dx, point[1]+dy)
                if inside(near) and near not in terrain and point not in explored and path:
                    frontiers.append((distance(point), len(path), point, path))
                if near not in visited and terrain.get(near) in (".", "="):
                    visited.add(near)
                    pending.append((near, (*path, (key, near))))
        if route is None:
            assert frontiers, (start, target, terrain.keys())
            _, _, frontier, route = min(frontiers)
            explored.add(frontier)
        for key, point in route:
            page.keyboard.press(WALK[key] if retro else key)
            expect_pos(page, *point)
            page.wait_for_timeout(265)
            start = point
        if distance(start) <= reach:
            return
    raise AssertionError(f"Collectible unreachable from {start}: {target}")


class InfiniteBrowserAcceptance(unittest.TestCase):
    def test_signed_world_reaches_north_and_shares_actual_320px_atlas(self):
        account = AccountClient()
        _, profile = account.register("Průzkumnice severu")
        OUT.mkdir(exist_ok=True, parents=True)
        with sync_playwright() as pw:
            with pw.chromium.launch(executable_path=EXEC, args=CHROMIUM) as browser:
                desktop = browser.new_context(viewport={"width": 1280, "height": 900}, has_touch=True)
                phone = browser.new_context(viewport={"width": 320, "height": 800}, is_mobile=True,
                                            has_touch=True, device_scale_factor=1)
                terrain, civ = {}, {}

                def read_frame(payload):
                    e = json.loads(payload)
                    if e["type"] == "region" and e["region"].get("version") == 3:
                        chunk = e["region"]
                        terrain.update({(chunk["x"]+x, chunk["y"]+y): tile
                                        for y, row in enumerate(chunk["tiles"]) for x, tile in enumerate(row)})
                    elif e["type"] == "civilization":
                        civ.update(e)

                desktop.on("page", lambda page: page.on(
                    "websocket", lambda socket: socket.on("framereceived", read_frame)))
                scout = mobile_account(desktop, account, profile)
                guest = phone.new_page()
                join(guest, "Sever")
                guest.get_by_test_id("open-overview").tap()
                atlas = guest.get_by_test_id("overview-map")
                expect(atlas.locator('[data-area="village"]')).to_be_visible()
                for key, x, y in north_route():
                    scout.keyboard.press(key)
                    expect_pos(scout, x, y)
                    scout.wait_for_timeout(265)
                # Creation starts only on a real move; wait with normal input.
                for _ in range(10):
                    scout.keyboard.press("ArrowUp")
                    try:
                        expect(game(scout)).to_have_attribute("data-y", "-1", timeout=375)
                        break
                    except AssertionError:
                        continue
                expect_pos(scout, 14, -1)
                expect(game(scout)).to_have_attribute("data-region-id", re.compile(r"^[0-9a-f]{64}$"))
                region = game(scout).get_attribute("data-region-id")
                expect(atlas.locator(f'[data-area="{region}"]')).to_have_attribute("y", "-32")
                panel = scout.get_by_test_id("civilization-panel")
                expect(panel).to_be_visible()
                title = scout.get_by_test_id("civilization-title")
                expect(title).to_contain_text("· Předměty")
                assert civ["settlement"]["buildings"] and civ["objects"]
                switch(scout)
                view = scout.get_by_test_id(RETRO)
                expect(view).to_have_attribute('data-retro-terrain',re.compile(r'^(?!legacy|pending)[a-z]+$'))
                expect(view).to_have_attribute('data-retro-buildings',re.compile(r'^[1-9]'))
                obj = civ["objects"][0]
                reach_collectible(scout, terrain, (obj["x"], obj["y"]), (0, -32),retro=True)
                x,y = pos(scout)
                direction = 6 if obj['x']>x else -6 if obj['x']<x else 12 if obj['y']>y else 0
                for _ in range(abs(direction)):
                    scout.keyboard.press('ArrowRight' if direction>0 else 'ArrowLeft')
                scout.keyboard.press('PageDown')
                expect(view).to_have_attribute('data-retro-pending','0')
                expect(view).to_have_attribute('data-retro-items',re.compile(r'^[1-9]'))
                before = int(view.get_attribute('data-retro-items'))
                title.click()
                button = panel.locator(f'[data-item-action="{obj["id"]}"]')
                expect(button).to_be_enabled()
                button.click()
                inventory = scout.get_by_test_id("civilization-inventory")
                expect(inventory).to_contain_text("×1")
                expect(view).to_have_attribute('data-retro-items',str(before-1))
                panel.screenshot(path=OUT / "civilization-inventory-desktop.png")
                inventory.get_by_role("button", name=re.compile("Položit")).click()
                expect(inventory).to_contain_text("Inventář je prázdný.")
                expect(button).to_be_enabled()
                game(scout).focus()
                for _ in range(abs(direction)):
                    scout.keyboard.press('ArrowLeft' if direction>0 else 'ArrowRight')
                scout.keyboard.press('Home')
                house = next(b for b in civ["settlement"]["buildings"] if b["kind"] == "house")
                reach_collectible(scout, terrain, (house["x"], house["y"]), (0, -32),retro=True)
                inspect = panel.locator(f'[data-item-action="{house["id"]}"]')
                expect(inspect).to_be_enabled()
                expect(view).to_have_attribute('data-retro-buildings',re.compile(r'^[1-9]'))
                game(scout).screenshot(path=OUT/'open-world-3d-settlement-desktop.png',animations='disabled')
                inspect.click()
                expect(scout.get_by_test_id("civilization-building-detail")).to_contain_text("Dům: Obydlí osadníků.")
                panel.screenshot(path=OUT / "civilization-building-desktop.png")
                form = scout.get_by_test_id("region-name-form")
                form.locator("#region-name").fill("Severní záře")
                form.get_by_role("button", name="Uložit název").click()
                expect(guest.get_by_test_id("overview-dialog").get_by_role("list", name="Objevené oblasti")).to_contain_text("Severní záře")
                guest.get_by_test_id("overview-zoom-in").tap()
                expect(atlas).to_have_attribute("data-zoom", "1.5")
                guest.get_by_test_id("overview-dialog").screenshot(path=OUT / "infinite-atlas-320.png")
                reach_collectible(scout, terrain, (14, -1), (0, -32), reach=0,retro=True)
                expect(scout.get_by_test_id("genesis-hint")).to_have_text(
                    "Návrat · Severní brána: X 14 / Y -1, krok dolů."
                )
                scout.keyboard.press("KeyS")
                expect_pos(scout, 14, 1)
                expect(scout.get_by_test_id("region-location")).to_have_text("Gemma Village")
                expect(view).to_have_attribute('data-retro-terrain','legacy')
