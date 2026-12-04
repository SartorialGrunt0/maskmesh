"""Jinja-render pins for the shipped wrapper macro.

Not text greps: the macro body is RENDERED under klipper's own Jinja
environment (jinja2.Environment('{%', '%}', '{', '}') — gcode_macro.py),
so the ADAPTIVE opt-in gate and verbatim forwarding are pinned as
BEHAVIOR at the template layer, which battery S15's spelling greps
cannot reach. jinja2 ships with klipper; CI installs it for tests.
"""
import os
import re

import pytest

jinja2 = pytest.importorskip("jinja2", reason="klipper's own jinja env")

CFG = os.path.join(os.path.dirname(__file__), "..",
                   "cfg", "mask_mesh_settings.cfg")


def _macro_body():
    """gcode: block of [gcode_macro BED_MESH_CALIBRATE], dedented."""
    text = open(CFG).read()
    m = re.search(
        r"\[gcode_macro BED_MESH_CALIBRATE\]\n"
        r"rename_existing: _BED_MESH_CALIBRATE\ngcode:\n"
        r"((?:  [^\n]*\n?)+)", text)
    assert m, "shipped cfg lost its BED_MESH_CALIBRATE wrapper macro"
    lines = [l[2:] if l.startswith("  ") else l
             for l in m.group(1).splitlines()]
    return "\n".join(lines)


def _render(params, enable=True, objs=None):
    printer = {"mask_mesh": {"enable": enable}}
    if objs is not None:
        printer["exclude_object"] = {"objects": objs}
    env = jinja2.Environment('{%', '%}', '{', '}')
    tpl = env.from_string(_macro_body())
    return tpl.render(params=params, printer=printer)


def test_body_has_no_jinja_comments():
    # klipper's delimiters pass {# #} through to the command parser
    body = _macro_body()
    assert "{#" not in body and "#}" not in body


def test_bare_calibrate_renders_stock_forward():
    out = _render({}, enable=True, objs=[])
    assert "_BED_MESH_CALIBRATE" in out
    # zero-touch forwarding (rig incident 2026-12-04: staging ran on
    # EVERY calibrate, so a stale garbage object could raise and break
    # stock meshing — a bare call must never touch MaskMesh at all)
    assert "MASKMESH_SET" not in out
    assert "ADAPTIVE" not in out       # no injection, period


def test_bare_calibrate_immune_to_stale_objects():
    # double-wrapped (garbage) polygons sitting in exclude_object state
    # from an interrupted print must not reach the ring validator on a
    # bare calibrate
    junk = [{"polygon": [[[0.0, 0.0], [1.0, 1.0], [2.0, 2.0]]]}]
    out = _render({}, enable=True, objs=junk)
    assert "MASKMESH_SET" not in out
    assert "_BED_MESH_CALIBRATE" in out


def test_adaptive_captures_live_polygons():
    objs = [{"polygon": [[10.0, 10.0], [40.0, 10.0], [40.0, 40.0]]}]
    out = _render({"ADAPTIVE": "1"}, enable=True, objs=objs)
    assert "10.0" in out and "_BED_MESH_CALIBRATE" in out


def test_adaptive0_forwards_verbatim_no_raise():
    out = _render({"ADAPTIVE": "0"}, enable=True, objs=[])
    assert 'ADAPTIVE="0"' in out


def test_forward_line_never_injects_adaptive():
    # whatever params the user gives, the renamed command receives
    # ONLY what they typed
    for params in ({"PROFILE": "default"}, {"METHOD": "iterative"},
                   {"ADAPTIVE": "2"}):
        out = _render(params, enable=True, objs=[])
        fwd = [l for l in out.splitlines() if "_BED_MESH_CALIBRATE" in l]
        assert fwd
        for l in fwd:
            injected = [t for t in l.split() if "=" in t]
            for token in injected:
                key = token.split("=", 1)[0]
                assert key in params, (params, l)


def test_optout_silences_the_raise_gate():
    # mask_enable False: the macro's raise branch stays behind the
    # enable check; rendering must not attempt exclude_object access
    out = _render({"ADAPTIVE": "1"}, enable=False, objs=None)
    assert "MASKMESH_SET POLYGONS='[]'" in out
