#!/usr/bin/env python3
"""Render the MaskMesh logo as SVG.

The mark is the product itself, drawn the same way the README
figure is: a bed, a 5x5 lattice, one object silhouette, and the
cells that get probed (solid) vs. the margin ring (outlined) vs.
the empty cells (hollow). Palette matches scripts/make_readme_figure.py.

The wordmark is converted to outlines at generation time, so the
lockup renders identically everywhere and its alignment cannot
drift with font fallback.

Writes docs/assets/logo-mark.svg (square icon) and docs/assets/logo.svg
(icon + "MaskMesh" wordmark). Both are plain SVG; end users never
need fontTools.
Usage: python scripts/make_logo.py [out-dir]
"""
import math
import os
import sys

# Same palette and geometry language as make_readme_figure.py.
INK = "#0f172a"
GRID = "#94a3b8"
PANEL = "#f8fafc"
GREEN = "#059669"
PALE = "#a7f3d0"

BED = 512.0            # icon design space
BED_INSET = 64.0       # bed frame position
FRAME_W = 12.0         # frame stroke
GRID_N = 5
GRID_STEP = 64.0       # 5 dots, centered: 128..384
R = 88.0               # object radius (12-gon, like the figure's parts)
MARGIN = 25.0          # shipped auto margin: min(0.5*64, 25)

FONT_CANDIDATES = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
]


def hex_points(cx, cy, r, sides=12, rot=15.0):
    """A 12-gon reads as a rounded part (the figure uses 12/16-gons)."""
    out = []
    for k in range(sides):
        a = math.radians(rot + 360.0 * k / sides)
        out.append((round(cx + r * math.cos(a), 1),
                    round(cy + r * math.sin(a), 1)))
    return out


def cell_state(x, y):
    """inside | ring | outside for a lattice point in icon design space."""
    poly = hex_points(256.0, 256.0, R)
    for i in range(len(poly)):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % len(poly)]
        if (x2 - x1) * (y - y1) - (y2 - y1) * (x - x1) < 0:
            d = math.hypot(x - 256.0, y - 256.0)
            return "ring" if d <= R + MARGIN else "outside"
    return "inside"


def emit_mark(svg, tx, ty, scale):
    """The square mark, in its 512 design box, transformed as one group."""
    svg.append('<g transform="translate(%.2f,%.2f) scale(%.4f)">'
               % (tx, ty, scale))
    svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="32" '
               'fill="%s" stroke="%s" stroke-width="%.1f"/>'
               % (BED_INSET, BED_INSET, BED - 2 * BED_INSET,
                  BED - 2 * BED_INSET, PANEL, INK, FRAME_W))
    pts = " ".join("%.1f,%.1f" % p for p in hex_points(256.0, 256.0, R))
    svg.append('<polygon points="%s" fill="%s" fill-opacity="0.07" '
               'stroke="%s" stroke-width="1.5"/>' % (pts, INK, INK))
    for r in range(GRID_N):
        for c in range(GRID_N):
            gx = 256.0 - (GRID_N - 1) * GRID_STEP / 2.0 + c * GRID_STEP
            gy = 256.0 - (GRID_N - 1) * GRID_STEP / 2.0 + r * GRID_STEP
            state = cell_state(gx, gy)
            if state == "inside":
                svg.append('<circle cx="%.1f" cy="%.1f" r="17" fill="%s"/>'
                           % (gx, gy, GREEN))
            elif state == "ring":
                svg.append('<circle cx="%.1f" cy="%.1f" r="17" fill="%s" '
                           'stroke="%s" stroke-width="2"/>'
                           % (gx, gy, PALE, GREEN))
            else:
                svg.append('<circle cx="%.1f" cy="%.1f" r="10" fill="none" '
                           'stroke="%s" stroke-width="2.5"/>' % (gx, gy, GRID))
    svg.append('</g>')


def find_font():
    for path in FONT_CANDIDATES:
        if os.path.exists(path):
            return path
    raise SystemExit("no usable TTF found; tried: %s"
                     % ", ".join(FONT_CANDIDATES))


