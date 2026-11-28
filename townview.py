"""Renderer for the revamped Riven Town overworld.

The ground (grass variants, cobbled roads with kerbs, plaza, crop plots, hedges, fences, pond coping, sea wall) and the
buildings are baked once into one big Surface.  Tall scenery (trees, lamp posts, benches, stalls...) becomes depth-sorted
`Prop`s so characters walk behind canopies and in front of benches.  Animated extras (pond shimmer + fountain, lamp glow,
chimney smoke, lab beacon, road studs, name tags that fade in near a building) are drawn per frame by `draw_fx`.

Sand and ocean tiles are drawn by map.draw_overworld_tile exactly as before.  The beach only gains dressing cut from the
original beach art (tools/generate_original_art.py -> assets/town/beach_*.png): palms and sprouts (Q, i) and rock lumps
(j) are depth-sorted props, tide pools (v, 2x2 small or 3x3 rock-ringed) and sand flowers (z) are baked onto the sand.
Art comes from assets/town/*.png (built by tools/town_terrain.py, town_props.py, town_buildings.py).
"""
import math

import pygame

import assets
import worldmap as wm
from interiors import Prop
from settings import PX, TILE, VOID

ROAD_LIKE = set("PpD")
GRASS_UNDER = set("GgFTBDHfLbNMOxyYSmauqrcp")      # tiles drawn over a lawn (everything except road/sand/sea/pond/wall)


_h2 = {}


def hash2(x, y):
    """Value-noise hash, memoized: the map bake calls it several times per tile (and clearing a field
    obstacle rebakes the whole map), so a dict lookup beats recomputing the sin()."""
    key = (x, y)
    n = _h2.get(key)
    if n is None:
        n = math.sin(x * 127.1 + y * 311.7) * 43758.5453
        n -= math.floor(n)
        if len(_h2) > 200000:                    # bounded: a full-region bake is ~60k calls
            _h2.clear()
        _h2[key] = n
    return n


def _rel(name):
    """Asset path for a sprite name: bare names live in assets/town/, names with a folder ("mpw/buildings/lab") are paths."""
    return f"{name}.png" if "/" in name else f"town/{name}.png"


def spr(name, k=PX):
    """Native sprite scaled by `k` (x3 by default, cached).  Integer k keeps the nearest-neighbour
    pixels crisp; fractional k (trees at 1.25x, bushes at 0.5x) smoothscales, so scrolling never shimmers."""
    rel = _rel(name)
    img = assets.image(rel)
    w, h = max(1, int(img.get_width() * k)), max(1, int(img.get_height() * k))
    return assets.scaled(rel, w, h, smooth=not float(k).is_integer())


def tile(name):
    return assets.scaled(f"town/{name}.png", TILE, TILE, smooth=False)


# Terrain themes per encounter-zone habitat (routes.ENCOUNTER_ZONES): the ground takes the tint of the
# Scimon that live there -- scorched under volcanic packs, withered lavender in ghost patches, grey-green
# moss in caves, dry ochre on the highland, frosted gold on the plateau, sea-green by the water.
HABITAT_THEME = {
    "meadow":   dict(tint=None,            wash=None,       spec=("#e8c33a", "#e05a72")),
    "forest":   dict(tint=(196, 220, 178), wash=(0, 14, 0), spec=("#7ec850", "#5aa042")),
    "cave":     dict(tint=(184, 204, 196), wash=(2, 18, 10), spec=("#8fd0a0", "#a5e8b8")),
    "city":     dict(tint=(222, 233, 200), wash=(8, 12, 0), spec=("#8fd05a", "#a5dc70")),
    "ghost":    dict(tint=(192, 186, 212), wash=(34, 10, 52), spec=("#b9b9d2", "#cfcae0")),
    "water":    dict(tint=(190, 222, 216), wash=(0, 18, 16), spec=("#7ee0d0", "#a5ecdf")),
    "sea":      dict(tint=(174, 212, 212), wash=(0, 16, 20), spec=("#66d0c0", "#8fe0d5")),
    "volcanic": dict(tint=(226, 200, 172), wash=(36, 10, 0), spec=("#e06838", "#f0a03a")),
    "highland": dict(tint=(230, 218, 182), wash=(18, 10, 0), spec=("#cfc27a", "#e0d495")),
    "plateau":  dict(tint=(230, 224, 194), wash=(20, 16, 6), spec=("#efe8c8", "#fdf8e0")),
    "tunnel":   dict(tint=(184, 222, 220), wash=(0, 20, 20), spec=("#7ef2ff", "#a5f5ff")),
}
_theme_cache = {}


