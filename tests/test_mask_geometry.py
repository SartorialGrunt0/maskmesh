# Phase 0 unit tests for mask_geometry — pure geometry, no klippy import.
# Run: python -m pytest tests/test_mask_geometry.py -v
import math

import pytest

from mask_geometry import (
    build_fill_plan,
    build_membership_multi,
    build_membership,
    dist_to_polygons,
    expand_positions,
    plan_probe_path,
    point_in_polygon,
)

SQUARE = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
# Concave S: blocky S-polygon spanning a 0..20 x 0..20 box with two notches
S_POLY = [
    (0, 20), (0, 0), (20, 0), (20, 6), (6, 6), (6, 9),
    (20, 9), (20, 20),
]


# ---------------------------------------------------------------- 0.1 point-in-polygon

def test_pip_square():
    assert point_in_polygon(5, 5, SQUARE)
    assert not point_in_polygon(15, 5, SQUARE)
    assert not point_in_polygon(-1, 5, SQUARE)


def test_pip_concave_s():
    # inside the top bar of the S
    assert point_in_polygon(15, 15, S_POLY)
    # inside the bottom bar
    assert point_in_polygon(10, 3, S_POLY)
    # in the notch between bars (outside the polygon)
    assert not point_in_polygon(15, 7.5, S_POLY)


def test_pip_donut_with_hole():
    outer = [(0, 0), (20, 0), (20, 20), (0, 20)]
    hole = [(7, 7), (13, 7), (13, 13), (7, 13)]
    assert point_in_polygon(2, 2, outer, holes=[hole])
    assert not point_in_polygon(10, 10, outer, holes=[hole])
    assert not point_in_polygon(25, 10, outer, holes=[hole])


def test_pip_boundary_is_inside():
    # boundary semantics: points exactly on an edge count as inside
    # (documented implementation detail; dilation makes it moot in practice)
    assert point_in_polygon(5, 0, SQUARE)
    assert point_in_polygon(10, 5, SQUARE)


def test_pip_reversed_winding():
    assert point_in_polygon(5, 5, list(reversed(SQUARE)))


# ---------------------------------------------------------------- 0.3 distance / dilation

def test_dist_to_polygons():
    assert dist_to_polygons(5, 5, [SQUARE]) == pytest.approx(0.0)      # inside
    assert dist_to_polygons(12, 5, [SQUARE]) == pytest.approx(2.0)     # past edge
    assert dist_to_polygons(11, 11, [SQUARE]) == pytest.approx(
        math.sqrt(2))                                                 # corner diagonal
    assert dist_to_polygons(5, 5, [SQUARE, [(100, 100), (102, 100), (102, 102)]]) \
        == pytest.approx(0.0)                                         # inside second poly


def test_membership_margin_exact():
    # margin=2.0: -1 is 1mm outside -> kept; -3 is 3mm outside -> masked;
    # 12 is exactly 2mm outside -> kept (inside-OR-within-margin, boundary inclusive);
    # 14 is 4mm outside -> masked
    xs = [-3.0, -1.0, 12.0, 14.0]
    ys = [5.0]
    m = build_membership(xs, ys, [SQUARE], margin=2.0)
    assert m == [[False, True, True, False]]


# ---------------------------------------------------------------- 0.2 membership grid

def test_membership_grid_square():
    xs = [5.0, 15.0]
    ys = [5.0, 25.0]
    m = build_membership(xs, ys, [SQUARE], margin=0.0)
    assert m == [[True, False], [False, False]]


def test_membership_union_exact():
    outer = [(0, 0), (20, 0), (20, 20), (0, 20)]
    hole = [(7, 7), (13, 7), (13, 13), (7, 13)]
    block = [(9, 9), (11, 9), (11, 11), (9, 11)]
    objs = [(outer, [hole]), (block, [])]
    xs = [10.0, 2.0]
    ys = [10.0, 2.0]
    m = build_membership_multi(xs, ys, objs)
    # row y=10: (10,10) in hole but in block -> True ; (2,10) in outer -> True
    # row y=2:  (10,2) in outer -> True ; (2,2) in outer -> True
    assert m == [[True, True], [True, True]]


