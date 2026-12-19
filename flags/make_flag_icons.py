#!/usr/bin/env python3
"""
Builds one country-code app's launcher icons in the same style as the other folders here:
the country's flag (flag-icons 7.5.0, 1x1 SVG) as the adaptive background, and the dialling code
as the foreground — white DejaVu Sans Condensed Bold digits with a dark outline over a soft dark
glow, so the code stays readable on any flag.

    python3 make_flag_icons.py <code> <flag.svg> [out-dir]      e.g.  make_flag_icons.py 49 de.svg

The flag SVG comes from the flag-icons npm package (npm pack flag-icons@7.5.0, then
package/flags/1x1/<iso>.svg). Needs rsvg-convert, Pillow, numpy and scipy.

The text size and the glow were measured from the folders made on 2026-10-14 (the generator then
was not kept): 1–2 digits at 114.5 px on the 432 px canvas, 3 digits at 94.5 px; the glow is a
blurred ellipse (sigma 26 px) whose radii follow the digit count. Writing 44 or 972 again with
this script reproduces those folders to within a few levels per pixel.
"""
import os
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf"
DENSITIES = {"mdpi": 1, "hdpi": 1.5, "xhdpi": 2, "xxhdpi": 3, "xxxhdpi": 4}
CANVAS = 432          # adaptive layers at xxxhdpi (108 dp)
MASTER = 4            # drawn at 4x and scaled down
# per digit count: font size, glow radii x/y, glow peak alpha (all at the 432 px canvas)
PROFILES = {
    1: dict(size=115.0, rx=60, ry=84, peak=155.0),
    2: dict(size=114.5, rx=114, ry=84, peak=161.0),
    3: dict(size=94.5, rx=138, ry=72, peak=166.5),
}
GLOW_SIGMA = 26
STROKE = 7 / 114.5    # dark outline around the digits, as a share of the font size
OUTLINE = (20, 20, 20, 235)


def render_svg(svg, size):
    with tempfile.TemporaryDirectory() as tmp:
        out = os.path.join(tmp, "flag.png")
        subprocess.run(["rsvg-convert", "-w", str(size), "-h", str(size), "-o", out, svg], check=True)
        return Image.open(out).convert("RGBA")


def foreground(code):
    p = PROFILES[min(3, len(code))]
    s = CANVAS * MASTER
    k = MASTER
    # the digits, centred on their ink
    font = ImageFont.truetype(FONT, p["size"] * k)
    probe = Image.new("L", (s, s), 0)
    ImageDraw.Draw(probe).text((0, 0), code, font=font, fill=255)
    x0, y0, x1, y1 = probe.getbbox()
    ox = (s - (x1 - x0)) / 2 - x0
    oy = (s - (y1 - y0)) / 2 - y0
    text = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(text).text((ox, oy), code, font=font, fill=(255, 255, 255, 255),
                              stroke_width=round(STROKE * p["size"] * k), stroke_fill=OUTLINE)
    # the glow: a blurred dark ellipse behind them (smooth, so worked out at 432 and scaled up)
    yy, xx = np.mgrid[0:CANVAS, 0:CANVAS]
    c = (CANVAS - 1) / 2
    ellipse = ((((xx - c) / p["rx"]) ** 2 + ((yy - c) / p["ry"]) ** 2) <= 1).astype(np.float32)
    glow = np.clip(ndimage.gaussian_filter(ellipse, GLOW_SIGMA) * p["peak"], 0, 255).astype(np.uint8)
    alpha = Image.fromarray(glow, "L").resize((s, s), Image.BICUBIC)
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.putalpha(alpha)
    out.alpha_composite(text)
    return out


def circle_mask(size):
    big = Image.new("L", (size * 4, size * 4), 0)
    ImageDraw.Draw(big).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
    return big.resize((size, size), Image.LANCZOS)


def main():
    code, svg = sys.argv[1], sys.argv[2]
    out = sys.argv[3] if len(sys.argv) > 3 else os.path.join(os.path.dirname(os.path.abspath(__file__)), code)
    os.makedirs(out, exist_ok=True)
    fg_master = foreground(code)
    # legacy icons: the whole flag, with the digits from the middle 72 dp of the 108 dp foreground
    m = CANVAS * MASTER
    fg_crop = fg_master.crop((m // 6, m // 6, m - m // 6, m - m // 6))
    crop = render_svg(svg, fg_crop.width)
    crop.alpha_composite(fg_crop)
    for name, scale in DENSITIES.items():
        layer = int(108 * scale)
        legacy = int(48 * scale)
        render_svg(svg, layer).save(os.path.join(out, f"background-{name}.png"))
        fg_master.resize((layer, layer), Image.LANCZOS).save(os.path.join(out, f"foreground-{name}.png"))
        square = crop.resize((legacy, legacy), Image.LANCZOS)
        square.save(os.path.join(out, f"launcher-{name}.png"))
        rnd = square.copy()
        rnd.putalpha(circle_mask(legacy))
        rnd.save(os.path.join(out, f"launcher_round-{name}.png"))
        rnd.save(os.path.join(out, f"dr-{name}.webp"), "WEBP", lossless=True)
    # a look at it on a dark background
    preview = Image.new("RGB", (1476, 384), (32, 34, 38))
    circle = crop.resize((320, 320), Image.LANCZOS)
    circle.putalpha(circle_mask(320))
    for x in (120, 578, 1036):
        preview.paste(circle, (x, 32), circle)
    preview.save(os.path.join(out, "preview.png"))
    print(f"{code}: icons written to {out}")


if __name__ == "__main__":
    main()
