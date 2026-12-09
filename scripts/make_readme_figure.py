#!/usr/bin/env python3
"""Render the README comparison figure from the real masking code.

Not decorative: the left panel is what stock ADAPTIVE=1 probes (a
re-latticed grid over the union bounding box of the objects), the right
panel is MaskMesh membership computed by mask_geometry with the shipped
auto margin (min(mask_margin_factor * adapted spacing, mask_margin_cap)).
Both panels use the SAME lattice, so the dot counts are the honest
comparison, not a sketch.

Writes docs/assets/stock-adaptive-vs-maskmesh.svg.
Usage: python scripts/make_readme_figure.py [out.svg]
"""
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import mask_geometry as mg  # noqa: E402

# A Trident-sized bed with a stock 7x7 mesh — the local reference
# config (mesh_min 5,5 / mesh_max 345,345 / 7x7).
MESH_MIN, MESH_MAX, MESH_SIZE = (5.0, 5.0), (345.0, 345.0), (7, 7)
FACTOR, CAP = 0.5, 25.0  # shipped mask_margin_factor / mask_margin_cap

BED = 350.0
SCALE = 1.05
PANEL = int(BED * SCALE)
GAP, MARGIN_L, HEADER, FOOTER = 56, 24, 64, 40
W = 2 * MARGIN_L + 2 * PANEL + GAP
H = HEADER + PANEL + FOOTER


def grid_coords(mesh_min, mesh_max, n):
    lo, hi = mesh_min, mesh_max
    step = (hi - lo) / (n - 1)
    return [lo + i * step for i in range(n)], step


GX, DX = grid_coords(MESH_MIN[0], MESH_MAX[0], MESH_SIZE[0])
GY, DY = grid_coords(MESH_MIN[1], MESH_MAX[1], MESH_SIZE[1])


def ring(cx, cy, r, sides, rot=0.0):
    return [[round(cx + r * math.cos(a), 2),
             round(cy + r * math.sin(a), 2)]
            for a in (rot + 2 * math.pi * k / sides for k in range(sides))]


# Two parts laid out like the real corpus: a small part tucked in a
# corner plus a larger one mid-bed. Their union bbox spans most of the
# bed — exactly the case where stock adaptive spends the calibration on
# empty bed.
OBJECTS = [ring(70.0, 70.0, 45.0, 12), ring(200.0, 190.0, 70.0, 16, rot=0.2)]


def stock_adaptive_points():
    """bed_mesh.set_adaptive_mesh -> _generate_area_mesh: bbox of the
    objects (clamped to the mesh area), re-latticed at the configured
    spacing."""
    pts = [(x, y) for poly in OBJECTS for x, y in poly]
    lo_x = max(MESH_MIN[0], min(p[0] for p in pts))
    hi_x = min(MESH_MAX[0], max(p[0] for p in pts))
    lo_y = max(MESH_MIN[1], min(p[1] for p in pts))
    hi_y = min(MESH_MAX[1], max(p[1] for p in pts))
    xs = [lo_x + i * DX for i in range(int((hi_x - lo_x) / DX) + 1)]
    ys = [lo_y + j * DY for j in range(int((hi_y - lo_y) / DY) + 1)]
    return [(x, y) for x in xs for y in ys], (lo_x, lo_y, hi_x, hi_y)


def maskmesh_points():
    margin = mg.derive_margin(GX, GY, FACTOR, CAP)
    inside = mg.build_membership(GX, GY, OBJECTS, 0.0)
    kept = mg.build_membership(GX, GY, OBJECTS, margin)
    forced = mg.ensure_min_coverage(kept, GX, GY, OBJECTS, margin)
    return inside, kept, margin, forced


def px(x, y, ox, oy):
    return ox + x * SCALE, oy + (BED - y) * SCALE


