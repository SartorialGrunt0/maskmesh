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
    # Review-2026-12-04 amendment: in a file that emits markers, ALL
    # extrusion before the first marker is start gcode — never layer 1,
    # even when that first marker is the first one in the file. Layer 1
    # is what runs from the first marker to the next one after
    # extrusion began. (Replaces the old reading, which let a purge
    # line end layer 1 at layer 1's own opener.)
    lines = l1_abs(5, 5, 15, 5) + [";LAYER_CHANGE"] + l1_abs(200, 200, 210, 200)
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) == 1
    assert segs[0] == (200.0, 200.0, 210.0, 200.0)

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
             "G2 X10 Y10 I10 J0 E1.0 F2000"]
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
    assert {(i, i) for i in range(7)} <= cells   # the exact diagonal run
    # This diagonal passes EXACTLY through lattice corners (55,55), ...
    # A corner point is equidistant from four cells; the conservative
    # territory rule marks the grazed side-cells too (never under-mark).
    for r, c in cells - {(i, i) for i in range(7)}:
        assert any(abs(r - i) + abs(c - j) <= 2 and (i, j) in cells
                   for i in range(7) for j in range(7))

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


# ------------------------------------------- review-round pins (2026-12-04)
# Each pins a live-probed review finding; helpers here emit BOTH axes so the
# old single-axis hole could not be caught by any pre-existing test.

def test_single_axis_extrusion_move_counts(tmp_path):
    # Omitted Y holds position: real moves, not skipped, and they must
    # not desync the layer-1 boundary.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000",
             "G1 X10 Y0 E10.0 F1200",
             "G1 X20 E15.0 F1200",             # Y unchanged (= 0)
             ";LAYER_CHANGE"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0), (10.0, 0.0, 20.0, 0.0)]


def test_e_only_retract_keeps_absolute_e_current(tmp_path):
    # Real Orca shape (PartStudio_Cone.gcode:86): G1 E-.8 with no XY.
    # The following extrusion E is measured against the RETRACTED E.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000",
             "G1 X10 Y0 E2.0 F1200",
             "G1 E1.5 F2400",                  # retract, no XY
             "G1 X20 Y0 E1.6 F1200"]           # extrudes against E=1.5
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0), (10.0, 0.0, 20.0, 0.0)]


def test_e_only_unretract_does_not_phantom_extrude(tmp_path):
    # G1 E.8 prime (no XY) must update E but emit no segment; a later
    # move that DECREASES from the primed E is a retract, not plastic.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000",
             "G1 X10 Y0 E5.0 F1200",           # first segment, E now 5.0
             "G1 E6.0 F2400",                  # prime blob, no XY
             "G1 X20 Y0 E5.2 F1200"]            # E6.0 -> 5.2: retract move
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0)]


def test_start_gcode_purge_does_not_end_layer_one(tmp_path):
    # Extrusion before the FIRST marker is start gcode; layer 1's own
    # opener can never be the layer-1 END marker. (M83 prime-line shape
    # from the review's live probe.)
    lines = ["M83", "G1 X5 Y5 E5 F500", ";LAYER_CHANGE",
             "G1 X60 Y60 F6000", "G1 X70 Y60 E0.5 F1200",
             ";LAYER_CHANGE", "G1 X200 Y200 E0.5 F1200"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(60.0, 60.0, 70.0, 60.0)]


def test_cura_layer_n_markers_supported(tmp_path):
    # ;LAYER:N family (Cura/S3D/synthetic corpus): ;LAYER:0 opens the
    # FIRST layer; the next marker after extrusion ends it.
    lines = [";LAYER:0", "G1 X0 Y0 E0",
             "G1 X10 Y0 E1.0 F1200", "G1 X20 Y0 E1.5 F1200",
             ";LAYER:1", "G1 X99 Y99 F6000"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0), (10.0, 0.0, 20.0, 0.0)]