def text_layout(text, size, font_path):
    """Outline `text` at `size`, baseline at y=0, SVG y-down.

    Returns (glyphs, bbox, scale):
      glyphs: [(d, pen_x_font_units)] consecutive along the baseline
      bbox:   ink bounds (x_min, y_min, x_max, y_max) in SVG units
      scale:  size / unitsPerEm, to be applied to the glyph group
    """
    from fontTools.ttLib import TTFont
    from fontTools.pens.svgPathPen import SVGPathPen
    from fontTools.pens.boundsPen import BoundsPen

    font = TTFont(font_path)
    upm = font["head"].unitsPerEm
    scale = size / float(upm)
    cmap = font.getBestCmap()
    glyphset = font.getGlyphSet()
    hmtx = font["hmtx"]

    glyphs = []
    pen_x = 0.0            # font units
    x_min, y_min = float("inf"), float("inf")
    x_max, y_max = float("-inf"), float("-inf")
    for ch in text:
        gname = cmap[ord(ch)]
        pen = SVGPathPen(glyphset)
        glyphset[gname].draw(pen)
        glyphs.append((pen.getCommands(), pen_x))
        bpen = BoundsPen(glyphset)
        glyphset[gname].draw(bpen)
        if bpen.bounds is not None:
            bx0, by0, bx1, by1 = bpen.bounds
            x_min = min(x_min, (pen_x + bx0) * scale)
            x_max = max(x_max, (pen_x + bx1) * scale)
            # font y-up -> SVG y-down
            y_min = min(y_min, -by1 * scale)
            y_max = max(y_max, -by0 * scale)
        pen_x += hmtx[gname][0]
    return glyphs, (x_min, y_min, x_max, y_max), scale


def main():
    outdir = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "docs", "assets")
    os.makedirs(outdir, exist_ok=True)

    # 1) square icon
    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512" '
           'width="512" height="512" role="img">',
           '<title>MaskMesh: a bed mesh that probes only the cells covering '
           'the object silhouette, with the margin ring and the empty '
           'bed left unprobed.</title>',
           '<rect width="512" height="512" fill="#ffffff"/>']
    emit_mark(svg, 0.0, 0.0, 1.0)
    svg.append('</svg>')
    mark_path = os.path.join(outdir, "logo-mark.svg")
    with open(mark_path, "w") as fh:
        fh.write("\n".join(svg))

    # 2) horizontal lockup: icon + outline wordmark
    font_path = find_font()
    icon_scale = 0.72
    icon_side = (BED - 2 * BED_INSET) * icon_scale      # frame side, canvas px
    half_stroke = FRAME_W * icon_scale / 2.0            # outer ink offset
    H = 512.0
    GAP = 56.0                                          # equal outer margins
    frame_left = GAP + half_stroke
    frame_top = (H - icon_side) / 2.0
    frame_right = frame_left + icon_side

    WORD, SPLIT = "MaskMesh", 4                          # Mask | Mesh
    SIZE = 120.0
    glyphs, (bx0, by0, bx1, by1), fscale = text_layout(WORD, SIZE, font_path)
    dx = (frame_right + half_stroke + GAP) - bx0        # left ink edge
    # Vertical: centre the wordmark's ink centroid, not its bounding box.
    # Cap-centred text reads low ("MaskMesh" is x-height-heavy); a 0.05 em
    # lift puts the perceived mass on the icon's centre line.
    dy = H / 2.0 - (by0 + by1) / 2.0 - 0.05 * SIZE
    W = dx + bx1 + GAP

    def glyph_run(lo, hi):
        return "".join('<path transform="translate(%.1f,0)" d="%s"/>'
                       % (pen_x, d) for d, pen_x in glyphs[lo:hi])

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" '
           'viewBox="0 0 %.1f %.1f" width="%.1f" height="%.1f" role="img">'
           % (W, H, W, H),
           '<title>MaskMesh logo.</title>',
           '<rect width="%.1f" height="%.1f" fill="#ffffff"/>' % (W, H)]
    emit_mark(svg, frame_left - BED_INSET * icon_scale,
              frame_top - BED_INSET * icon_scale, icon_scale)
    svg.append('<g transform="translate(%.2f,%.2f) scale(%.6f,%.6f)">'
               % (dx, dy, fscale, -fscale))
    svg.append('<g fill="%s">%s</g>' % (INK, glyph_run(0, SPLIT)))
    svg.append('<g fill="%s">%s</g>' % (GREEN, glyph_run(SPLIT, len(glyphs))))
    svg.append('</g>')
    svg.append('</svg>')
    logo_path = os.path.join(outdir, "logo.svg")
    with open(logo_path, "w") as fh:
        fh.write("\n".join(svg))

    print("wrote", mark_path)
    print("wrote", logo_path)
    print("lockup: %.0fx%.0f, wordmark ink %.1f wide"
          % (W, H, (bx1 - bx0)))


if __name__ == "__main__":
    main()
