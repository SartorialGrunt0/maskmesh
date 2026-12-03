#!/usr/bin/env python3
"""Render the MaskMesh logo as SVG.

The mark is the product itself, drawn the same way the README
figure is: a bed, a 5x5 lattice, one object silhouette, and the
cells that get probed (solid) vs. the margin ring (outlined) vs.
the empty cells (hollow). Palette matches scripts/make_readme_figure.py.

Writes docs/assets/logo-mark.svg (square icon) and docs/assets/logo.svg
(icon + "MaskMesh" wordmark).
Usage: python scripts/make_logo.py [out-dir]
"""
import math
import os
import sys

# Same palette and geometry language as make_readme_figure.py.
INK = "#0f172a"
SLATE = "#475569"
GRID = "#94a3b8"
PANEL = "#f8fafc"
GREEN = "#059669"
PALE = "#a7f3d0"

BED = 512.0            # icon viewBox
BED_INSET = 64.0       # bed frame position
FRAME_W = 12.0         # frame stroke
GRID_N = 5
GRID_STEP = 64.0       # 5 dots, centered: 128..384
R = 88.0               # object radius (12-gon, like the figure's parts)
MARGIN = 25.0          # shipped auto margin: min(0.5*64, 25)

FONT = "Inter, Helvetica, Arial, sans-serif"


def hex_points(cx, cy, r, sides=12, rot=15.0):
    """A 12-gon reads as a rounded part (the figure uses 12/16-gons)."""
    out = []
    for k in range(sides):
        a = math.radians(rot + 360.0 * k / sides)
        out.append((round(cx + r * math.cos(a), 1),
                    round(cy + r * math.sin(a), 1)))
    return out


def inside(hexagon, margin, x, y):
    """Conservative point-in-polygon (all 12 edge cross products)."""
    for i in range(len(hexagon)):
        x1, y1 = hexagon[i]
        x2, y2 = hexagon[(i + 1) % len(hexagon)]
        if (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) < 0:
            return "outside"
    d = math.hypot(x - 256.0, y - 256.0)
    return "inside" if d <= R else ("ring" if d <= R + MARGIN else "outside")


def mark(svg, ox, oy, scale=1.0):
    """Emit the square mark translated to (ox, oy) in a 512x512 box."""
    b = ox + BED_INSET * scale
    side = (BED - 2 * BED_INSET) * scale
    rx = 32.0 * scale
    svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f" '
               'fill="%s" stroke="%s" stroke-width="%.1f"/>'
               % (b, b, side, side, rx, PANEL, INK, FRAME_W * scale))
    pts = " ".join("%.1f,%.1f" % (ox + 256.0 + (x - 256.0) * scale,
                                 oy + 256.0 + (y - 256.0) * scale)
                   for x, y in hex_points(256, 256, R))
    svg.append('<polygon points="%s" fill="%s" fill-opacity="0.07" '
               'stroke="%s" stroke-width="%.1f"/>'
               % (pts, INK, INK, 1.5 * scale))

    for r in range(GRID_N):
        for c in range(GRID_N):
            gx = 256.0 - (GRID_N - 1) * GRID_STEP / 2 + c * GRID_STEP
            gy = 256.0 - (GRID_N - 1) * GRID_STEP / 2 + r * GRID_STEP
            state = inside(hex_points(256, 256, R), MARGIN, gx, gy)
            cx, cy = ox + gx, oy + gy
            if state == "inside":
                svg.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s"/>'
                           % (cx, cy, 17 * scale, GREEN))
            elif state == "ring":
                svg.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="%s" '
                           'stroke="%s" stroke-width="%.1f"/>'
                           % (cx, cy, 17 * scale, PALE, GREEN, 2.0 * scale))
            else:
                svg.append('<circle cx="%.1f" cy="%.1f" r="%.1f" fill="none" '
                           'stroke="%s" stroke-width="%.1f"/>'
                           % (cx, cy, 10 * scale, GRID, 2.5 * scale))


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "docs", "assets")
    os.makedirs(outdir, exist_ok=True)

    # 1) square icon
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" '
           'width="512" height="512" font-family="%s" role="img">' % FONT,
           '<title>MaskMesh: a bed mesh that probes only the cells covering '
           'the object silhouette, with the margin ring and the empty '
           'bed left unprobed.</title>',
           '<rect width="512" height="512" fill="#ffffff"/>']
    mark(svg, 0.0, 0.0)
    svg.append('</svg>')
    mark_path = os.path.join(outdir, "logo-mark.svg")
    with open(mark_path, "w") as fh:
        fh.write("\n".join(svg))

    # 2) horizontal lockup: icon (0.62x) + wordmark
    W, H = 1216, 512
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
           'width="%d" height="%d" font-family="%s" role="img">'
           % (W, H, W, H, FONT),
           '<title>MaskMesh logo.</title>',
           '<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H)]
    mark(svg, 0.0, 0.0, scale=0.62)
    # wordmark: baseline centered on the icon (icon center y=256)
    svg.append('<text x="352" y="256" font-size="118" font-weight="650" '
               'fill="%s" dominant-baseline="middle" '
               'letter-spacing="-2">Mask<tspan fill="%s">Mesh</tspan></text>'
               % (INK, GREEN))
    svg.append('</svg>')
    logo_path = os.path.join(outdir, "logo.svg")
    with open(logo_path, "w") as fh:
        fh.write("\n".join(svg))

    print("wrote", mark_path)
    print("wrote", logo_path)


if __name__ == "__main__":
    main()