def test_p_form_full_circle_raises(tmp_path):
    # Marlin 'P' circles omit X/Y: endpoint defaults to the current
    # position, which is the closed-circle case -> RAISE, never skip.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000", "G2 I5 J0 P1"]
    with pytest.raises(FirstLayerError):
        parse_first_layer(write_gcode(tmp_path, lines))


def test_relative_g91_xy_moves_track_position(tmp_path):
    lines = [";LAYER_CHANGE", DEFINE, "G1 X0 Y0 F6000", "G91",
             "G1 X10 Y0 E0.5 F1200",
             "G1 X10 Y0 E1.0 F1200",
             "G90"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0), (10.0, 0.0, 20.0, 0.0)]


def test_g92_xy_sets_position(tmp_path):
    lines = [";LAYER_CHANGE", DEFINE,
             "G92 X50 Y50", "G1 X60 Y50 E1.0 F1200"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(50.0, 50.0, 60.0, 50.0)]


def test_arc_single_center_param_defaults_other_zero(tmp_path):
    # Firmware semantics: an omitted I (or J) defaults to 0 — the arc is
    # fully determined, so it must linearize, not raise.
    lines = [";LAYER_CHANGE", DEFINE,
             "G1 X0 Y0 F6000", "G2 X10 Y0 I5 E1.0"]     # half circle, J=0
    segs = parse_first_layer(write_gcode(tmp_path, lines))
    assert len(segs) >= 2
    for seg in segs:
        for vx, vy in ((seg[0], seg[1]), (seg[2], seg[3])):
            assert abs(math.hypot(vx - 5.0, vy) - 5.0) < 1e-6


def test_rasterize_marks_corner_clipping_cell():
    # A segment clipping a cell's Voronoi territory with a short chord
    # must mark that cell — point sampling provably cannot guarantee it
    # (review live probe: this exact fixture was missed by the sampler).
    g10 = [10.0, 20.0, 30.0, 40.0, 50.0]
    cells = rasterize([(13.0, 44.69, 15.79, 46.0)], g10, g10)
    assert (4, 0) in cells                    # territory of (10, 50)


def test_rasterize_boundary_tie_marks_both_sides():
    # Conservative superset law (review R2-3): a segment lying EXACTLY
    # on the midpoint between two rows marks BOTH rows — tie cells are
    # never dropped, only added.
    g50 = [0.0, 50.0, 100.0, 150.0]
    cells = rasterize([(0.0, 25.0, 150.0, 25.0)], g50, g50)
    rows = {r for r, _ in cells}
    assert rows == {0, 1}                     # y=25 boundary: both sides


def test_start_gcode_arc_does_not_abort_parse(tmp_path):
    # Review R2-1: a wipe arc in start gcode (before any marker) is not
    # layer-1 geometry — its ambiguity (P-form circle) must not kill a
    # file whose layer 1 parses fine.
    lines = ["G1 X10 Y10 F6000", "G2 I5 J0 P1 E2",
             ";LAYER_CHANGE", DEFINE,
             "G1 X60 Y60 F6000", "G1 X70 Y60 E2.5 F1200",
             ";LAYER_CHANGE"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(60.0, 60.0, 70.0, 60.0)]


# --- bucketed derivation (perf fix for the rig-found stall) -----------
import first_layer as fl
import mask_geometry as mg

# Ground truth: the ORIGINAL brute-force fp_mem, verbatim from the shipped
# expression (2026-12-05). Bucketing may only ever REMOVE candidates that
# provably cannot be within margin, so every battery case below must agree
# with this reference bit-for-bit.
def _bruteforce_fp(gx, gy, segs, margin):
    cells = rasterize(segs, gx, gy)
    return [[((r, c) in cells or margin > 0.0
               and any(mg._seg_dist(x, y, s[0], s[1], s[2], s[3]) <= margin
                       for s in segs))
              for c, x in enumerate(gx)] for r, y in enumerate(gy)]


