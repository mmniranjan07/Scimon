"""Build the web-optimized Scimon sprite pack for the pygbag bundle (GitHub Pages).

The raw art in assets/scimon is ~81 MB of ~500 px RGBA PNGs -- that is what the browser
build used to download in full before the title screen appeared.  In-game, battle sprites
are capped at 300 px on screen (battle_sizing.MAX_ENEMY / MAX_PLAYER), dex previews at
~210 px and menu icons at ~96 px, so the web bundle only needs 320 px art.  This tool
rewrites every sprite:

1. downscales to `--max-side` px (premultiplied alpha, so edges stay clean -- the same
   trick tools/import_scimon_collections.py uses),
2. quantizes to `--colors` palette entries with alpha (PNG8 + tRNS; pygame loads it as
   a palettized surface and converts_alpha() restores per-pixel alpha),
3. writes the result over the input (or to --out), reporting the size delta.

battle_sizing stays correct: its BODY_PROBE radius is clamped to 2..9 px, which any art
>= 200 px already saturates, and every measurement is relative to the art's bounds, so a
uniform downscale scales the measured boxes proportionally.

Run in CI right after staging (see .github/workflows/pages.yml); never run it on the
repository's own assets/scimon -- the original art is the source of truth:

    python tools/build_web_sprites.py --src stage/assets/scimon      # in place
    python tools/build_web_sprites.py --src assets/scimon --out DIR  # to a new folder

Needs pillow (requirements-dev.txt).
"""
import argparse
import os

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# never touched: tool artifacts that the game does not load (and must not ship in the bundle)
SKIP = ("_contact_sheet.png",)


def premultiplied_downscale(im, max_side):
    """LANCZOS downscale with premultiplied alpha: no halo on the keyed-out edges."""
    w, h = im.size
    scale = min(1.0, max_side / max(w, h))
    if scale >= 1.0:
        return im
    arr = np.asarray(im.convert("RGBA"), dtype=np.float32)
    alpha = arr[..., 3:4] / 255.0
    prem = np.dstack([arr[..., :3] * alpha, arr[..., 3]]).astype(np.uint8)
    nw, nh = max(1, round(w * scale)), max(1, round(h * scale))
    small = np.asarray(Image.fromarray(prem, "RGBA").resize((nw, nh), Image.LANCZOS), dtype=np.float32)
    a = small[..., 3:4]
    with np.errstate(divide="ignore", invalid="ignore"):
        rgb = np.where(a > 0, small[..., :3] * 255.0 / np.maximum(a, 1.0), 0.0)
    out = np.dstack([np.clip(rgb, 0, 255), a]).astype(np.uint8)
    return Image.fromarray(out, "RGBA")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--src", default=os.path.join(ROOT, "assets", "scimon"),
                    help="sprite folder to optimize (default: assets/scimon)")
    ap.add_argument("--out", default=None,
                    help="write to this folder instead of optimizing --src in place")
    ap.add_argument("--max-side", type=int, default=320,
                    help="largest allowed side in px (default: 320)")
    ap.add_argument("--colors", type=int, default=255,
                    help="palette entries (default: 255)")
    args = ap.parse_args()

    out_dir = args.out or args.src
    if args.out:
        os.makedirs(out_dir, exist_ok=True)

    names = sorted(n for n in os.listdir(args.src)
                   if n.lower().endswith(".png") and n not in SKIP)
    before = after = 0
    for i, name in enumerate(names, 1):
        src = os.path.join(args.src, name)
        dst = os.path.join(out_dir, name)
        b = os.path.getsize(src)
        im = Image.open(src)
        if getattr(im, "n_frames", 1) > 1:            # animated sheet: copy as-is
            if os.path.abspath(src) != os.path.abspath(dst):
                im.save(dst)
            a = os.path.getsize(dst)
        else:
            small = premultiplied_downscale(im, args.max_side)
            quant = small.convert("RGBA").quantize(colors=args.colors, method=Image.FASTOCTREE)
            quant.save(dst, "PNG", optimize=True)
            a = os.path.getsize(dst)
        before += b
        after += a
        if i % 50 == 0 or i == len(names):
            print(f"  {i}/{len(names)}  {after / 1e6:6.2f} MB (was {before / 1e6:6.2f} MB)")

    print(f"optimized {len(names)} sprites: {before / 1e6:.1f} MB -> {after / 1e6:.1f} MB "
          f"({(1 - after / max(before, 1)) * 100:.0f}% smaller), max side {args.max_side}px, "
          f"{args.colors} colours -> {out_dir}")


if __name__ == "__main__":
    main()
