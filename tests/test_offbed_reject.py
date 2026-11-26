"""Off-bed polygon rejection (pre-Trident hardening).

A polygon whose bounding box misses the lattice box (expanded by the
margin) cannot contribute any cell; letting it through means the
min-coverage floor force-keeps a garbage corner cell for geometry that
isn't on the probed bed at all (real risk: stale polygons from a
previous print's EXCLUDE_OBJECT defines, coordinate typos).
Fail-loud policy: the CALLER must disable masking and say so — this
predicate is the exact, cheap test (a polygon touching the box has a
bounding box that intersects it, so there are no false rejections).
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mask_geometry import polygons_outside_lattice  # noqa: E402

XS = [30.0 + 40.0 * i for i in range(7)]   # 30..270
YS = XS


def test_fully_beyond_max_is_outside():
    assert polygons_outside_lattice(XS, YS, [[[400, 400], [450, 400],
                                              [450, 450], [400, 400 + 50]]])


def test_fully_below_min_is_outside():
    assert polygons_outside_lattice(XS, YS, [[[-5, -5], [10, -5],
                                              [10, 5], [-5, 5]]], margin=0)


def test_partially_inside_is_not_outside():
    assert not polygons_outside_lattice(XS, YS, [[[260, 260], [290, 260],
                                                   [290, 290],
                                                   [260, 290]]])


def test_margin_dilation_saves_near_miss():
    # bbox starts 272 > 270, but margin 5 expands the lattice box
    poly = [[[272, 100], [290, 100], [290, 130], [272, 130]]]
    assert polygons_outside_lattice(XS, YS, poly, margin=0)
    assert not polygons_outside_lattice(XS, YS, poly, margin=5.0)


def test_diagonal_band_crossing_corner_is_not_outside():
    # vertices all outside, bbox intersects: must NOT be rejected
    assert not polygons_outside_lattice(XS, YS, [[[250, 250], [400, 250],
                                                   [400, 260], [260, 260],
                                                   [260, 400], [250, 400]]])


def test_no_polygons_is_not_outside():
    assert not polygons_outside_lattice(XS, YS, [])