def poly_pts(poly, ox, oy):
    return " ".join("%.1f,%.1f" % px(x, y, ox, oy) for x, y in poly)


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "docs", "assets", "stock-adaptive-vs-maskmesh.svg")
    os.makedirs(os.path.dirname(out), exist_ok=True)

    stock, bbox = stock_adaptive_points()
    inside, kept, margin, forced = maskmesh_points()
    kept_pts = [(GX[c], GY[r]) for r in range(len(GY)) for c in range(len(GX))
                if kept[r][c]]
    inside_pts = [(GX[c], GY[r]) for r in range(len(GY)) for c in range(len(GX))
                  if inside[r][c]]

    svg = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" '
           'width="%d" height="%d" font-family="Inter, Helvetica, Arial, '
           'sans-serif" role="img">'
           % (W, H, W, H),
           '<title>Stock adaptive bed meshing probes the bounding box of the '
           'objects; MaskMesh probes only the lattice cells covering the '
           'object silhouettes, on the same lattice.</title>',
           '<rect width="%d" height="%d" fill="#ffffff"/>' % (W, H),
           '<text x="%d" y="24" font-size="15" font-weight="600" '
           'fill="#0f172a">Same bed, same 7x7 lattice, two ways to pick '
           'where to probe</text>' % MARGIN_L]

    panels = [
        (MARGIN_L,
         "stock  BED_MESH_CALIBRATE ADAPTIVE=1",
         "%d probes — the whole bounding box" % len(stock)),
        (MARGIN_L + PANEL + GAP,
         "MaskMesh  (adaptive, masked)",
         "%d probes — the silhouettes + %.0f mm margin" % (len(kept_pts), margin)),
    ]

    for ox, title, sub in panels:
        oy = HEADER
        svg.append('<text x="%d" y="%d" font-size="13" font-weight="600" '
                   'fill="#0f172a" xml:space="preserve">%s</text>'
                   % (ox, oy - 22, title))
        svg.append('<text x="%d" y="%d" font-size="11" fill="#475569">%s'
                   '</text>' % (ox, oy - 7, sub))
        svg.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#f8fafc" '
                   'stroke="#94a3b8" stroke-width="1.5"/>'
                   % (ox, oy, PANEL, PANEL))
        for x in GX:
            cx, _ = px(x, 0, ox, oy)
            svg.append('<line x1="%.1f" y1="%d" x2="%.1f" y2="%d" '
                       'stroke="#e2e8f0" stroke-width="1"/>'
                       % (cx, oy, cx, oy + PANEL))
        for y in GY:
            _, cy = px(0, y, ox, oy)
            svg.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" '
                       'stroke="#e2e8f0" stroke-width="1"/>'
                       % (ox, cy, ox + PANEL, cy))
        for poly in OBJECTS:
            svg.append('<polygon points="%s" fill="#0f172a" fill-opacity="0.06" '
                       'stroke="#0f172a" stroke-width="1.5"/>'
                       % poly_pts(poly, ox, oy))

    # left: bbox + every re-latticed probe
    lo_x, lo_y, hi_x, hi_y = bbox
    x1, y1 = px(lo_x, hi_y, MARGIN_L, HEADER)
    x2, y2 = px(hi_x, lo_y, MARGIN_L, HEADER)
    svg.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" fill="#dc2626" '
               'fill-opacity="0.07" stroke="#dc2626" stroke-width="1.5" '
               'stroke-dasharray="6 4"/>'
               % (x1, y1, x2 - x1, y2 - y1))
    for x, y in stock:
        cx, cy = px(x, y, MARGIN_L, HEADER)
        svg.append('<circle cx="%.1f" cy="%.1f" r="4.2" fill="#dc2626"/>'
                   % (cx, cy))

    # right: silhouette cells solid, margin-ring cells outlined, the rest
    # hollow (their Z is reconstructed downstream, never probed)
    ox = MARGIN_L + PANEL + GAP
    inside_set = {(round(x, 4), round(y, 4)) for x, y in inside_pts}
    for x, y in kept_pts:
        cx, cy = px(x, y, ox, HEADER)
        if (round(x, 4), round(y, 4)) in inside_set:
            svg.append('<circle cx="%.1f" cy="%.1f" r="4.2" fill="#059669"/>'
                       % (cx, cy))
        else:
            svg.append('<circle cx="%.1f" cy="%.1f" r="4.2" fill="#a7f3d0" '
                       'stroke="#059669" stroke-width="1.5"/>' % (cx, cy))
    kept_set = {(round(x, 4), round(y, 4)) for x, y in kept_pts}
    for x in GX:
        for y in GY:
            if (round(x, 4), round(y, 4)) not in kept_set:
                cx, cy = px(x, y, ox, HEADER)
                svg.append('<circle cx="%.1f" cy="%.1f" r="3" fill="none" '
                           'stroke="#94a3b8" stroke-width="1.2"/>' % (cx, cy))

    # Two footer lines: one line carrying all three facts rendered ~40 px
    # past the viewBox right edge (cairosvg proof: ink at 837.8/838),
    # clipping "stock bed_mesh" off the canvas. Same words, rebalanced.
    svg.append('<g font-size="11" fill="#475569">'
               '<text x="%d" y="%d">solid green = inside a silhouette · pale '
               'green = added by the margin · hollow = not probed'
               '</text>' % (MARGIN_L, H - 22)
               + '<text x="%d" y="%d">red dashed = the adaptive bounding box · '
               'unprobed heights are reconstructed from the probed cells and '
               'handed to stock bed_mesh</text></g>' % (MARGIN_L, H - 8))
    svg.append('</svg>')

    with open(out, "w") as fh:
        fh.write("\n".join(svg))
    print("stock adaptive: %d probes (bbox %.1f,%.1f-%.1f,%.1f)"
          % (len(stock), *bbox))
    print("MaskMesh: %d probes (margin %.2f auto, %d min-coverage cell(s))"
          % (len(kept_pts), margin, len(forced)))
    print("wrote", out)


if __name__ == "__main__":
    main()
