# Phase 0 (first-layer-geometry) unit tests for first_layer.py — pure
# geometry + text parsing, no klippy import.
# Run: python -m pytest tests/test_first_layer.py -v
#
# Each parser rule traces to the spike recipe in the maskmesh-repo skill
# (references/first-layer-derivation.md); fixtures are inline synthetic
# gcode so every rule fails loudly in isolation.
import itertools
import math

import pytest

from first_layer import (
    FirstLayerError,
    island_bboxes,
    islands,
    parse_first_layer,
    rasterize,
)

# ------------------------------------------------------------------ helpers

def write_gcode(tmp_path, lines, name="t.gcode"):
    p = tmp_path / name
    p.write_text("\n".join(lines) + "\n")
    return str(p)

DEFINE = ("EXCLUDE_OBJECT_DEFINE NAME=o0 CENTER=10,10 "
          "POLYGON=[[0,0],[20,0],[20,20],[0,20]]")

_eid = itertools.count(1)

def l1_abs(x0, y0, x1, y1, e=None):
    """Absolute-E extruding move: travel then G1 with E increase.
    Default E rises monotonically across a file (abs-E extrusion is an
    INCREASE, so fixtures need fresh headroom per move)."""
    if e is None:
        e = 10.0 * next(_eid)
    return [f"G1 X{x0} Y{y0} F6000", f"G1 X{x1} Y{y1} E{e} F1200"]

def rel_moves(moves):
    """Relative-E (M83) extruding moves: list of (x0,y0,x1,y1)."""
    out = ["M83"]
    for x0, y0, x1, y1 in moves:
        out.append(f"G1 X{x0} Y{y0} F6000")
        out.append(f"G1 X{x1} Y{y1} E0.5 F1200")
    return out

def seg_len(s):
    return math.hypot(s[2] - s[0], s[3] - s[1])


# ---------------------------------------------------------- layer-1 boundary

def test_boundary_is_first_marker_after_extrusion(tmp_path):
    # Orca emits ;LAYER_CHANGE at the START of EVERY layer INCLUDING
    # layer 1 — stopping at the first marker yields zero geometry.
    lines = [";LAYER_CHANGE"] + l1_abs(0, 0, 10, 0) + [
        ";LAYER_CHANGE"] + l1_abs(100, 100, 110, 100)
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) == 1
    assert segs[0] == (0.0, 0.0, 10.0, 0.0)

def test_markerless_start_extrusion_counts(tmp_path):
    # Files that extrude before any marker: the first marker encountered
    # AFTER extrusion began ends layer 1.
    lines = l1_abs(5, 5, 15, 5) + [";LAYER_CHANGE"] + l1_abs(200, 200, 210, 200)
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) == 1
    assert segs[0] == (5.0, 5.0, 15.0, 5.0)

def test_no_layer_marker_raises(tmp_path):
    # Markerless files raise; silent Z-rise guessing is banned.
    lines = l1_abs(0, 0, 10, 0) + l1_abs(10, 0, 20, 0)
    with pytest.raises(FirstLayerError):
        parse_first_layer(write_gcode(tmp_path, lines))

def test_purge_before_first_define_filtered(tmp_path):
    # Extrusion preceding the first EXCLUDE_OBJECT_DEFINE (purge/prime
    # line) is never object contact.
    lines = [";LAYER_CHANGE"] + l1_abs(-50, -50, -40, -50) + [
        DEFINE] + l1_abs(0, 0, 10, 0)
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert segs == [(0.0, 0.0, 10.0, 0.0)]


# ------------------------------------------------------- extrusion detection

def test_absolute_e_increases_only(tmp_path):
    # Retraction (E decrease) and pure XY travels are not extrusion;
    # G0 with E must still count if E increases.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000",
             "G1 X10 Y0 E1.0 F1200",
             "G1 Z0.2 E-0.05",
             "G1 X20 Y0 F9000",                    # travel: E unchanged
             "G0 X30 Y0 E2.0 F9000",               # E increase: extrudes
             ]
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) == 2
    assert segs == [(0.0, 0.0, 10.0, 0.0), (20.0, 0.0, 30.0, 0.0)]
    assert all(seg_len(s) > 0.0 for s in segs)

def test_relative_e_honors_m83(tmp_path):
    lines = [";LAYER_CHANGE", DEFINE] + rel_moves(
        [(0, 0, 10, 0), (20, 20, 30, 20)])
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) == 2

def test_zero_length_extrusion_dropped(tmp_path):
    # Pure-E move with no XY motion contributes no segment.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X5 Y5 F6000", "G1 E0.4"]
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert segs == []


# ----------------------------------------------------------------- arcs (G2/G3)

