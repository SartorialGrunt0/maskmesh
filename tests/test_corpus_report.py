"""Regression tests for the gcode DEFINE parser in scripts/corpus_report.py.

Real OrcaSlicer writes `NAME=... CENTER=x,y POLYGON=[[...]]`; the synthetic
corpus generator writes NAME directly followed by POLYGON. Both shapes must
parse — the strict regex matched zero objects on real files and the report
died in min() of an empty sequence.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import corpus_report  # noqa: E402


def _write(tmp_path, lines):
    p = tmp_path / "plate.gcode"
    p.write_text("\n".join(lines) + "\n")
    return str(p)


def test_real_orca_define_with_center(tmp_path):
    path = _write(tmp_path, [
        "; some comment",
        "EXCLUDE_OBJECT_DEFINE NAME=Spanner_-_Long_Spanner_3_.stl_id_0_copy_0"
        " CENTER=177.5,177.5 POLYGON=[[36.2683,278.386],[267.298,40.265],"
        "[314.13,64.0111]]",
    ])
    objs = corpus_report.objects_from_gcode(path)
    assert objs == [("Spanner_-_Long_Spanner_3_.stl_id_0_copy_0",
                     [[36.2683, 278.386], [267.298, 40.265],
                      [314.13, 64.0111]])]


def test_synthetic_define_without_center(tmp_path):
    path = _write(tmp_path, [
        "EXCLUDE_OBJECT_DEFINE NAME=wide_rect POLYGON=[[40.0,40.0],"
        "[260.0,40.0],[260.0,260.0],[40.0,260.0]]",
    ])
    objs = corpus_report.objects_from_gcode(path)
    assert objs == [("wide_rect", [[40.0, 40.0], [260.0, 40.0],
                                   [260.0, 260.0], [40.0, 260.0]])]


def test_multiple_objects_in_order(tmp_path):
    path = _write(tmp_path, [
        "EXCLUDE_OBJECT_DEFINE NAME=a.stl_id_0_copy_0 CENTER=1.0,2.0"
        " POLYGON=[[0.0,0.0],[1.0,0.0],[1.0,1.0]]",
        "G1 X10 Y10 E1 F1200",
        "EXCLUDE_OBJECT_DEFINE NAME=b.stl_id_1_copy_0 CENTER=3.0,4.0"
        " POLYGON=[[5.0,5.0],[6.0,5.0],[6.0,6.0]]",
    ])
    objs = corpus_report.objects_from_gcode(path)
    assert [name for name, _ in objs] == ["a.stl_id_0_copy_0",
                                          "b.stl_id_1_copy_0"]


# ------------------------------------------------ derived_masks (Phase 0)

GRID = [float(50 * i) for i in range(7)]        # 0..300, spacing 50
# Bar polygon spanning the whole bed edge with air in the middle: the
# U/bridge shadow. Footprint segments sit at y=25 -> nearest-grid row 1.
BAR = [[0.0, 0.0], [300.0, 0.0], [300.0, 50.0], [0.0, 50.0]]


def _footprint_segments():
    # foot at (0..50, 0..50) and foot at (250..300, 0..50): two islands
    return [(0.0, 25.0, 50.0, 25.0), (250.0, 25.0, 300.0, 25.0)]


def test_derived_masks_and_is_prunes_the_shadow():
    fp_mem, hybrid_mem, info = corpus_report.derived_masks(
        GRID, GRID, _footprint_segments(), [BAR], margin=0.0)
    # The shadow cell (row 1, col 2) sits inside the polygon but under NO
    # extruded plastic — kept by polygon mode, pruned by all three derived
    # modes here (the shadow lies between the two foot boxes). Feet survive.
    assert fp_mem[1][2] is False
    assert info["bbox_mem"][1][2] is False
    assert hybrid_mem[1][2] is False
    assert hybrid_mem[1][0] and hybrid_mem[1][6]      # feet survive
    # polygon mode's view of the same bar: rows 0 and 1, all 7 cols
    assert sum(1 if 0 <= y <= 50 else 0 for y in GRID) * 7 == 14
    assert info["islands"] == 2


def test_island_bbox_keeps_more_than_footprint_on_connected_shapes():
    # The spanner family, small: ONE connected diagonal contact — the box
    # around it is the whole square, occupancy is just the diagonal. This
    # pins WHY island-bbox is the lossy description of footprint.
    segs = [(0.0, 0.0, 300.0, 300.0)]
    fp_mem, _, info = corpus_report.derived_masks(GRID, GRID, segs, [BAR],
                                                  margin=0.0)
    assert info["islands"] == 1
    assert info["bbox_mem"][0][6] is True      # box corner: no plastic there
    assert fp_mem[0][6] is False               # occupancy knows it


def test_footprint_margin_dilates_from_segments_not_boxes():
    # Margin is distance-to-extrusion dilation: a point 25 mm from a foot
    # END is captured by margin 26 but stays beyond a 10 mm margin; and it
    # never resurrects shadow cells that are far from any plastic.
    segs = _footprint_segments()
    tight, _, _ = corpus_report.derived_masks(GRID, GRID, segs, [BAR], 10.0)
    loose, _, _ = corpus_report.derived_masks(GRID, GRID, segs, [BAR], 26.0)
    assert tight[1][2] is False and loose[1][2] is False   # (100,50): 55.9mm
    assert loose[0][1] is True                             # (50,0): 25mm to end
    assert tight[0][1] is True                             # (50,0) shares the
    # y=25 territory boundary with the foot line: the exact raster marks it
    # at ANY margin (conservative tie rule), independent of dilation.


def test_derived_masks_guard_counts_contact_outside_projection():
    # Contact extruded OUTSIDE the object polygon (purge/brim case):
    # counted for the guard, and hybrid keeps nothing there.
    segs = _footprint_segments() + [(0.0, 250.0, 300.0, 250.0)]
    _, hybrid_mem, info = corpus_report.derived_masks(
        GRID, GRID, segs, [BAR], margin=0.0)
    assert info["outside"] == 7            # the far row's cells
    assert not any(hybrid_mem[5])          # AND prunes it entirely


def test_derived_column_honors_fixed_margin(tmp_path):
    # Review finding: --margin used to be silently ignored by derived
    # modes (auto always). Fixed 0 with a 2-cell contact hits the
    # full-grid floor; fixed 30 keeps a margin ring instead.
    path = _write(tmp_path, [
        ";LAYER_CHANGE", "G1 X0 Y20 F6000", "G1 X50 Y20 E1 F1200",
        ";LAYER_CHANGE", "G1 X0 Y0 F6000"])
    col0 = corpus_report._derived_column(path, GRID, GRID, [BAR],
                                         "footprint", fixed=0.0)
    col30 = corpus_report._derived_column(path, GRID, GRID, [BAR],
                                          "footprint", fixed=30.0)
    assert "FLOOR->full-grid" in col0        # 2 cells, zero-margin no-op
    assert "FLOOR" not in col30              # ring keeps >= 3


def test_derived_floor_grows_margin_before_full_grid(tmp_path):
    # Review finding: the instrument used to report FLOOR->full-grid on
    # the first kept<3; the shipped rule grows margin x1.5 (up to 3x)
    # first. Auto margin here is 25 (spacing 50); a 1 mm contact needs
    # two growth steps (37.5 -> 56.25) to reach the 4-neighbours.
    path = _write(tmp_path, [
        ";LAYER_CHANGE", "G1 X50 Y50 F6000", "G1 X51 Y50 E1 F1200",
        ";LAYER_CHANGE", "G1 X0 Y0 F6000"])
    col = corpus_report._derived_column(path, GRID, GRID, [BAR], "footprint")
    assert "+margin x2.25" in col and "FLOOR" not in col


def test_conditioning_flags_singletons():
    mem = [[0] * 7 for _ in range(7)]
    mem[0][0], mem[0][1], mem[3][3] = 1, 1, 1
    assert corpus_report._conditioning(mem) == 1     # singleton row AND cols
    mem[3][3] = 0                                    # cols 0/1 still singletons
    assert corpus_report._conditioning(mem) == 1
    mem[1][0] = 1                                    # fix col0
    mem[1][1] = 1                                    # fix col1
    assert corpus_report._conditioning(mem) == 2
