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
