#!/usr/bin/env python3
"""Static corpus report: cells probed by stock-adaptive vs MaskMesh for
a set of (synthetic or real) gcode files. Reuses mask_geometry, so
predictions use the EXACT membership code that ships."""
import json
import math
import re
import sys

sys.path.insert(0, __file__.rsplit("/", 2)[0])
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


def main(paths, margin="auto", mesh_min=(30, 30), mesh_max=(270, 270),
         count=(7, 7)):
    fixed = None if margin == "auto" else float(margin)
    full = count[0] * count[1]
    print(f"# lattice {count[0]}x{count[1]}, mesh "
          f"{mesh_min[0]:.0f},{mesh_min[1]:.0f}-{mesh_max[0]:.0f},"
          f"{mesh_max[1]:.0f}, margin "
          + (f"{margin:g} mm (fixed)" if margin != "auto"
             else "auto (0.5 x adapted spacing, cap 25)"))
    print(f"{'file':28} {'objs':4} {'stock-ad':>9} {'mask':>5}"
          f"   savings vs stock-adaptive")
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
            if kept < 1:
                kept = cnt[0] * cnt[1]      # full-grid fallback
        ad = cnt[0] * cnt[1]
        name = path.split("/")[-1]
        print(f"{name:28} {len(objs):<4} {ad:>9} {kept:>5}"
              f"   {100*(ad-kept)/ad:5.1f}%  (lattice {cnt[0]}x{cnt[1]},"
              f" box {amin[0]:.0f},{amin[1]:.0f}-{amax[0]:.0f},{amax[1]:.0f})")


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("paths", nargs="+")
    ap.add_argument("--margin", default="auto",
                    help="'auto' (ships default) or a fixed mm value")
    ap.add_argument("--mesh-min", default="30,30")
    ap.add_argument("--mesh-max", default="270,270")
    ap.add_argument("--count", default="7,7")
    a = ap.parse_args()
    xy = lambda s: tuple(float(v) for v in s.split(","))
    main(a.paths, margin=a.margin if a.margin == "auto" else float(a.margin),
         mesh_min=xy(a.mesh_min),
         mesh_max=xy(a.mesh_max),
         count=tuple(int(v) for v in a.count.split(",")))