def _battery_cases():
    import random
    rng = random.Random(7)
    gx = [30.0 + 50.0 * i for i in range(6)]
    gy = [25.0 + 45.0 * i for i in range(6)]
    cases = []
    # uniform chords, mixed short and long
    segs = []
    for _ in range(400):
        x0 = rng.uniform(0.0, 300.0); y0 = rng.uniform(0.0, 280.0)
        dx = rng.uniform(-60.0, 60.0); dy = rng.uniform(-60.0, 60.0)
        segs.append((x0, y0, x0 + dx, y0 + dy))
    cases.append(("random-mixed", gx, gy, segs))
    # degenerate zero-length + fully-outside segments
    cases.append(("degenerate", gx, gy,
                  [(100.0, 100.0, 100.0, 100.0), (500.0, 500.0, 520.0, 520.0),
                   (-40.0, 10.0, -30.0, 10.0)]))
    # one monster segment spanning the whole lattice (hits every bucket)
    cases.append(("spanning", gx, gy, [(-50.0, -50.0, 400.0, 400.0)]))
    # segments parked exactly ON margin rings of lattice points
    gx2, gy2 = [0.0, 100.0], [0.0, 100.0]
    cases.append(("on-ring", gx2, gy2,
                  [(125.0, 100.0, 125.0, 100.0), (100.0, -25.0, 100.0, -25.0)]))
    return cases


@pytest.mark.parametrize("name,gx,gy,segs", _battery_cases())
@pytest.mark.parametrize("margin", [0.0, 3.0, 12.5, 25.0, 500.0])
def test_derived_masks_bucketed_equals_bruteforce(name, gx, gy, segs, margin):
    polys = [[(20.0, 20.0), (280.0, 20.0), (280.0, 260.0), (20.0, 260.0)]]
    fp, hy, info = fl.derived_masks(gx, gy, segs, polys, margin)
    fp_ref = _bruteforce_fp(gx, gy, segs, margin)
    poly_mem = mg.build_membership(gx, gy, polys, margin)
    assert fp == fp_ref
    assert hy == [[fp[r][c] and poly_mem[r][c] for c in range(len(gx))]
                  for r in range(len(gy))]
    assert info["cells"] == len(rasterize(segs, gx, gy))


def test_dilation_candidate_budget(monkeypatch):
    """Brim-scale cost regression (rig 2026-12-06: 43k-line brim layer
    stalled the MCU 0.7s inside start_probe -> Timer too close). The
    margin dilation must scan bucket candidates, never cells x segs:
    total _seg_dist calls bounded at 4x the segment count. The fixture is
    brim-shaped on purpose: 15 dense sweep rows across the top of the bed,
    so the bottom rows of cells miss the raster AND the margin ring — the
    exact configuration where the brute force scans every segment per
    missed cell (and where bucketing buys everything)."""
    rng_segs = [(20.0 + (k * 97 + ri * 13) % 260, 20.0 + 8.0 * ri,
                 23.0 + (k * 97 + ri * 13) % 260, 20.0 + 8.0 * ri)
                for ri in range(15) for k in range(2667)]
    gx = [50.0 * i for i in range(1, 7)]
    gy = [50.0 * i for i in range(1, 7)]
    polys = [[(0.0, 0.0), (350.0, 0.0), (350.0, 350.0), (0.0, 0.0)]]
    calls = []
    real = mg._seg_dist
    monkeypatch.setattr(mg, "_seg_dist",
                        lambda *a: (calls.append(a), real(*a))[1])
    fl.derived_masks(gx, gy, rng_segs, polys, 25.0)
    assert len(calls) < 4 * len(rng_segs)


# --- chunked derivation (motion-safety wiring, rig 2026-12-07) --------
# The derivation runs SYNCHRONOUSLY in the start_probe wrapper while a
# print's move stream is live; even ~475 ms bucketed starved the MCU
# (Timer too close on the wbrim rig arm). Fix: optional tick callbacks,
# invoked every TICK_WORK units of parsed lines / rasterized+bucketed
# segments, so the klippy caller can yield to the reactor between
# chunks. Laws: tick NEVER changes the result; tick exceptions
# propagate (the klippy-side catch turns them into the polygon-source
# fallback); without tick the code path is unchanged.

