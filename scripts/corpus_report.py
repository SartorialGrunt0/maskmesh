#!/usr/bin/env python3
"""Static corpus report: cells probed by stock-adaptive vs MaskMesh for
a set of (synthetic or real) gcode files. Reuses mask_geometry, so
predictions use the EXACT membership code that ships."""
import json
import math
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 2)[0])
from first_layer import (FirstLayerError, derived_masks,  # noqa: E402
                         island_bboxes, islands, parse_first_layer,
                         rasterize)
from mask_geometry import (build_membership, derive_margin,  # noqa: E402
                         ensure_min_coverage, plan_probe_path)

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


# derived_masks / _conditioning live in first_layer.py (shared with the
# klippy extra — one truth table). Names re-exported for the pins.
from first_layer import _conditioning  # noqa: E402,F401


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
        hdr += f"  {'derived':>7} {'savings':>8}"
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
    return (f"  {kept:>7} {100*(total-kept)/total:>7.1f}%" + tag +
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