# ---------------------------------------------------------------- 0.4 path planning

def _grid(xs, ys, kept):
    """Helper: kept is set of (x, y) points kept."""
    return [[(x, y) in kept for x in xs] for y in ys]


def test_path_row_runs():
    xs = [0.0, 1.0, 2.0, 3.0]
    ys = [0.0, 1.0]
    kept = {(0, 0), (1, 0), (3, 0), (1, 1), (2, 1)}
    m = _grid(xs, ys, kept)
    path = plan_probe_path(m)
    # path visits all kept points exactly once
    assert len(path) == 5
    # per-row runs: consecutive points in the same row are contiguous
    # (no re-traversal of masked gaps)
    seen = set()
    for r, c in path:
        assert m[r][c]
        assert (r, c) not in seen
        seen.add((r, c))


def test_path_split_pair_no_double_traversal():
    # One row, two runs with a gap: [X X . X] — path must go run-to-run
    # without stepping back over the gap twice. Travel order is by nearest
    # run end; direction alternates per run.
    m = [[True, True, False, True]]
    path = plan_probe_path(m)
    assert [tuple(p) for p in path] in ([(0, 0), (0, 1), (0, 3)],
                                        [(0, 3), (0, 1), (0, 0)])
    # direction alternation across two rows with split pairs
    m2 = [[True, True, False, True],
          [True, True, False, True]]
    path2 = plan_probe_path(m2)
    assert len(path2) == 6


def test_path_donut_center_row_two_runs():
    # 3x3 grid, center masked
    m = [[True, True, True],
         [True, False, True],
         [True, True, True]]
    path = plan_probe_path(m)
    assert len(path) == 8


# ---------------------------------------------------------------- 0.4/0.5 fill plan + expand

def test_expand_all_kept_identity():
    # full grid kept: expand must be identity mapping in grid order
    xs = [0.0, 1.0]
    ys = [0.0, 1.0]
    base_points = [[x, y] for y in ys for x in xs]  # row-major stock order
    m = [[True, True], [True, True]]
    path = plan_probe_path(m)
    plan = build_fill_plan(base_points, m, path, xs, ys)
    # probed z in path order
    zs = [float(10 * r + c) for (r, c) in path]
    out = expand_positions(base_points, plan, zs)
    # aligned to base_points (grid row-major): [ (0,0),(1,0),(0,1),(1,1) ]
    assert out[0][2] == 0.0
    assert out[1][2] == 1.0
    assert out[2][2] == 10.0
    assert out[3][2] == 11.0


def test_expand_fill_row_anchors():
    # row: X . X  — masked middle takes mean of its row anchors
    xs = [0.0, 1.0, 2.0]
    ys = [0.0]
    base_points = [[x, y] for y in ys for x in xs]
    m = [[True, False, True]]
    path = plan_probe_path(m)
    plan = build_fill_plan(base_points, m, path, xs, ys)
    zs = [1.0, 3.0]  # z at (0,0)=1.0, (2,0)=3.0 (arbitrary distinct)
    out = expand_positions(base_points, plan, zs)
    assert out[0][2] == 1.0
    assert out[1][2] == pytest.approx(2.0)   # mean of anchors
    assert out[2][2] == 3.0
    assert len(out) == 3


def test_expand_idw_fallback_all_masked_row():
    # middle row fully masked -> 2-D IDW over 4 nearest kept cells
    xs = [0.0, 2.0]
    ys = [0.0, 1.0, 2.0]
    base_points = [[x, y] for y in ys for x in xs]
    m = [[True, True], [False, False], [True, True]]
    path = plan_probe_path(m)
    plan = build_fill_plan(base_points, m, path, xs, ys)
    zs = [float(i) for i in range(len(path))]
    out = expand_positions(base_points, plan, zs)
    # masked row z must be strictly between row0 and row2 values (weighted mean)
    for j in range(2):
        assert out[2 + j][2] == pytest.approx(
            (out[j][2] + out[4 + j][2]) / 2.0)


