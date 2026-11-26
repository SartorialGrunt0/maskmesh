"""mask_margin derived from lattice spacing, not a fixed mm value.

A fixed margin is a fraction of ONE CELL that changes with every print
(the adaptive lattice is bbox-derived), so edge-capture decisions become
luck of sub-cell placement — proven on real slices (cone: its 8 ring
points sat 4.1mm outside the rim edge, missed by a 2mm margin, kept by
5mm). Rule: margin = min(factor * d, cap) with d the max adapted probe
spacing; an explicit config margin overrides and wins untouched.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from mask_geometry import derive_margin  # noqa: E402


def test_square_lattice_uses_spacing():
    xs = [30.0 + 40.0 * i for i in range(7)]
    assert derive_margin(xs, xs) == 20.0        # 0.5 * 40


def test_non_square_lattice_uses_wider_axis():
    xs = [0.0, 75.0, 150.0, 225.0, 300.0]        # spacing 75
    ys = [0.0, 25.0, 50.0, 75.0]                 # spacing 25
    assert derive_margin(xs, ys, cap=100.0) == 37.5   # 0.5*75, not 0.5*25


def test_cap_binds_on_coarse_lattices():
    xs = [0.0, 80.0, 160.0]                      # spacing 80 -> 40 uncapped
    assert derive_margin(xs, xs) == 25.0         # default cap 25


def test_cap_can_be_raised_or_lowered():
    xs = [0.0, 80.0, 160.0]
    assert derive_margin(xs, xs, cap=50.0) == 40.0
    assert derive_margin(xs, xs, cap=10.0) == 10.0


def test_factor_override():
    xs = [30.0 + 40.0 * i for i in range(7)]
    assert derive_margin(xs, xs, factor=0.25) == 10.0


def test_degenerate_single_axis_still_measures_other():
    xs = [100.0]                                  # 1 x N lattice
    ys = [0.0, 50.0, 100.0]
    assert derive_margin(xs, ys) == 25.0


def test_zero_spacing_axis_does_not_zero_the_healthy_axis():
    xs = [100.0, 100.0, 100.0]                    # zero-span x axis
    ys = [0.0, 50.0, 100.0]
    assert derive_margin(xs, ys) == 25.0          # y's spacing decides


def test_all_axes_degenerate_gives_zero():
    xs = [100.0, 100.0, 100.0]
    ys = [50.0, 50.0, 50.0]
    assert derive_margin(xs, ys) == 0.0