def test_arc_linearized_on_circle(tmp_path):
    # G2 with I/J params in layer 1 (real slicers emit them): the arc
    # bounds the footprint, so chord-treating is banned — sampled points
    # must lie ON the arc, not across it.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000",
             "G2 X10 Y10 I10 J0 F2000"]
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) >= 4                     # several chords, not one
    cx, cy = 10.0, 0.0                        # center = start + (I, J)
    for seg in segs:
        for x, y in ((seg[0], seg[1]), (seg[2], seg[3])):
            r = math.hypot(x - cx, y - cy)
            assert abs(r - 10.0) < 1e-6       # every vertex on the circle
    assert segs[0][0:2] == pytest.approx((0.0, 0.0))
    assert segs[-1][2:4] == pytest.approx((10.0, 10.0))

def test_r_form_arc_raises(tmp_path):
    # R-without-IJ is ambiguous (which of four arcs?) — guessing is banned.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000", "G2 X10 Y10 R14.142"]
    with pytest.raises(FirstLayerError):
        parse_first_layer(write_gcode(tmp_path, lines))

def test_full_circle_arc_raises(tmp_path):
    # Endpoint == start point: center ambiguous for R, and a closed
    # circle in layer 1 warrants a look, not a silent parse.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000", "G3 X0 Y0 I5 J0"]
    with pytest.raises(FirstLayerError):
        parse_first_layer(write_gcode(tmp_path, lines))


# ------------------------------------------------------------------- file I/O

def test_missing_file_raises(tmp_path):
    with pytest.raises(FirstLayerError):
        parse_first_layer(str(tmp_path / "nope.gcode"))


# ------------------------------------------------------------------ rasterize

G5 = [5.0 + i * 50.0 for i in range(7)]      # 5..305, spacing 50

def test_rasterize_marks_cells_under_segment():
    segs = [(5.0, 5.0, 305.0, 5.0)]          # row 0, all columns
    cells = rasterize(segs, G5, G5)
    assert {(0, c) for c in range(7)} <= cells

def test_rasterize_diagonal_covers_each_cell_run():
    segs = [(5.0, 5.0, 305.0, 305.0)]        # main diagonal
    cells = rasterize(segs, G5, G5)
    assert {(i, i) for i in range(7)} == cells

def test_rasterize_rows_follow_ys_cols_follow_xs():
    # mask_geometry convention: row -> grid_ys, col -> grid_xs.
    xs = [0.0, 100.0]
    ys = [50.0, 60.0, 70.0, 80.0]
    segs = [(0.0, 80.0, 100.0, 80.0)]        # along x at y=80 (row 3)
    cells = rasterize(segs, xs, ys)
    assert cells == {(3, 0), (3, 1)}

def test_rasterize_out_of_mesh_clamps_to_edge():
    # A contact patch beyond the mesh edge clamps onto the edge row
    # (conservative superset — never silently drops contact).
    segs = [(5.0, -100.0, 50.0, -100.0)]
    cells = rasterize(segs, G5, G5)
    assert max(r for r, _ in cells) >= 0 and min(r for r, _ in cells) == 0


# -------------------------------------------------------------------- islands

def test_islands_split_on_air_gap():
    cells = {(0, 0), (0, 1), (0, 3), (0, 4)}
    assert len(islands(cells, conn=8)) == 2

def test_islands_diagonal_touches_with_conn8():
    cells = {(0, 0), (1, 1)}
    assert len(islands(cells, conn=8)) == 1
    assert len(islands(cells, conn=4)) == 2

def test_islands_partition_every_cell():
    cells = {(0, 0), (0, 1), (2, 5), (2, 6), (3, 6)}
    isl = islands(cells)
    total = sorted(c for isl_one in isl for c in isl_one)
    assert total == sorted(cells)


# --------------------------------------------------------------- island bboxes

def test_island_bboxes_are_lattice_point_extent():
    cells = {(3, 2), (3, 4), (3, 5)}         # the U-shaped Part 4 case
    isl = islands(cells)
    boxes = island_bboxes(isl, G5, G5)
    assert len(boxes) == 2
    b_left = [b for b in boxes if G5[2] in (b[0], b[2])]
    assert b_left == [(G5[2], G5[3], G5[2], G5[3])]
    # right island spans cols 4..5
    assert any(b == (G5[4], G5[3], G5[5], G5[3]) for b in boxes)

def test_island_bbox_clamps_off_mesh_cells():
    cells = {(0, -2), (0, 0)}
    boxes = island_bboxes(islands(cells, conn=8), G5, G5)
    assert boxes[0][0] == G5[0]              # clamped to lattice edge