def test_expand_length_invariant():
    xs = [0.0, 1.0, 2.0]
    ys = [0.0, 1.0]
    base_points = [[x, y] for y in ys for x in xs]
    m = [[True, False, True], [False, True, False]]
    path = plan_probe_path(m)
    plan = build_fill_plan(base_points, m, path, xs, ys)
    zs = [5.0] * len(path)
    out = expand_positions(base_points, plan, zs)
    assert len(out) == len(xs) * len(ys)
    assert all(len(p) == 3 for p in out)


def test_build_membership_over_grid_lattice():
    # end-to-end: grid over the SQUARE with spacing 5 -> corners inside
    xs = [0.0, 5.0, 10.0, 15.0]
    ys = [0.0, 5.0, 10.0]
    m = build_membership(xs, ys, [SQUARE], margin=0.0)
    assert m == [[True] * 3 + [False],
                 [True] * 3 + [False],
                 [True] * 3 + [False]]


def test_expand_follows_serpentine_base_points():
    # THE order-independence invariant: stock bed_mesh walks the lattice
    # serpentine; expansion output MUST align index-for-index with the
    # base_points list it was given, whatever order that list is in.
    xs = [0.0, 1.0, 2.0]
    ys = [0.0, 1.0]
    base_points = [[0.0, 0.0], [1.0, 0.0], [2.0, 0.0],
                   [2.0, 1.0], [1.0, 1.0], [0.0, 1.0]]  # row 1 reversed
    m = [[True, True, True], [True, True, True]]
    path = plan_probe_path(m)  # row-major (r,c) order -- NOT serpentine
    plan = build_fill_plan(base_points, m, path, xs, ys)
    zs = [7.0, 8.0, 9.0, 10.0, 11.0, 12.0]  # keyed to path order
    out = expand_positions(base_points, plan, zs)
    # output coordinates must mirror base_points order exactly
    assert [[p[0], p[1]] for p in out] == [[p[0], p[1]] for p in base_points]
    # ...and each z must land on its own coordinate, not its path slot
    by_rc = {(r, c): zs[i] for i, (r, c) in enumerate(path)}
    for p in out:
        col = xs.index(p[0])
        row = ys.index(p[1])
        assert p[2] == by_rc[(row, col)]


def test_expand_survives_serpentine_float_noise():
    # stock computes the same column as min_x + j*dist in forward rows and
    # max_x - j*dist in reverse rows; those differ by float noise. Plan
    # keys must match either spelling.
    m = [[True, False], [False, True]]
    xs = [0.0, 193.32]
    ys = [0.0, 38.33]
    path = plan_probe_path(m)
    plan = build_fill_plan([], m, path, xs, ys)
    # base_points spell x as 193.32000000000002 (min+j*dist) in row 0 and
    # 193.31999999999997 (max-j*dist) in row 1
    base_points = [[0.0, 0.0], [193.32000000000002, 0.0],
                   [193.31999999999997, 38.33], [0.0, 38.33]]
    out = expand_positions(base_points, plan, [1.0, 2.0])
    assert out[0][2] == 1.0                  # kept, forward row
    assert out[2][2] == 2.0                  # kept, REVERSE row (noisy x)
    # masked cells get IDW (1/d) means of the two kept anchors
    w_near, w_far = 1/38.33, 1/193.32
    assert out[1][2] == pytest.approx(
        (w_near*2.0 + w_far*1.0) / (w_near + w_far))
    assert out[3][2] == pytest.approx(
        (w_near*1.0 + w_far*2.0) / (w_near + w_far))