def themed(name, habitat):
    """A ground sprite tinted by the tile's habitat: multiply darkens toward the theme, the additive wash
    carries the hue (lavender ghost ground, scorched volcanic, sea-green...).  One cached surface per pair."""
    theme = HABITAT_THEME.get(habitat) if habitat else None
    if not theme or not theme["tint"]:
        return tile(name)
    key = (name, habitat)
    if key not in _theme_cache:
        img = tile(name).copy()
        img.fill(theme["tint"], special_flags=pygame.BLEND_RGB_MULT)
        if theme["wash"]:
            img.fill(theme["wash"], special_flags=pygame.BLEND_RGB_ADD)
        _theme_cache[key] = img
    return _theme_cache[key]


def tile_n(name, w, h):
    """A sprite stretched over w x h tiles (the 32x32 / 48x48 tide pools are exactly 2x2 / 3x3 tiles at x3)."""
    return assets.scaled(f"town/{name}.png", w * TILE, h * TILE, smooth=False)


# ---------------------------------------------------------------------------------------------------- tiles
def _at(rows, x, y):
    if 0 <= y < len(rows) and 0 <= x < len(rows[0]):
        return rows[y][x]
    return "T"


def _lawn(s, x, y, flowers=False, habitat=None):
    h = hash2(x, y)
    s.blit(themed(f"{'gflower' if flowers else 'grass'}_{int(h * 4) % 4}", habitat), (x * TILE, y * TILE))


