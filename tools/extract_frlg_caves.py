"""Generate SCI-MON cave floor maps from the pokefirered decomp.

    python tools/extract_frlg_caves.py

Reads each listed FireRed layout's blockdata and the metatile attributes of its
primary/secondary tilesets, turns walkable/solid metatiles into SCI-MON's ASCII
overworld legend, carves the two-border-tile gates SCI-MON needs, and writes
cave_maps.py next to kanto.py.  The generated module is committed, so the game
never needs the decomp at runtime.

Metatile attribute layout: src/fieldmap.c:61-83 (behaviour = bits 0-8).
"""
import json
import os
import struct

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.environ.get("FRLG_ROOT", "/home/mmniranjan07/pokefirered")
OUT = os.path.normpath(os.path.join(HERE, "..", "cave_maps.py"))
NUM_PRIMARY = 640

SOLID = set("TWwBhkHfcbNMOxyYSmauqrQijvlL" "XnZoctKdJ" "^*")
WALL = "h"
ROCK = "r"
WATER = "W"
ROAD = "P"
GRASS = "g"

WALK_BEHAVIORS = ({0x00, 0x02, 0x08, 0x0A, 0x0B, 0x0C}
                  | set(range(0x20, 0x2C)) | set(range(0x40, 0x48))
                  | set(range(0x50, 0x59)) | set(range(0x60, 0x70)) | {0x71})
WATER_BEHAVIORS = {0x10, 0x11, 0x12, 0x13, 0x15, 0x16, 0x17, 0x19, 0x1A, 0x1B}
GRASS_BEHAVIORS = {0x02, 0x0B}

# (scimon area id, FRLG layout id, scimon display name, theme)
CAVES = [
    ("mt_crescent_b1f", "LAYOUT_MT_MOON_B1F", "Mt. Crescent Deep", "mountain"),
    ("mt_crescent_b2f", "LAYOUT_MT_MOON_B2F", "Mt. Crescent Crater", "mountain"),
    ("hollowgate_b1f", "LAYOUT_ROCK_TUNNEL_B1F", "Hollowgate Lower", "tunnel"),
    ("seaglass_b1f", "LAYOUT_SEAFOAM_ISLANDS_B1F", "Seaglass Grotto B1", "mountain"),
    ("seaglass_b2f", "LAYOUT_SEAFOAM_ISLANDS_B2F", "Seaglass Grotto B2", "mountain"),
    ("seaglass_b3f", "LAYOUT_SEAFOAM_ISLANDS_B3F", "Seaglass Grotto B3", "mountain"),
    ("seaglass_b4f", "LAYOUT_SEAFOAM_ISLANDS_B4F", "Seaglass Grotto Depths", "mountain"),
    ("ascent_2f", "LAYOUT_VICTORY_ROAD_2F", "Ascent Road 2F", "mountain"),
    ("ascent_3f", "LAYOUT_VICTORY_ROAD_3F", "Ascent Road 3F", "mountain"),
    ("diglets_warren", "LAYOUT_DIGLETTS_CAVE_B1F", "Burrow Warren", "tunnel"),
    ("cerulean_hollow_1f", "LAYOUT_CERULEAN_CAVE_1F", "Tidebrook Hollow 1F", "mountain"),
    ("cerulean_hollow_2f", "LAYOUT_CERULEAN_CAVE_2F", "Tidebrook Hollow 2F", "mountain"),
    ("cerulean_hollow_b1f", "LAYOUT_CERULEAN_CAVE_B1F", "Tidebrook Hollow Depths", "mountain"),
    ("bandit_cache_b1f", "LAYOUT_ROCKET_HIDEOUT_B1F", "Bandit Cache B1", "tunnel"),
    ("bandit_cache_b2f", "LAYOUT_ROCKET_HIDEOUT_B2F", "Bandit Cache B2", "tunnel"),
    ("bandit_cache_b3f", "LAYOUT_ROCKET_HIDEOUT_B3F", "Bandit Cache B3", "tunnel"),
    ("bandit_cache_b4f", "LAYOUT_ROCKET_HIDEOUT_B4F", "Bandit Cache B4", "tunnel"),
] + [(f"aurum_spire_{n}f", f"LAYOUT_SILPH_CO_{n}F", f"Aurum Spire {n}F", "tunnel")
     for n in range(1, 12)] + [
    ("cinderfall_mansion_1f", "LAYOUT_POKEMON_MANSION_1F", "Old Mansion 1F", "tunnel"),
    ("cinderfall_mansion_2f", "LAYOUT_POKEMON_MANSION_2F", "Old Mansion 2F", "tunnel"),
    ("cinderfall_mansion_3f", "LAYOUT_POKEMON_MANSION_3F", "Old Mansion 3F", "tunnel"),
    ("cinderfall_mansion_b1f", "LAYOUT_POKEMON_MANSION_B1F", "Old Mansion Cellar", "tunnel"),
    ("power_relay", "LAYOUT_POWER_PLANT", "Power Relay", "tunnel"),
    ("underpath_north", "LAYOUT_UNDERGROUND_PATH_NORTH_SOUTH_TUNNEL", "Underpath North", "tunnel", "ns"),
    ("underpath_east", "LAYOUT_UNDERGROUND_PATH_EAST_WEST_TUNNEL", "Underpath East", "tunnel"),
]


