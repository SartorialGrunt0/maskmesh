#!/usr/bin/env python3
"""Static corpus report: cells probed by stock-adaptive vs MaskMesh for
a set of (synthetic or real) gcode files. Reuses mask_geometry, so
predictions use the EXACT membership code that ships."""
import json
import math
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 2)[0])
from first_layer import (FirstLayerError, island_bboxes,  # noqa: E402
                         islands, parse_first_layer, rasterize)
from mask_geometry import (build_membership, derive_margin,  # noqa: E402
                         dist_to_polygons, ensure_min_coverage,
                         plan_probe_path, point_in_polygon)
from mask_geometry import _seg_dist  # noqa: E402  (segment-point distance)

# Real OrcaSlicer inserts CENTER=x,y (and may insert other attrs) between
# NAME and POLYGON; the synthetic corpus writes them adjacent. `.*?` covers
# both. Without this the report died on min() of an empty sequence for any
# real file; the explicit zero-object refusal below names the cause.
DEFINE_RE = re.compile(
    r"EXCLUDE_OBJECT_DEFINE\s+NAME=(\S+)\s+.*?POLYGON=(\[\[.*?\]\])")


def objects_from_gcode(path):
    objs = []
    with open(path) as f:
        for line in f:
            m = DEFINE_RE.search(line)
            if m:
                objs.append((m.group(1), json.loads(m.group(2))))
    return objs


def stock_adaptive(objects_xy, mesh_min, mesh_max, count, margin=0.0):
    """Mirror bed_mesh.py set_adaptive_mesh bounds/counts exactly."""
    xs = [p[0] for poly in objects_xy for p in poly]
    ys = [p[1] for poly in objects_xy for p in poly]
    amin = [max(min(xs) - margin, mesh_min[0]), max(min(ys) - margin, mesh_min[1])]
    amax = [min(max(xs) + margin, mesh_max[0]), min(max(ys) + margin, mesh_max[1])]
    ratio = ((amax[0] - amin[0]) / (mesh_max[0] - mesh_min[0]),
             (amax[1] - amin[1]) / (mesh_max[1] - mesh_min[1]))
    cx = math.ceil(count[0] * ratio[0])
    cy = math.ceil(count[1] * ratio[1])
    mn = 4 if (max(cx, cy) > 6 and min(cx, cy) < 4) else 3
    return amin, amax, (max(mn, cx), max(mn, cy))


def lattice(amin, amax, cnt):
    gx = [amin[0] + i * (amax[0] - amin[0]) / (cnt[0] - 1) for i in range(cnt[0])]
    gy = [amin[1] + j * (amax[1] - amin[1]) / (cnt[1] - 1) for j in range(cnt[1])]
    return gx, gy


def derived_masks(gx, gy, segs, polys, margin):
    """Phase-0 instrument: occupancy (footprint) and hybrid memberships
    from the layer-1 segments, plus gate evidence.

    Footprint kept = raster cell OR any extrusion segment within margin
    of the lattice point (cells = exact territory at margin 0; margin is
    dilation, mirroring build_membership's polygon-margin semantics).
    Hybrid = footprint ∧ polygon — the menu ruling (2026-12-04): the AND
    runs on occupancy cells, island boxes are diagnostics only.

    Returns (footprint_mem, hybrid_mem, info) where mem grids follow
    build_membership's [row][col] shape and info carries: `bbox_mem`
    (island-box membership — a menu mode since 2026-12-04: kept iff any
    island box expanded by margin covers the point), islands, island
    bboxes, raster cell count, `outside` (contact cells with no
    projection coverage — the containment-guard evidence per Q1), and
    cond_* (min kept over traversed rows/cols: the fill-conditioning
    number for the ship gate)."""
    cells = rasterize(segs, gx, gy)
    isl = islands(cells)
    boxes = island_bboxes(isl, gx, gy)
    n_out = 0
    for r, c in cells:
        x, y = gx[c], gy[r]
        if (not any(point_in_polygon(x, y, p) for p in polys)
                and dist_to_polygons(x, y, polys) > margin):
            n_out += 1
    footprint_mem = [[((r, c) in cells or margin > 0.0
                       and any(_seg_dist(x, y, s[0], s[1], s[2], s[3])
                               <= margin for s in segs))
                      for c, x in enumerate(gx)] for r, y in enumerate(gy)]
    poly_mem = build_membership(gx, gy, polys, margin)
    hybrid_mem = [[footprint_mem[r][c] and poly_mem[r][c]
                    for c in range(len(gx))] for r in range(len(gy))]
    bbox_mem = [[any(b[0] - margin <= x <= b[2] + margin
                     and b[1] - margin <= y <= b[3] + margin
                     for b in boxes)
                 for x in gx] for y in gy]
    info = {"islands": len(isl), "boxes": boxes, "cells": len(cells),
            "outside": n_out, "bbox_mem": bbox_mem,
            "cond_footprint": _conditioning(footprint_mem),
            "cond_hybrid": _conditioning(hybrid_mem),
            "cond_bbox": _conditioning(bbox_mem)}
    return footprint_mem, hybrid_mem, info


def _conditioning(mem):
    """Min kept count over TRAVERSED rows/cols (rows/cols with >=1 kept
    cell); 2-D kept sets with a 1 anywhere lean on 2-D IDW there."""
    rows = [sum(row) for row in mem if sum(row)]
    cols = [sum(col) for col in zip(*mem) if sum(col)]
    return min(rows + cols) if rows and cols else 0


