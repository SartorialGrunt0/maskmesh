import math

import pytest

from mask_geometry import (build_membership, dist_to_polygons,
                         ensure_min_coverage)


def circle(cx, cy, r, n=32):
    return [[round(cx + r * math.cos(2 * math.pi * i / n), 3),
             round(cy + r * math.sin(2 * math.pi * i / n), 3)]
            for i in range(n)]


def test_min_coverage_corner_circles():
    # 6x6 lattice 50..250, corner circles r=18: nothing touches any cell
    # (the exact bug the synthetic corpus exposed) -> one nearest cell
    # per object is forced in.
    xs = [50.0 + i * 40 for i in range(6)]
    ys = xs
    polys = [circle(70, 70, 18), circle(230, 70, 18),
             circle(70, 230, 18), circle(230, 230, 18)]
    mem = build_membership(xs, ys, polys, margin=2.0)
    assert not any(any(r) for r in mem)
    added = ensure_min_coverage(mem, xs, ys, polys, margin=2.0)
    assert len(added) == 4
    assert sum(sum(r) for r in mem) == 4
    # each forced cell is the nearest lattice point to its circle center
    for (r, c), poly in zip(added, polys):
        # nearest lattice point measured by distance to the polygon
        best = min(((dist_to_polygons(x, y, [poly]), j, i)
                    for j, y in enumerate(ys) for i, x in enumerate(xs)),
                   key=lambda t: t[0])
        assert (r, c) == (best[1], best[2])


def test_min_coverage_noop_when_covered():
    xs = [0.0, 50.0, 100.0]
    ys = xs
    poly = [[-10, -10], [110, -10], [110, 110], [-10, 110]]
    mem = build_membership(xs, ys, [poly])
    added = ensure_min_coverage(mem, xs, ys, [poly], margin=0.0)
    assert added == []
    assert all(all(r) for r in mem)


def test_min_coverage_per_object_not_union():
    # a tiny object sitting inside a big covered object's cells must
    # still get its own forced cell (coverage checked per object)
    xs = [0.0, 40.0]
    ys = xs
    big = [[-5, -5], [45, -5], [45, 45], [-5, 45]]
    # tiny sits INSIDE big's covered cells but between lattice points:
    # union coverage says covered, per-object coverage must force one
    tiny = circle(20.0, 20.0, 0.05, 8)   # equidistant from all 4 cells
    mem = build_membership(xs, ys, [big])
    added = ensure_min_coverage(mem, xs, ys, [tiny], margin=0.0)
    # tie -> deterministic scan order: first row, first col
    assert added == [(0, 0)]
    assert all(all(r) for r in mem)


def test_min_coverage_matches_membership_when_inside():
    xs = [0.0, 10.0, 20.0]
    ys = xs
    poly = [[5, 5], [15, 5], [15, 15], [5, 15]]
    mem = build_membership(xs, ys, [poly], margin=0.0)
    added = ensure_min_coverage(mem, xs, ys, [poly], margin=0.0)
    assert added == []
    assert mem[1][1] is True