def _read_attrs(folder):
    data = open(os.path.join(ROOT, "data", "tilesets", folder, "metatile_attributes.bin"), "rb").read()
    return [struct.unpack_from("<I", data, i * 4)[0] & 0x1FF for i in range(len(data) // 4)]


def _camel(name):
    folder = name.replace("gTileset_", "")
    return folder[0].lower() + "".join(("_"
                                       + ch.lower()) if ch.isupper() else ch.lower() for ch in folder[1:])


def _glyph(mid, prim, sec):
    ts, idx = (prim, mid) if mid < NUM_PRIMARY else (sec, mid - NUM_PRIMARY)
    behaviour = ts[idx] if idx < len(ts) else 0
    if behaviour in GRASS_BEHAVIORS:
        return GRASS
    if behaviour in WALK_BEHAVIORS:
        return ROAD
    if behaviour in WATER_BEHAVIORS:
        return WATER
    return ROCK if behaviour >= 0x80 else WALL


def _neighbors(x, y, w, h, grid, solid):
    for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1)):
        nx, ny = x + dx, y + dy
        if 0 <= nx < w and 0 <= ny < h and grid[ny][nx] not in solid:
            yield nx, ny


def _component(grid, w, h, start):
    seen, stack = {start}, [start]
    while stack:
        for n in _neighbors(*stack.pop(), w, h, grid, SOLID):
            if n not in seen:
                seen.add(n)
                stack.append(n)
    return seen


def _carve(grid, w, h, a, b):
    x, y = a
    tx, ty = b
    while x != tx:
        x += 1 if tx > x else -1
        if grid[y][x] in SOLID:
            grid[y][x] = ROAD
    while y != ty:
        y += 1 if ty > y else -1
        if grid[y][x] in SOLID:
            grid[y][x] = ROAD