def _crop_kind(x, y):
    kinds = ["tomato", "cabbage", "wheat", "carrot", "lettuce", "berry"]
    return kinds[((x * 2 + y) // 2) % len(kinds)]


def draw_ground(s, rows, draw_old_tile, habitats=None):
    """Bakes the ground once.  `habitats` (a per-tile habitat-id grid from routes.habitat_grid) themes the
    terrain after the wild Scimon that live there: the grass underfoot takes the habitat's tint, tall-grass
    tufts are recoloured with a habitat speck (embers, glow, frost...) and volcanic ash replaces the sand."""
    h_, w_ = len(rows), len(rows[0])

    def hab(x, y):
        return habitats[y][x] if habitats else None

    for y in range(h_):
        for x in range(w_):
            t = rows[y][x]
            sx, sy = x * TILE, y * TILE
            hb = hab(x, y)
            theme = HABITAT_THEME.get(hb) if hb else None
            if t in "sWQijvzU":
                # the beach and ocean: original tile code; beach dressing (Q i j v z) and sea glass (U) stand on sand
                draw_old_tile(s, "W" if t == "W" else "s", sx, sy, x, y, rows, habitat=hb)
                if t == "z":
                    s.blit(tile(f"beach_flowers_{int(hash2(x + 5, y + 9) * 6) % 6}"), (sx, sy))
                elif t == "U":
                    s.blit(tile(f"seaglass_{int(hash2(x + 3, y + 7) * 3) % 3}"), (sx, sy))
                continue
            if t in "RI":                       # bridges and piers: water shows around the planks
                draw_old_tile(s, "W", sx, sy, x, y, rows, habitat=hb)
                if t == "I":
                    s.blit(tile("pier_plank"), (sx, sy))
                else:
                    horiz = _at(rows, x - 1, y) in "RI" or _at(rows, x + 1, y) in "RI"
                    s.blit(tile("bridge_h" if horiz else "bridge_v"), (sx, sy))
                continue
            if t == "V":
                s.blit(tile(f"volcanic_ground_{int(hash2(x, y) * 3) % 3}"), (sx, sy))
            elif t == "o":
                s.blit(tile("lava_pool_0"), (sx, sy))
            elif t == "P" or t == "D":
                s.blit(themed(f"road_{int(hash2(x, y) * 4) % 4}", hb), (sx, sy))
            elif t == "p":
                s.blit(tile(f"plaza_{(x + y) % 2 + int(hash2(x, y) * 2) * 2}"), (sx, sy))
            elif t == "g":
                s.blit(themed(f"tallgrass_{int(hash2(x, y) * 4) % 4}", hb), (sx, sy))
                if theme:
                    spec = theme["spec"][0 if hash2(x, y) < 0.5 else 1]
                    px_ = sx + (10 if hash2(x + 1, y) > 0.5 else 26)
                    py_ = sy + (14 if hash2(x, y + 1) > 0.5 else 30)
                    s.fill(spec, (px_, py_, 6, 6))
            elif t == "F":
                _lawn(s, x, y, True, hb)
            elif t == "w":
                s.blit(tile("pond_0"), (sx, sy))
            elif t in "hk":
                s.blit(_wall_tile(x, _at(rows, x, y - 1) in "hk", _at(rows, x, y + 1) in "hk"), (sx, sy))
            elif t == "c":
                s.blit(tile(f"crop_{_crop_kind(x, y)}_{(x + y) % 2}"), (sx, sy))
            elif t == "^":                                   # waterfall column: the full tile-art delegate
                draw_old_tile(s, "^", sx, sy, x, y, rows)
            elif t in "%&":                                  # sapling / cracked cinder rock (field obstacles)
                draw_old_tile(s, t, sx, sy, x, y, rows)
            else:
                _lawn(s, x, y, False, hb)
            if t in "Pp":                                             # kerbs where the road meets the lawn
                for key, dx, dy in (("n", 0, -1), ("s", 0, 1), ("w", -1, 0), ("e", 1, 0)):
                    if _at(rows, x + dx, y + dy) not in ROAD_LIKE:
                        s.blit(tile(f"kerb_{key}"), (sx, sy))
    # hedges and fences autotile after the lawn exists
    for y in range(h_):
        for x in range(w_):
            t = rows[y][x]
            sx, sy = x * TILE, y * TILE
            if t == "H":
                l, r = _at(rows, x - 1, y) == "H", _at(rows, x + 1, y) == "H"
                kind = "mid" if (l and r) else "l" if r else "r" if l else "solo"
                s.blit(tile(f"hedge_{kind}"), (sx, sy))
            elif t == "f":
                l, r = _at(rows, x - 1, y) == "f", _at(rows, x + 1, y) == "f"
                u, d = _at(rows, x, y - 1) == "f", _at(rows, x, y + 1) == "f"
                if (l or r) and not (u or d):
                    s.blit(tile("fence_h"), (sx, sy))
                elif (u or d) and not (l or r):
                    s.blit(tile("fence_v"), (sx, sy))
                    if not u:
                        s.blit(tile("fence_post"), (sx, sy))
                else:
                    s.blit(tile("fence_post"), (sx, sy))
                    if l or r:
                        s.blit(tile("fence_h"), (sx, sy))
    _draw_ledges(s, rows)
    _draw_tide_pools(s, rows)
    # stone rim around the pond
    for y in range(h_):
        for x in range(w_):
            if rows[y][x] != "w":
                continue
            for key, dx, dy in (("n", 0, -1), ("s", 0, 1), ("w", -1, 0), ("e", 1, 0)):
                if _at(rows, x + dx, y + dy) != "w":
                    nx, ny = (x + dx) * TILE, (y + dy) * TILE
                    s.blit(tile(f"coping_{key}"), (nx, ny))


_ledge_cache = {}
_LEDGE_HI, _LEDGE_LIP, _LEDGE_FACE, _LEDGE_DARK = (226, 204, 160), (196, 170, 128), (152, 118, 84), (98, 74, 52)


def _ledge_piece(left_end, right_end, vertical, strip_right, variant):
    """One 16x16 art-pixel ledge tile (x3).  Horizontal: tan lip, brown face, dark foot and a soft shadow, with the ends
    rounded where the ledge stops.  Vertical (the side edge of a ledge run): a 4-pixel wide brown column."""
    key = (left_end, right_end, vertical, strip_right, variant)
    img = _ledge_cache.get(key)
    if img is not None:
        return img
    img = pygame.Surface((TILE, TILE), pygame.SRCALPHA)

    def px(x, y, w, h, col):
        img.fill(col, (x * PX, y * PX, w * PX, h * PX))

    if vertical:
        x0 = 11 if strip_right else 1
        px(x0 + (0 if strip_right else 3), 0, 1, 16, _LEDGE_LIP)          # lit inner edge
        px(x0 + (1 if strip_right else 1), 0, 2, 16, _LEDGE_FACE)
        px(x0 + (3 if strip_right else 0), 0, 1, 16, _LEDGE_DARK)         # dark outer edge
        for y in range(1, 16, 4):                                           # a few stones
            px(x0 + 1 + (variant + y) % 2, y, 1, 1, _LEDGE_DARK)
    else:
        a, b = (1 if left_end else 0), (15 if right_end else 16)
        px(a, 9, b - a, 1, _LEDGE_HI)
        px(a, 10, b - a, 1, _LEDGE_LIP)
        px(a, 11, b - a, 3, _LEDGE_FACE)
        px(a + (1 if left_end else 0), 14, b - a - (1 if left_end else 0) - (1 if right_end else 0), 1, _LEDGE_DARK)
        for i in range(variant % 4, 16, 4):                                 # stone seams
            if a <= i < b:
                px(i, 11, 1, 2, _LEDGE_DARK)
        shade = pygame.Surface((TILE, PX), pygame.SRCALPHA)
        shade.fill((0, 0, 0, 55))
        img.blit(shade, (a * PX, 15 * PX), pygame.Rect(0, 0, (b - a) * PX, PX))
    _ledge_cache[key] = img
    return img


def _draw_ledges(s, rows):
    """One-way ledges ('l').  A tile with ledge neighbours left/right is a horizontal run; a tile with ledge tiles only above
    or below is the vertical side edge of a run, drawn on the side the run extends from."""
    for y in range(len(rows)):
        for x in range(len(rows[0])):
            if rows[y][x] != "l":
                continue
            l, r = _at(rows, x - 1, y) == "l", _at(rows, x + 1, y) == "l"
            u, d = _at(rows, x, y - 1) == "l", _at(rows, x, y + 1) == "l"
            vertical = (u or d) and not (l or r)
            strip_right = True
            if vertical:                                           # find the horizontal run this column belongs to
                yy = y
                while yy > 0 and rows[yy - 1][x] == "l":
                    yy -= 1
                while yy < len(rows) and rows[yy][x] == "l":
                    if _at(rows, x - 1, yy) == "l":
                        strip_right = True
                        break
                    if _at(rows, x + 1, yy) == "l":
                        strip_right = False
                        break
                    yy += 1
            s.blit(_ledge_piece(not l, not r, vertical, strip_right, x % 4), (x * TILE, y * TILE))


_wall_cache = {}


def _wall_tile(x, wall_above, wall_below):
    """Sea wall / stone ledge piece.  The sprite is a grass cap over a stone face; where another wall tile sits above, only
    the face is drawn (its brick rows repeated), so vertical ledges read as one continuous stone wall instead of stacked
    caps.  The bottom row of the sprite is the wall's dark foot and is kept only where the wall ends."""
    key = (x % 4, wall_above, wall_below)
    img = _wall_cache.get(key)
    if img is None:
        base = tile(f"seawall_{x % 4}")
        if not wall_above:
            img = base
        else:
            face = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
            body_top, body_rows = 6 * PX, 9 * PX                     # sprite rows 6..14: brick body without the foot
            for y in range(0, TILE, body_rows):
                face.blit(base, (0, y), pygame.Rect(0, body_top, TILE, min(body_rows, TILE - y)))
            if not wall_below:
                face.blit(base, (0, TILE - PX), pygame.Rect(0, TILE - PX, TILE, PX))
            img = face
        _wall_cache[key] = img
    return img


def _draw_tide_pools(s, rows):
    """Each rectangle of 'v' tiles is one pool: 2x2 -> small sand pool (4 variants), 3x3 -> the rock-ringed pool."""
    seen = set()
    for y in range(len(rows)):
        for x in range(len(rows[0])):
            if rows[y][x] != "v" or (x, y) in seen:
                continue
            w = h = 0
            while _at(rows, x + w, y) == "v":
                w += 1
            while _at(rows, x, y + h) == "v":
                h += 1
            for yy in range(y, y + h):
                for xx in range(x, x + w):
                    seen.add((xx, yy))
            name = "beach_pool_big" if w == 3 else f"beach_pool_s{int(hash2(x, y) * 4) % 4}"
            s.blit(tile_n(name, w, h), (x * TILE, y * TILE))


# ---------------------------------------------------------------------------------------------------- props
PROP_SPRITE = {"L": "lamp_post", "b": "bench_0", "N": "notice_board", "x": "crate_stack", "y": "barrel", "Y": "hay_bale",
               "S": "signpost", "m": "mailbox", "a": "scarecrow", "q": "well", "u": "bush_0", "r": "rock_small",
               "n": "cinder_rock", "Z": "monument", "C": "moon_crystal", "t": "tunnel_beam", "K": "garden_arch",
               "d": "mooring_post"}


# Green trees cut from Trees.png (assets/mpw/trees, built by tools/build_mpw_assets.py).  Only green species are used:
# round and conical crowns, drawn at 1.25x native size (about 1.6 tiles wide) with a soft ground shadow; the big round tree is rare.
GREEN_TREES = ("tree_a1", "tree_a2", "tree_a4", "tree_a5", "tree_a7", "tree_a8", "tree_a9", "tree_b3", "tree_b7",
               "tree_c0", "tree_c4", "tree_c8")
_shadowed = {}


def _tree_name(x, y, rows, green_only=False):
    """Name of the tree sprite for map tile (x, y): stable per tile, always a green MPW tree."""
    h = hash2(x + 3, y + 11)
    if h < 0.06:
        return "mpw/trees/tree_big"
    return "mpw/trees/" + GREEN_TREES[int(hash2(x * 7 + 1, y * 13 + 5) * len(GREEN_TREES)) % len(GREEN_TREES)]


def _with_shadow(name, k=1):
    """Sprite with a translucent ground ellipse under its trunk, so trees sit on the lawn instead of floating."""
    key = (name, k)
    img = _shadowed.get(key)
    if img is None:
        base = spr(name, k)
        w, h = base.get_size()
        sh_h = max(8, h // 7)
        img = pygame.Surface((w, h + sh_h // 2), pygame.SRCALPHA)
        pygame.draw.ellipse(img, (14, 40, 14, 70), (w // 8, h - sh_h // 2, w * 3 // 4, sh_h))
        img.blit(base, (0, 0))
        _shadowed[key] = img
    return img


def make_prop(name, tx, ty, w_tiles=1, dy=0, k=PX, shadow=False):
    img = _with_shadow(name, k) if shadow else spr(name, k)
    x = tx * TILE + (w_tiles * TILE - img.get_width()) // 2
    bottom = (ty + 1) * TILE
    return Prop(img, x, bottom - img.get_height() + dy, bottom)


def build_props(rows, green_only=False):
    props = []
    h_, w_ = len(rows), len(rows[0])
    for y in range(h_):
        x = 0
        while x < w_:
            t = rows[y][x]
            if t == "T":
                props.append(make_prop(_tree_name(x, y, rows, green_only), x, y, dy=4, k=1.25, shadow=True))
            elif t == "u":                                            # green bush from Trees.png, halved to one tile wide
                props.append(make_prop(f"mpw/trees/bush_{int(hash2(x, y) * 2) % 2}", x, y, dy=2, k=0.5))
            elif t in PROP_SPRITE:
                props.append(make_prop(PROP_SPRITE[t], x, y, dy=2 if t != "L" else 3))
            elif t == "J":                                    # the lighthouse: one 2x2 prop from its top-left tile
                if _at(rows, x - 1, y) != "J" and _at(rows, x, y - 1) != "J":
                    img = spr("bld_lighthouse")
                    bottom = (y + 2) * TILE
                    props.append(Prop(img, x * TILE + TILE - img.get_width() // 2, bottom - img.get_height(), bottom))
            elif t == "O":
                props.append(make_prop(f"planter_{int(hash2(x, y) * 4) % 4}", x, y, dy=2))
            elif t == "k":
                props.append(make_prop("sea_pillar", x, y, dy=0))
            elif t == "Q":                                            # beach palms (two variants)
                props.append(make_prop(f"beach_palm_{int(hash2(x, y) * 2) % 2}", x, y, dy=4))
            elif t == "i":
                props.append(make_prop("beach_sprout", x, y, dy=0))
            elif t == "j":
                props.append(make_prop(f"beach_rock_{int(hash2(x, y) * 4) % 4}", x, y, dy=0))
            elif t == "M":
                x2 = x
                while x2 < w_ and rows[y][x2] == "M":
                    x2 += 1
                n = x2 - x
                props.append(make_prop(f"market_{(x // 5) % 2}", x, y, w_tiles=n, dy=2))
                x = x2
                continue
            x += 1
    return props


# ---------------------------------------------------------------------------------------------------- buildings
def draw_buildings(s, buildings, as_props=()):
    """Bottom-anchored, centred on the footprint. Soft contact shadows first, then the sprites. Returns rects + origins.
    Buildings whose id is in `as_props` are not baked: build_building_props() returns them as depth-sorted props instead."""
    rects, origins = {}, {}
    seen = {}
    for b in buildings:
        fx, fy, fw, fh = b.footprint
        pic = spr(b.sprite[:-4])
        bx = int(fx * TILE + (fw * TILE - pic.get_width()) // 2)
        by = int((fy + fh) * TILE - pic.get_height() + 2 * PX)
        sh = pygame.Surface((pic.get_width() + 14, 22), pygame.SRCALPHA)
        pygame.draw.ellipse(sh, (10, 30, 20, 70), sh.get_rect())
        s.blit(sh, (bx - 7 + 6, (fy + fh) * TILE - 12))
        if b.id not in as_props:
            s.blit(pic, (bx, by))
        rects[b.id] = pygame.Rect(bx, by, pic.get_width(), pic.get_height())
        origins[b.id] = (bx, by)
        seen[b.id] = pic
    return rects, origins


def building_props(buildings, ids, zones):
    """Walk-behind buildings as props sorted by the bottom of their footprint: anyone standing behind is drawn first (hidden by
    the facade), anyone in front is drawn on top.  `back_zone` lets the overworld fade the building while the player is behind it."""
    out = []
    for b in buildings:
        if b.id not in ids:
            continue
        fx, fy, fw, fh = b.footprint
        pic = spr(b.sprite[:-4])
        bx = int(fx * TILE + (fw * TILE - pic.get_width()) // 2)
        by = int((fy + fh) * TILE - pic.get_height() + 2 * PX)
        pr = Prop(pic, bx, by, int((fy + fh) * TILE))
        pr.back_zone = zones.get(b.id)
        out.append(pr)
    return out


# ---------------------------------------------------------------------------------------------------- pond
def pond_frames(rows, regions=None, jet_regions=None):
    """Animated water for each pond region (default: the town's).  With `jet_regions`, only those regions get the fountain
    jet (and no lily pads under it); every other region is plain water with lily pads."""
    frames = []
    for region in (wm.POND_REGIONS if regions is None else regions):
        px0, py0, pw, ph = region
        jet = jet_regions is None or region in jet_regions
        per = []
        for f in range(4):
            surf = pygame.Surface((pw * TILE, ph * TILE))
            for yy in range(ph):
                for xx in range(pw):
                    surf.blit(tile(f"pond_{(f + xx + yy) % 4}"), (xx * TILE, yy * TILE))
            if jet_regions is None or not jet:
                surf.blit(spr("lilypads"), (TILE * 2 + 8, TILE + 6))
                surf.blit(spr("lilypads"), (pw * TILE - TILE * 3, TILE * (ph - 2) + 4))
            per.append(surf)
        frames.append((region, per, jet))
    return frames


def pond_reeds(rows, regions=None):
    out = []
    for (px0, py0, pw, ph) in (wm.POND_REGIONS if regions is None else regions):
        for x in (px0, px0 + pw - 1):
            for y in (py0, py0 + ph - 1):
                out.append(make_prop(f"reeds_{(x + y) % 2}", x, y, dy=-4))
    return out


# ---------------------------------------------------------------------------------------------------- fx
_glow = {}


def _glow_surface(r, color):
    key = (r, color)
    g = _glow.get(key)
    if g is None:
        # drawn at quarter size, then smoothscaled up: a smooth radial falloff instead of ~46 banded rings
        q = max(2, r // 4)
        small = pygame.Surface((q * 2, q * 2), pygame.SRCALPHA)
        for i in range(q, 0, -1):
            a = int(48 * (1 - i / q) ** 1.6) + 2
            pygame.draw.circle(small, color + (a,), (q, q), i)
        g = pygame.transform.smoothscale(small, (r * 2, r * 2))
        _glow[key] = g
    return g


class Fx:
    def __init__(self, rows, buildings, rects, origins, ponds, lamps, smoke, studs=True, glows=()):
        self.rows, self.buildings, self.rects, self.origins = rows, buildings, rects, origins
        self.ponds, self.lamps, self.smoke = ponds, lamps, smoke
        self.glows = list(glows)                        # (x, y, color, radius): lava, crystals, lanterns, beacons
        self.studs = studs                                      # pulsing studs in the cobbles (town roads only)


def smoke_points(origins):
    pts = []
    chim = {"player-house": (40, 6), "cottage-toma": (13, 6), "cottage-reya": (40, 6), "cush": (71, 1)}
    for bid, (cx, cy) in chim.items():
        if bid in origins:
            ox, oy = origins[bid]
            pts.append((ox + cx * PX, oy + cy * PX))
    return pts


def lamp_points(rows):
    pts = []
    for y, row in enumerate(rows):
        for x, c in enumerate(row):
            if c == "L":
                pts.append((x * TILE + TILE // 2, (y + 1) * TILE - 33 * PX // 1 + 20))
            elif c == "k":
                pts.append((x * TILE + TILE // 2, (y + 1) * TILE - 20 * PX + 10))
    return pts


# glowing scenery letters: tile letter -> (color, radius px, point offsets in art px from the tile's bottom-centre)
GLOW_LETTERS = {"o": ((255, 150, 60), 60, (0, -8)),
                "C": ((120, 220, 255), 52, (0, -12)),
                "t": ((255, 205, 94), 46, (0, -20)),
                "J": ((255, 226, 122), 64, (0, -66))}


def glow_points(rows):
    pts = []
    for y, row in enumerate(rows):
        for x, c in enumerate(row):
            if c in GLOW_LETTERS:
                color, r, (ox, oy) = GLOW_LETTERS[c]
                pts.append((x * TILE + TILE // 2 + ox * PX, (y + 1) * TILE + oy * PX, color, r))
    return pts


def draw_beacon(surf, cam, t, fx):
    """Astrion lab beacon glow. Drawn after the depth-sorted props because the lab itself is a prop now (walk-behind building)."""
    if "lab" in fx.origins:
        ox, oy = fx.origins["lab"]
        on = 0.5 + 0.5 * math.sin(t * 4)
        bx, by = ox + 41 * PX - cam.x, oy + 2 * PX - cam.y
        g = _glow_surface(34, (255, 80, 80))
        g.set_alpha(int(60 + 190 * on))
        surf.blit(g, (bx - 34, by - 34))


_smoke_puffs = {}


def _smoke_puff(ph):
    """One pre-rendered smoke puff: `ph` is the puff's 0..1 life (it rises, grows and fades)."""
    i = min(15, int(ph * 16))
    p = _smoke_puffs.get(i)
    if p is None:
        f = i / 16.0
        r = int(5 + f * 8)
        p = pygame.Surface((r * 2, r * 2), pygame.SRCALPHA)
        pygame.draw.circle(p, (235, 238, 240, int(150 * (1 - f))), (r, r), r)
        _smoke_puffs[i] = p
    return p


_water = None


def _water_shimmer():
    """One cached translucent highlight band blitted over a water tile (subtle sea sparkle)."""
    global _water
    if _water is None:
        s = pygame.Surface((TILE, TILE), pygame.SRCALPHA)
        pygame.draw.ellipse(s, (230, 244, 252, 36), (7 * PX, 5 * PX, 10 * PX, 2 * PX))
        pygame.draw.ellipse(s, (230, 244, 252, 26), (3 * PX, 12 * PX, 7 * PX, 2 * PX))
        _water = s
    return _water


_tags = {}


def _name_tag(text_img):
    """Cached name-tag plate (rounded box + border + text); only the alpha changes per frame."""
    tag = _tags.get(text_img)
    if tag is None:
        w, h = text_img.get_width() + 18, 22
        tag = pygame.Surface((w, h), pygame.SRCALPHA)
        pygame.draw.rect(tag, (60, 40, 28, 235), tag.get_rect(), border_radius=5)
        pygame.draw.rect(tag, (230, 196, 120, 255), tag.get_rect().inflate(-4, -4), 1, border_radius=3)
        tag.blit(text_img, text_img.get_rect(center=(w // 2, h // 2)))
        _tags[text_img] = tag
    return tag


def draw_fx(surf, cam, t, fx, focus, font_render, rows):
    vw, vh = int(cam.view.x), int(cam.view.y)
    # pond
    for (region, per, has_jet) in fx.ponds:
        px0, py0, pw, ph = region
        frame = per[int(t * 2.2) % 4]
        surf.blit(frame, (px0 * TILE - cam.x, py0 * TILE - cam.y))
        if not has_jet:
            continue
        jet = spr(f"fountain_{int(t * 7) % 3}")
        cx = (px0 + pw / 2) * TILE - cam.x
        cy = (py0 + ph / 2) * TILE - cam.y + 22
        surf.blit(jet, (cx - jet.get_width() // 2, cy - jet.get_height() + 18))
    # glowing studs set into the cobbles (the old conduit lore, now a subtle pulse) + living water:
    # a slow highlight drifting over the open sea (the ponds already shimmer via their baked frames)
    c0, r0, cols, rws = cam.visible_tiles()
    phase = int(t * 1.6) % 5
    shimmer = _water_shimmer()
    for my in range(max(0, r0), min(len(rows), r0 + rws)):
        row = rows[my]
        for mx in range(max(0, c0), min(len(row), c0 + cols)):
            t_ = row[mx]
            if t_ == "W":
                if (mx * 7 + my * 11 + phase) % 5 == 0:
                    surf.blit(shimmer, (mx * TILE - cam.x, my * TILE - cam.y))
            elif fx.studs and t_ == "P" and (mx * 3 + my * 5) % 4 == 0:
                a = int(120 + 120 * math.sin(t * 2.4 + (mx + my) * 0.8))
                pygame.draw.rect(surf, (110, 235, 245), (mx * TILE - cam.x + 22, my * TILE - cam.y + 22, 4, 4))
                pygame.draw.rect(surf, (210, 255, 255), (mx * TILE - cam.x + 23, my * TILE - cam.y + 23, 2, 2))
    # lamp glow
    for (lx, ly) in fx.lamps:
        sx, sy = lx - cam.x, ly - cam.y
        if -80 < sx < vw + 80 and -80 < sy < vh + 80:
            g = _glow_surface(74, (255, 214, 120))
            g.set_alpha(int(190 + 40 * math.sin(t * 2.0 + lx * 0.01)))
            surf.blit(g, (sx - 74, sy - 74))
    # scenery glows (lava, moon crystals, tunnel lanterns, the lighthouse beacon)
    for (gx, gy, color, r) in getattr(fx, "glows", ()):
        sx, sy = gx - cam.x, gy - cam.y
        if -r - 20 < sx < vw + r + 20 and -r - 20 < sy < vh + r + 20:
            g = _glow_surface(r, color)
            g.set_alpha(int(150 + 60 * math.sin(t * 2.6 + gx * 0.013 + gy * 0.007)))
            surf.blit(g, (sx - r, sy - r))
    # chimney smoke (puffs are pre-rendered: one cached surface per 1/16 life step)
    for i, (sx0, sy0) in enumerate(fx.smoke):
        for k in range(4):
            ph = (t * 0.45 + i * 0.37 + k / 4) % 1.0
            x = sx0 + math.sin(ph * 5 + k) * 6 + ph * 14 - cam.x
            y = sy0 - ph * 70 - cam.y
            puff = _smoke_puff(ph)
            r = puff.get_width() // 2
            surf.blit(puff, (x - r, y - r))
    # name tags: fade in as the player gets close to a building (tag plates are cached per text)
    fx_, fy_ = focus
    for i, b in enumerate(fx.buildings):
        r = fx.rects[b.id]
        d = math.hypot(r.centerx - fx_, r.bottom - fy_)
        if d > 330:
            continue
        alpha = int(255 * max(0.0, min(1.0, (330 - d) / 110)))
        img = font_render(b.sign if b.kind != "house" else ("Home" if b.id == "player-house" else b.sign))
        tag = _name_tag(img)
        tag.set_alpha(alpha)
        cx = r.centerx - cam.x
        by = r.bottom - cam.y + 6
        surf.blit(tag, (cx - tag.get_width() // 2, by))