def _chunky_gcode(tmp_path, lines=20000):
    g = tmp_path / "chunky.gcode"
    body = [";LAYER_CHANGE"]
    x = 10.0
    e = 0.0
    for i in range(lines // 2):
        e += 0.01
        body.append("G1 X%.3f Y10.0 E%.3f F3000"
                    % (10.0 + (x := (x * 1.0001) % 200.0), e))
        e += 0.01
        body.append("G1 X%.3f Y14.0 E%.3f F3000" % (x, e))
    body.append(";LAYER_CHANGE")
    g.write_text("\n".join(body))
    return str(g)


def test_parse_tick_reports_and_changes_nothing(tmp_path):
    path = _chunky_gcode(tmp_path)
    ref = fl.parse_first_layer(path)
    hits = []
    got = fl.parse_first_layer(path, tick=lambda: hits.append(1))
    assert got == ref
    assert len(hits) >= 2          # 10k extruding lines / TICK_WORK lines
    assert len(hits) < 10000       # chunked, not per-line


def test_derived_masks_tick_reports_and_changes_nothing(tmp_path):
    path = _chunky_gcode(tmp_path, lines=12000)
    segs = fl.parse_first_layer(path)
    gx = [50.0 * i for i in range(1, 7)]
    gy = [50.0 * i for i in range(1, 7)]
    polys = [[(0.0, 0.0), (350.0, 0.0), (350.0, 350.0), (0.0, 0.0)]]
    a = fl.derived_masks(gx, gy, segs, polys, 12.0)
    hits = []
    b = fl.derived_masks(gx, gy, segs, polys, 12.0,
                         tick=lambda: hits.append(1))
    assert a[0] == b[0] and a[1] == b[1]
    assert a[2]["cells"] == b[2]["cells"]
    assert len(hits) >= 2


def test_derived_masks_tick_exception_propagates(tmp_path):
    class Boom(Exception):
        pass
    path = _chunky_gcode(tmp_path, lines=12000)
    segs = fl.parse_first_layer(path)
    gx = [50.0 * i for i in range(1, 7)]
    gy = [50.0 * i for i in range(1, 7)]
    polys = [[(0.0, 0.0), (350.0, 0.0), (350.0, 350.0), (0.0, 0.0)]]
    def tick():
        raise Boom()
    with pytest.raises(Boom):
        fl.derived_masks(gx, gy, segs, polys, 12.0, tick=tick)


# --- time-budgeted yield pacing (Trident 'Timer too close', 2026-12-07) ---
# TICK_WORK counted WORK units, which baked the yield interval of the
# machine it was calibrated on into the code: ~35 ms chunks on the Pi 5,
# ~180 ms on the Trident host — the MCU starved between two yields.
# Law: a chunk is bounded by TICK_BUDGET seconds of WALL time on any
# host — the clock is checked every TICK_CHECK units and the tick fires
# when the budget expires; a heavy file takes MORE chunks, never bigger
# ones. TICK_WORK survives as the count ceiling for frozen/simulated
# clocks (offline rigs whose reactor stubs monotonic). Pacing laws that
# survive unchanged: pacing never changes the result; tick exceptions
# propagate (klippy-side polygon fallback).

def _advancing_clock(step):
    """Fake clock: every read returns a value and advances by `step` —
    models `step` seconds of work occurring between two clock reads."""
    t = [0.0]

    def clock():
        v = t[0]
        t[0] = v + step
        return v
    return clock


def test_time_budget_ticks_a_slow_host_the_count_missed(monkeypatch, tmp_path):
    # 2000 lines: the old 4000-line count law yields ZERO ticks for this
    # file however slow the host is. With a slow clock (4 ms between
    # checks) the time budget must tick instead — the regression pin for
    # 'count was calibrated on a faster machine'.
    path = _chunky_gcode(tmp_path, lines=2000)
    monkeypatch.setattr(fl, "TICK_CHECK", 4)
    monkeypatch.setattr(fl, "_clock", _advancing_clock(0.004))
    hits = []
    got = fl.parse_first_layer(path, tick=lambda: hits.append(1))
    assert got == fl.parse_first_layer(path)           # result unchanged
    assert hits, "time budget never fired"
    # 500 checks x 4 ms = 2.0 s of work / 15 ms budget ~= 125-133 yields
    assert 100 < len(hits) < 160


def test_budget_zero_yields_every_check(monkeypatch, tmp_path):
    # Budget 0 = 'always over budget' -> one yield per check interval.
    # Exact-count pin on the pacing granularity.
    path = _chunky_gcode(tmp_path, lines=640)
    monkeypatch.setattr(fl, "TICK_CHECK", 8)
    monkeypatch.setattr(fl, "_clock", lambda: 0.0)
    monkeypatch.setattr(fl, "TICK_BUDGET", 0.0)
    hits = []
    fl.parse_first_layer(path, tick=lambda: hits.append(1))
    n_checks = (640 + 2) // 8
    assert abs(len(hits) - n_checks) <= 1


def test_frozen_clock_falls_back_to_count(monkeypatch, tmp_path):
    # Offline rigs: reactor/monotonic stubbed constant -> the time budget
    # can never fire; the count ceiling must still chunk the loops
    # (rig determinism + 'TICK_WORK is the fallback' law).
    path = _chunky_gcode(tmp_path, lines=2000)
    monkeypatch.setattr(fl, "TICK_CHECK", 8)
    monkeypatch.setattr(fl, "_clock", lambda: 0.0)
    monkeypatch.setattr(fl, "TICK_WORK", 64)
    hits = []
    fl.parse_first_layer(path, tick=lambda: hits.append(1))
    assert 20 <= len(hits) <= 40          # ~2000/64 count-driven yields


def test_fast_clock_never_ticks_under_count(monkeypatch, tmp_path):
    # A small file under the count ceiling on a real (fast) clock must
    # NOT regress to per-unit ticking: budget not expired, count not
    # reached -> zero yields.
    path = _chunky_gcode(tmp_path, lines=300)
    monkeypatch.setattr(fl, "TICK_CHECK", 8)
    hits = []
    fl.parse_first_layer(path, tick=lambda: hits.append(1))
    assert len(hits) <= 1                 # only a k=0 pass, at most


def _derived_setup(tmp_path):
    segs = fl.parse_first_layer(_chunky_gcode(tmp_path, lines=12000))
    gx = [50.0 * i for i in range(1, 7)]
    gy = [50.0 * i for i in range(1, 7)]
    polys = [[(0.0, 0.0), (350.0, 0.0), (350.0, 350.0), (0.0, 0.0)]]
    return segs, gx, gy, polys


def test_derived_masks_identical_across_pacing_regimes(monkeypatch, tmp_path):
    # Cost-equivalence pins: every pacing regime — no tick, yield on
    # every check, time-paced by a slow clock, count-fallback — must
    # produce byte-identical masks and info.
    segs, gx, gy, polys = _derived_setup(tmp_path)
    regimens = {
        "no-tick": {},
        "budget-0": {"TICK_CHECK": 8, "_clock": lambda: 0.0,
                     "TICK_BUDGET": 0.0},
        "time-paced": {"TICK_CHECK": 8, "_clock": _advancing_clock(0.0002)},
        "count-fallback": {"TICK_CHECK": 8, "_clock": lambda: 0.0,
                           "TICK_WORK": 64},
    }
    ref_fp, ref_hy, ref_info = fl.derived_masks(gx, gy, segs, polys, 12.0)
    for name, patches in regimens.items():
        with monkeypatch.context() as m:
            for attr, val in patches.items():
                m.setattr(fl, attr, val)
            fp, hy, info = fl.derived_masks(gx, gy, segs, polys, 12.0,
                                           tick=lambda: None)
        assert fp == ref_fp, name
        assert hy == ref_hy, name
        assert (info["cells"], info["islands"]) == \
            (ref_info["cells"], ref_info["islands"]), name


def test_module_clock_hooks_are_monotonic():
    # The pacing clock must be real wall time by default (importable
    # without klippy; tests monkeypatch fl._clock, nothing else).
    import time as _t
    assert fl._clock is _t.monotonic


# ---------------------------------------------------------------------
# Review-round pins (2026-12-08): parser laws that were implemented but
# not load-bearing, plus the by-object witness the klippy caller uses.
# ---------------------------------------------------------------------

def test_arc_without_e_is_travel(tmp_path):
    # E is not modal: firmware treats a G2/G3 with no E as a travel. The
    # old code marked such arcs as extruding, inventing contact.
    lines = [";LAYER_CHANGE", DEFINE, "G1 X0 Y0 F6000",
             "G2 X10 Y10 I10 J0", ";LAYER_CHANGE"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == []


def test_zero_extrusion_layer1_does_not_leak_layer2(tmp_path):
    # Two markers with no extrusion between: layer 1 is EMPTY. The old
    # boundary rule ('end only if started') handed layer 2's plastic to
    # the caller as layer 1 — a silent wrong mask, never an error.
    lines = [";LAYER_CHANGE", DEFINE, "G1 X0 Y0 F6000",
             ";LAYER_CHANGE", "G1 X10 Y0 E1.0 F1200", ";LAYER_CHANGE"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == []


def test_g90_restores_absolute_after_g91(tmp_path):
    lines = [";LAYER_CHANGE", DEFINE, "G1 X0 Y0 F6000", "G91",
             "G1 X10 Y0 E0.5 F1200", "G90",
             "G1 X50 Y0 E1.0 F1200"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0), (10.0, 0.0, 50.0, 0.0)]


def test_m82_restores_absolute_e(tmp_path):
    # After absolute E=1.0, a relative move, then M82: E0.5 is an E
    # DECREASE (not extruding). Without the M82 restore it would read as
    # a relative E>0 move and add a phantom segment.
    lines = [";LAYER_CHANGE", DEFINE, "G1 X0 Y0 E1.0 F1200",
             "M83", "G1 X10 Y0 E0.5 F1200",
             "M82", "G1 X20 Y0 E0.5 F1200"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0)]


def test_g92_e_reset_makes_absolute_extrusion_relative_to_reset(tmp_path):
    lines = [";LAYER_CHANGE", DEFINE, "G1 X0 Y0 F6000",
             "G1 X10 Y0 E1.0 F1200", "G92 E0",
             "G1 X20 Y0 E0.5 F1200"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(0.0, 0.0, 10.0, 0.0), (10.0, 0.0, 20.0, 0.0)]


def test_pre_marker_arc_tracks_position(tmp_path):
    # Start-gcode arcs are never emitted, but their endpoint moves the
    # tracked position — the next layer-1 move must start where the arc
    # ended, not at the pre-arc point.
    lines = ["G1 X10 Y10 F6000", "G2 X30 Y10 I10 J0 E2",
             ";LAYER_CHANGE", DEFINE,
             "G1 X35 Y10 E3 F1200", ";LAYER_CHANGE"]
    assert parse_first_layer(write_gcode(tmp_path, lines)) == \
        [(30.0, 10.0, 35.0, 10.0)]


def test_islands_default_is_conn8():
    assert len(islands({(0, 0), (1, 1)})) == 1


def test_island_bbox_margin_dilation_pinned(tmp_path):
    # island-bbox keeps a cell iff any island box EXPANDED BY MARGIN
    # covers it; the shipped mode dilates, so a margin-ring cell must be
    # kept. Every other island-bbox test used margin 0.
    segs = [(0.0, 0.0, 1.0, 0.0), (99.0, 0.0, 100.0, 0.0)]
    gx = gy = [0.0, 50.0, 100.0]
    polys = [[(-100.0, -100.0), (200.0, -100.0),
              (200.0, 200.0), (-100.0, 200.0)]]
    _, _, info = fl.derived_masks(gx, gy, segs, polys, 0.0)
    assert info["bbox_mem"][0][1] is False
    _, _, info_m = fl.derived_masks(gx, gy, segs, polys, 60.0)
    assert info_m["bbox_mem"][0][1] is True


def test_descending_lattice_is_rejected():
    # Indexing contract: masks follow the caller's lattice order. A
    # descending grid used to be silently re-sorted in one place and
    # indexed in another (wrong columns, no error).
    with pytest.raises(FirstLayerError):
        fl.derived_masks([100.0, 60.0, 20.0], [0.0, 50.0], [],
                         [[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]], 0.0)


def test_rasterize_and_buckets_tick_under_pressure(monkeypatch):
    # Direct per-phase pins: the derived_masks-level test could be
    # satisfied by other loops, leaving these two untested.
    monkeypatch.setattr(fl, "TICK_CHECK", 2)
    monkeypatch.setattr(fl, "TICK_WORK", 2)
    segs = [(0.0, 0.0, 10.0, 0.0)] * 10
    hits = []
    fl.rasterize(segs, [0.0, 50.0], [0.0, 50.0],
                 tick=lambda: hits.append(1))
    assert hits
    bucket_hits = []
    fl._seg_buckets(segs, [0.0, 50.0], [0.0, 50.0], 10.0,
                    tick=lambda: bucket_hits.append(1))
    assert bucket_hits


def test_membership_and_floor_loops_tick():
    # The polygon membership/floor passes run synchronously during
    # start_probe too; the pacer law applies to them (69-85 ms measured
    # un-ticked at 9x9 with 12 objects).
    poly = [(-100.0, -100.0), (200.0, -100.0),
            (200.0, 200.0), (-100.0, 200.0)]
    hits = []
    mem = mg.build_membership([0.0, 1.0], [0.0, 1.0], [poly],
                              tick=lambda: hits.append(1))
    assert len(hits) == 4
    floor_hits = []
    mg.ensure_min_coverage([row[:] for row in mem], [0.0, 1.0], [0.0, 1.0],
                           [poly], tick=lambda: floor_hits.append(1))
    assert floor_hits


def test_parse_stats_reports_started_objects(tmp_path):
    # The by-object witness: EXCLUDE_OBJECT_START names seen in the
    # captured layer-1 window. One name for a two-object file is the
    # sequential-print signature the klippy caller refuses.
    lines = [";LAYER_CHANGE",
             "EXCLUDE_OBJECT_DEFINE NAME=a POLYGON=[[0,0],[1,0],[1,1]]",
             "EXCLUDE_OBJECT_DEFINE NAME=b POLYGON=[[5,5],[6,5],[6,6]]",
             "EXCLUDE_OBJECT_START NAME=a",
             "G1 X0 Y0 F6000", "G1 X1 Y0 E1 F1200",
             ";LAYER_CHANGE"]
    stats = {}
    parse_first_layer(write_gcode(tmp_path, lines), stats=stats)
    assert stats["starts"] == frozenset({"a"})


def test_derived_masks_exposes_raster_cells_in_info():
    # probe-map core: the margin-0 raster contact set must travel in
    # info (the klippy layer must not recompute rasterize just to
    # classify core vs margin-ring — derivation cost is a safety law)
    gx = gy = [50.0, 100.0, 150.0, 200.0]
    segs = [(45.0, 50.0, 55.0, 50.0), (195.0, 200.0, 205.0, 200.0)]
    polys = [[[40.0, 40.0], [210.0, 40.0], [210.0, 210.0], [40.0, 210.0]]]
    fp0, _hy0, info0 = fl.derived_masks(gx, gy, segs, polys, 0.0)
    _fp1, _hy1, info1 = fl.derived_masks(gx, gy, segs, polys, 30.0)
    assert info0["raster_cells"] == info1["raster_cells"]   # margin-free
    assert set(info1["raster_cells"]) == {
        (r, c) for r in range(4) for c in range(4) if fp0[r][c]}
    assert set(info1["raster_cells"]) <= {
        (r, c) for r in range(4) for c in range(4) if _fp1[r][c]}