def _build(layout, prim, sec, sides="we"):
    w, h = layout["width"], layout["height"]
    blocks = open(os.path.join(ROOT, layout["blockdata_filepath"]), "rb").read()
    grid = [[_glyph(struct.unpack_from("<H", blocks, (y * w + x) * 2)[0] & 0x3FF, prim, sec)
             for x in range(w)] for y in range(h)]

    if sides == "we":
        west = east = max(1, h // 3)
        for x in range(0, 4):
            for y in (west, west + 1):
                if y < h - 1:
                    grid[y][x] = ROAD
        for x in range(w - 4, w):
            for y in (east, east + 1):
                if y < h - 1:
                    grid[y][x] = ROAD
        entry = (1, west)
    else:
        north = south = max(1, w // 3)
        for y in range(0, 4):
            for x in (north, north + 1):
                if x < w - 1:
                    grid[y][x] = ROAD
        for y in range(h - 4, h):
            for x in (north, north + 1):
                if x < w - 1:
                    grid[y][x] = ROAD
        entry = (north, 1)

    main = _component(grid, w, h, entry)
    for y in range(h):
        for x in range(w):
            if grid[y][x] in SOLID or (x, y) in main:
                continue
            comp = _component(grid, w, h, (x, y))
            if not comp & main:
                best = min(comp, key=lambda c: min(abs(c[0] - m[0]) + abs(c[1] - m[1]) for m in main))
                target = min(main, key=lambda m: abs(best[0] - m[0]) + abs(best[1] - m[1]))
                _carve(grid, w, h, best, target)
                main |= comp

    open_tiles = [(x, y) for y in range(h) for x in range(w) if grid[y][x] not in SOLID]
    mx, my = min(3, w // 4), min(3, h // 4)
    patches = [t for t in open_tiles if mx <= t[0] < w - mx and my <= t[1] < h - my]
    for x, y in patches[::max(1, len(patches) // 12)][:12]:
        for dy in range(2):
            for dx in range(2):
                if y + dy < h - 1 and x + dx < w - 1 and grid[y + dy][x + dx] == ROAD:
                    grid[y + dy][x + dx] = GRASS
    if not any(GRASS in row for row in grid):
        cx, cy = open_tiles[len(open_tiles) // 2]
        for x, y in ((cx, cy), (cx + 1, cy), (cx, cy + 1)):
            if 0 <= x < w and 0 <= y < h and grid[y][x] == ROAD:
                grid[y][x] = GRASS

    ball = patches[len(patches) // 3] if patches else open_tiles[len(open_tiles) // 2]
    guardian = patches[2 * len(patches) // 3] if patches else open_tiles[len(open_tiles) // 3]
    grid[ball[1]][ball[0]] = "*"
    return ["".join(row) for row in grid], dict(w=w, h=h, sides=sides,
                                                gates={"w": west, "e": east} if sides == "we"
                                                else {"n": north, "s": south},
                                                start=entry, ball=ball, guardian=guardian)


def main():
    layouts = {l["id"]: l for l in json.load(open(os.path.join(ROOT, "data", "layouts", "layouts.json")))["layouts"] if l}
    prim = _read_attrs("primary/general")
    sec_cache = {}
    out = {}
    for cave in CAVES:
        area_id, layout_id, name, theme = cave[:4]
        sides = cave[4] if len(cave) > 4 else "we"
        layout = layouts[layout_id]
        sec_name = _camel(layout["secondary_tileset"])
        if sec_name not in sec_cache:
            sec_cache[sec_name] = _read_attrs("secondary/" + sec_name)
        rows, meta = _build(layout, prim, sec_cache[sec_name], sides)
        meta.update(name=name, theme=theme, layout=layout_id, rows=rows)
        out[area_id] = meta
        print(f"{area_id:26s} {len(rows[0]):3d}x{len(rows):3d}  {layout_id}")
    with open(OUT, "w") as f:
        f.write('"""Generated by tools/extract_frlg_caves.py from the pokefirered decomp.  Do not edit."""\n')
        f.write("CAVES = {\n")
        for area_id, meta in out.items():
            f.write(f"    {area_id!r}: {{\n")
            for key in ("name", "theme", "layout", "w", "h", "sides", "gates", "start", "ball", "guardian"):
                f.write(f"        {key!r}: {meta[key]!r},\n")
            f.write("        'rows': [\n")
            for row in meta["rows"]:
                f.write(f"            {row!r},\n")
            f.write("        ],\n    },\n")
        f.write("}\n")
    print("wrote", OUT)


if __name__ == "__main__":
    main()
