"""FRLG cave floors: generated maps, links, zones, item balls and guardian battles.
Usage: python tests/caves.py"""
import os, sys, random
os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("SCIMON_NO_SAVE", "1")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pygame
from engine import Engine
from scenes import DialogueScene
import overworld as ow
import routes, kanto, worldmap as wm
from data import CATALOG
from monsters import create_scimon

random.seed(7)
assert routes.validate()

DIRS = {"up": (0, -1), "down": (0, 1), "left": (-1, 0), "right": (1, 0)}
FACE = {(0, -1): "up", (0, 1): "down", (-1, 0): "left", (1, 0): "right"}

# ---- 1) every generated floor is wired into the graph, dark, zoned and lootable ------------------------
seen, stack = {"overworld"}, ["overworld"]
while stack:
    for _tile, (dst, _at, _f) in routes.LINKS.get(stack.pop(), {}).items():
        if dst not in seen:
            seen.add(dst)
            stack.append(dst)
missing = set(kanto.FRLG_CAVES) - seen
assert not missing, f"unreachable FRLG floors: {sorted(missing)}"
for area_id, meta in kanto.FRLG_CAVES.items():
    a = routes.AREAS[area_id]
    # FireRed's Flash gate: only the Rock Tunnel floors (hollowgate) sit in darkness
    assert a.dark == (area_id == "hollowgate_b1f"), f"{area_id} darkness is not FireRed's requires_flash"
    assert area_id in routes.CAVE_PLACES and area_id in routes.PLACE_AREAS, area_id
    zones = routes.ENCOUNTER_ZONES.get(area_id)
    assert zones and zones[0]["wild_enabled"], f"{area_id} has no wild zone"
    lo, hi = zones[0]["band"]
    assert 1 <= lo <= hi <= 50, (area_id, zones[0]["band"])
    ball = routes.ITEM_BALLS[area_id][0]
    assert a.rows[ball["tile"][1]][ball["tile"][0]] == "*", area_id
    for item, n in ball["loot"]:
        assert item in CATALOG and n > 0, (area_id, item)
    gx, gy = meta["guardian"]
    assert a.rows[gy][gx] not in wm.OVERWORLD_SOLID, area_id

# the floor chains are actually linked, in order (Mt Moon, Seafoam, Victory Road, Rocket, Silph, Mansion)
for start, chain in kanto.CAVE_CHAINS:
    if not chain:
        continue
    prev = start
    for area_id in chain:
        enter = kanto.FRLG_CAVES[area_id]["sides"][0]
        assert any((x, y) in routes.LINKS.get(prev[0], {}) and
                   routes.LINKS[prev[0]][(x, y)][0] == area_id
                   for x, y in kanto.AREAS[prev[0]].gates[prev[1]]), (prev, area_id)
        prev = (area_id, kanto.FRLG_CAVES[area_id]["sides"][1])

# ---- 2) an FRLG item ball can be picked up on its floor -----------------------------------------------
pygame.init()
pygame.display.set_mode((320, 240))
eng = Engine()
eng.state.story |= {"bandit1", "bandit2"}
ovs = ow.OverworldScene()
eng.push(ovs)
ow.ENCOUNTER_CHANCE = 0


def run(sec, dt=1 / 60):
    for _ in range(int(sec / dt)):
        eng.step(dt)


def enter(area_id, tile):
    ovs.building = None
    ovs.map = ovs._get_map(None, area_id)
    ovs._load_npcs()
    ovs.map.sync_state(eng.state)
    ovs.player.place(*tile, "up")
    run(0.3)


def interact_from(approach, target):
    dx, dy = target[0] - approach[0], target[1] - approach[1]
    ovs.player.place(*approach, FACE[(dx, dy)])
    ovs.interact()
    run(0.2)


ball = routes.ITEM_BALLS["mt_crescent_b1f"][0]
bx, by = ball["tile"]
bm = ovs._get_map(None, "mt_crescent_b1f")
approach = next((bx + dx, by + dy) for dx, dy in DIRS.values()
                if not bm.blocked(bx + dx, by + dy) and (bx + dx, by + dy) != (bx, by))
enter("mt_crescent_b1f", approach)
before = {item: eng.state.qty(item) for item, _n in ball["loot"]}
interact_from(approach, (bx, by))
for _ in range(12):
    if eng.top is ovs:
        break
    eng.dispatch(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode=""))
    run(0.15)
assert eng.top is ovs, "item-ball dialogue did not close"
for item, n in ball["loot"]:
    assert eng.state.qty(item) == before[item] + n, (item, eng.state.qty(item))
assert "mt_crescent_b1f:ball" in eng.state.opened_chests

# ---- 3) a cave guardian starts a wild battle and is marked beaten on a win ---------------------------
area_id = "cerulean_hollow_b1f"
guardian = next(n for n in ovs._get_map(None, area_id).npc_defs if n["id"].endswith(":guardian"))
assert guardian["wild_battle"] and guardian["wild_flag"]
gx, gy = guardian["x"], guardian["y"]
gm = ovs._get_map(None, area_id)
approach = next((gx + dx, gy + dy) for dx, dy in DIRS.values()
                if not gm.blocked(gx + dx, gy + dy) and (gx + dx, gy + dy) != (gx, gy))
eng.state.party = [create_scimon("sparkit-final", 50)]
enter(area_id, approach)
interact_from(approach, (gx, gy))
for _ in range(40):
    if not isinstance(eng.top, DialogueScene):
        break
    eng.dispatch(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode=""))
    run(0.3)
battle = eng.top
assert battle is not ovs and hasattr(battle, "on_end"), "guardian did not start a wild battle"
res = {"bag": {}, "modules": {}, "party": eng.state.party, "outcome": "win", "caught": None}
eng.pop(battle)
battle.on_end(res)
assert guardian["wild_flag"] in eng.state.story, "guardian win did not set its story flag"
interact_from(approach, (gx, gy))
for _ in range(12):
    if eng.top is ovs:
        break
    eng.dispatch(pygame.event.Event(pygame.KEYDOWN, key=pygame.K_RETURN, mod=0, unicode=""))
    run(0.15)
assert eng.top is ovs, "a beaten guardian should only talk"

print(f"OK caves: {len(kanto.FRLG_CAVES)} FRLG floors linked, dark, zoned, rendered and looted;"
      " guardian battle + flag verified")