def main(paths, margin="auto", mesh_min=(30, 30), mesh_max=(270, 270),
         count=(7, 7), object_source="polygon"):
    fixed = None if margin == "auto" else float(margin)
    full = count[0] * count[1]
    print(f"# lattice {count[0]}x{count[1]}, mesh "
          f"{mesh_min[0]:.0f},{mesh_min[1]:.0f}-{mesh_max[0]:.0f},"
          f"{mesh_max[1]:.0f}, margin "
          + (f"{margin:g} mm (fixed)" if margin != "auto"
             else "auto (0.5 x adapted spacing, cap 25)")
          + f", object_source={object_source}")
    hdr = (f"{'file':28} {'objs':4} {'stock-ad':>9} {'mask':>5}"
           f"   savings vs stock-adaptive")
    if object_source != "polygon":
        hdr += f"  {'src':>5} {'savings':>8}"
    print(hdr)
    for path in paths:
        objs = objects_from_gcode(path)
        if not objs:
            print(f"{path.split('/')[-1]:28} NO EXCLUDE_OBJECT_DEFINE "
                  f"polygons found — refusing to report")
            continue
        polys = [poly for _, poly in objs]
        amin, amax, cnt = stock_adaptive(polys, mesh_min, mesh_max, count)
        gx, gy = lattice(amin, amax, cnt)
        # same rule the shipped extra applies: membership + min-coverage
        # floor, with margin growth while the path is under 3 cells
        m = derive_margin(gx, gy) if fixed is None else fixed
        kept = 0
        for _ in range(3):
            mem = build_membership(gx, gy, polys, m)
            ensure_min_coverage(mem, gx, gy, polys, m)
            kept = len(plan_probe_path(mem))
            if kept >= 3:
                break
            m *= 1.5
        else:
            if kept < 3:
                # shipped parity fix (review 2026-12-04): mask_mesh.py
                # disables to full grid at <3, not <1 (pre-existing
                # latent; unreachable in practice, now provably equal)
                kept = cnt[0] * cnt[1]      # full-grid fallback
        ad = cnt[0] * cnt[1]
        name = path.split("/")[-1]
        line = (f"{name:28} {len(objs):<4} {ad:>9} {kept:>5}"
                f"   {100*(ad-kept)/ad:5.1f}%  (lattice {cnt[0]}x{cnt[1]},"
                f" box {amin[0]:.0f},{amin[1]:.0f}-{amax[0]:.0f},{amax[1]:.0f})")
        if object_source != "polygon":
            line += _derived_column(path, gx, gy, polys, object_source,
                                    fixed)
        print(line)


def _derived_column(path, gx, gy, polys, object_source, fixed=None):
    """Gate-evidence suffix for the derived modes: kept + savings under
    the derived mask, then islands/guard/conditioning detail. Margin
    honors the report's --margin (fixed) and mirrors the SHIPPED
    min-coverage rule: grow margin x1.5 up to 3 attempts before the
    full-grid fallback (klippy/mask_mesh.py _apply_mask)."""
    try:
        segs = parse_first_layer(path)
    except FirstLayerError as exc:
        return f"  {'-':>5} {'n/a':>8}   derived: PARSE-FAIL ({exc})" + \
               " — derived column unavailable (Phase 1 design: fall back" + \
               " to polygon mode)"
    m = derive_margin(gx, gy) if fixed is None else fixed
    grew = 0
    while True:                              # always runs: assignment safe
        fp_mem, hybrid_mem, info = derived_masks(gx, gy, segs, polys, m)
        mem = {"footprint": fp_mem, "hybrid": hybrid_mem,
               "island-bbox": info["bbox_mem"]}[object_source]
        kept = len(plan_probe_path(mem))
        if kept >= 3 or grew == 2:   # 3 builds: m, 1.5m, 2.25m — shipped cap
            break
        m *= 1.5
        grew += 1
    total = len(gx) * len(gy)
    tag = ""
    if kept < 3:
        kept = total                          # shipped full-grid fallback
        tag = " FLOOR->full-grid"
        cond = "n/a (full grid)"
    else:
        cond = str(info["cond_" + {"footprint": "footprint",
                                   "hybrid": "hybrid",
                                   "island-bbox": "bbox"}[object_source]])
        if grew:
            tag = f" (+margin x{1.5 ** grew:g})"
    boxes = " ".join(f"[{b[0]:.0f},{b[1]:.0f}-{b[2]:.0f},{b[3]:.0f}]"
                     for b in info["boxes"])
    return (f"  {kept:>5} {100*(total-kept)/total:>7.1f}%" + tag +
            f"\n{'':30}derived: islands={info['islands']} cells="
            f"{info['cells']} bboxes={boxes}"
            f"\n{'':30}guard: contact cells outside projection="
            f"{info['outside']}/{info['cells']}   fill: min row/col kept="
            f"{cond} (gate >=2)")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--margin", default="auto",
                    help="'auto' (ships default) or a fixed mm value")
    ap.add_argument("--mesh-min", default="30,30")
    ap.add_argument("--mesh-max", default="270,270")
    ap.add_argument("--count", default="7,7")
    ap.add_argument("--object-source", default="polygon",
                    choices=("polygon", "island-bbox", "footprint", "hybrid"),
                    help="polygon = shipped behavior; the derived modes add "
                         "the first-layer gate-evidence column (island-bbox: "
                         "per-island rectangles; footprint: raw occupancy; "
                         "hybrid: footprint AND polygon)")
    a = ap.parse_args()
    xy = lambda s: tuple(float(v) for v in s.split(","))
    main(a.paths, margin=a.margin if a.margin == "auto" else float(a.margin),
         mesh_min=xy(a.mesh_min),
         mesh_max=xy(a.mesh_max),
         count=tuple(int(v) for v in a.count.split(",")),
         object_source=a.object_source)
