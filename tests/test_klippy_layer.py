"""Klippy-layer pins for mask_mesh.py (fake printer, no klippy import).

These pin the code-review fix batch:
  - zero-reference tail handled by INTEGER mode compare (ZrefMode is a
    plain int-constant class; str().endswith('PROBE') was always False)
  - round beds (is_round) disable masking loudly
  - seam failures raise printer.config_error (Printer has no .config)
  - MASKMESH_SET validates polygons (empty rings crashed mid-calibrate)
  - polygons cleared after each calibrate: no silent stale mask on
    direct _BED_MESH_CALIBRATE calls
  - MASKMESH_SET/masking follows LIVE exclude_object state (stock-
    adaptive parity), falling back to explicitly-set polygons
  - status reports the LAST completed calibrate, not the live plan
    slot that finalize clears
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "klippy"))

import mask_mesh as mm_mod  # noqa: E402

ZREF_DISABLED, ZREF_IN_MESH, ZREF_PROBE = 0, 1, 2

SQUARE = json.dumps([[[60.0, 60.0], [120.0, 60.0],
                      [120.0, 120.0], [60.0, 120.0], [60.0, 60.0]]])


class _Err(Exception):
    pass


class FakePrinter:
    config_error = _Err

    def __init__(self, bed_mesh=None, exclude=None, vsd=None):
        self.objects = {'gcode': FakeGcode()}
        if bed_mesh is not None:
            self.objects['bed_mesh'] = bed_mesh
        if exclude is not None:
            self.objects['exclude_object'] = exclude
        if vsd is not None:
            self.objects['virtual_sdcard'] = vsd
        self.handlers = {}

    def lookup_object(self, name, default=None):
        return self.objects.get(name, default)

    def add_object(self, name, obj):
        self.objects[name] = obj

    def register_event_handler(self, ev, cb):
        self.handlers[ev] = cb

    def get_reactor(self):
        # mirrors klippy.py:43 — a METHOD returning a reactor object,
        # so product code that misuses it (getattr without calling)
        # fails here exactly as it fails on the printer
        return FakeReactor()


class FakeReactor:
    pauses = 0                     # class-level: get_reactor() is fresh per call

    NOW = 0.0                      # mirrors Reactor.NOW (member-kind law)

    def monotonic(self):
        return 0.0

    def pause(self, waketime):
        FakeReactor.pauses += 1


class FakeGcode:
    def __init__(self):
        self.msgs = []

    def register_command(self, name, cb, desc=None):
        pass

    def respond_info(self, msg):
        self.msgs.append(msg)


class FakeVsd:
    """virtual_sdcard surface mask_mesh reads: the status file_path key
    (klipper's own get_status shape)."""

    def __init__(self, file_path=None):
        self.file_path = file_path

    def get_status(self, eventtime=None):
        return {"file_path": self.file_path}


class FakeGcmd(dict):
    """Klipper's extended-params gcmd surface, minimally (respond_info
    captures for status-line pins)."""

    def get(self, key, default=None):
        return dict.get(self, key, default)

    def get_int(self, key, default=0):
        return int(dict.get(self, key, default))

    def get_float(self, key, default=0.0):
        return float(dict.get(self, key, default))

    def error(self, msg):
        raise _Err(msg)

    def respond_info(self, msg):
        self.setdefault('_responses', []).append(msg)


class FakeProbeHelper:
    def __init__(self):
        self.points = None

        def _unused(*args):
            raise AssertionError("finalize_callback not wired")
        self.finalize_callback = _unused

    def update_probe_points(self, points, min_points):
        self.points = [tuple(p) for p in points]


class FakeProbeManager:
    def __init__(self, xs, ys, zref_mode=ZREF_DISABLED, zero_ref_pos=None,
                 is_round=False):
        self.base = [(x, y) for y in ys for x in xs]  # row-major
        self.zref_mode = zref_mode
        self.zero_ref_pos = zero_ref_pos
        self.is_round = is_round
        self.substitutes = {}
        self.probe_helper = FakeProbeHelper()

    def generate_points(self, mesh_config, mesh_min, mesh_max, radius,
                        origin, probe_method="automatic"):
        return None

    def get_base_points(self):
        return self.base

    def get_zero_ref_mode(self):
        return self.zref_mode

    def get_zero_ref_pos(self):
        return self.zero_ref_pos

    def get_substitutes(self):
        return self.substitutes

    def start_probe(self, gcmd):
        self.probing = True


def _serpentine(base, xs, ys):
    """Stock get_std_path order: alternate rows reversed, ref tail
    appended when mode == PROBE."""
    path = []
    rev = False
    for y in ys:
        row = [(x, y) for x in (reversed(xs) if rev else xs)]
        path.extend(row)
        rev = not rev
    return path


class FakeBedMesh:
    def __init__(self, pm, adaptive_ok=True, printer=None):
        self.probe_mgr = pm
        self.bmc = self
        self._adaptive_ok = adaptive_ok
        self._printer = printer      # wired by make(); stock-shape gate
        self.finalized = []          # what the (shimmed) callback received
        self.last_offsets = None

    def update_config(self, gcmd):
        return None

    def set_adaptive_mesh(self, gcmd):
        # mirror stock bed_mesh.py:453-462 (fe4eb865): ADAPTIVE required,
        # then [exclude_object] present, then objects non-empty. The gate
        # mask_mesh trusts for "adaptive was asked AND stock agreed" —
        # a fake that ignores gcmd cannot pin the opt-in law.
        if not gcmd.get_int('ADAPTIVE', 0):
            return False
        exc = (self._printer.lookup_object('exclude_object', None)
               if self._printer else None)
        if exc is None:
            return False
        if not exc.get_status().get('objects', []):
            return False
        return self._adaptive_ok

    def probe_finalize(self, positions):
        self.finalized.append(positions)


class FakeBedMeshV13(FakeBedMesh):
    """klipper v0.13+: probe.py calls finalize_callback(offsets, results)
    and bed_mesh.probe_finalize takes (offsets, positions)."""

    def probe_finalize(self, offsets, positions):
        self.last_offsets = offsets
        self.finalized.append(positions)


class FakeExclude:
    def __init__(self, objects=None):
        self.objects = objects or []

    def get_status(self, eventtime=None):
        return {"objects": self.objects}


class FakeConfig:
    def __init__(self, printer, options=None):
        self.printer = printer
        self.options = options or {}

    def get_printer(self):
        return self.printer

    def getboolean(self, key, default):
        return self.options.get(key, default)

    def getfloat(self, key, default, **kw):
        return self.options.get(key, default)

    def getchoice(self, key, choices, default=None, **kw):
        # klipper contract: unknown value = config error; absent = default
        if key not in self.options:
            return default
        val = self.options[key]
        if val not in choices:
            raise self.printer.config_error(
                "Option '%s' in section 'mask_mesh' is not a valid choice"
                % key)
        return val


XS = [50.0, 100.0, 150.0, 200.0]
YS = XS


def make(enabled=True, zref_mode=ZREF_DISABLED, zero_ref_pos=None,
         is_round=False, adaptive_ok=True, exclude=None, options=None,
         v13=False, gcode_file=None):
    pm = FakeProbeManager(XS, YS, zref_mode=zref_mode,
                          zero_ref_pos=zero_ref_pos, is_round=is_round)
    cls = FakeBedMeshV13 if v13 else FakeBedMesh
    bmc = cls(pm, adaptive_ok=adaptive_ok)
    printer = FakePrinter(bed_mesh=FakeWrap(bmc), exclude=exclude,
                          vsd=FakeVsd(gcode_file or None)
                          if gcode_file is not None else None)
    bmc._printer = printer   # stock-shape fakes see the printer too
    # klippy reality: ProbePointsHelper stores the BOUND finalize cb
    pm.probe_helper.finalize_callback = bmc.probe_finalize  # pyright: ignore[reportAttributeAccessIssue]
    opts = dict(options or {})
    opts.setdefault('mask_enable', enabled)
    cfg = FakeConfig(printer, opts)
    mm = mm_mod.MaskMesh(cfg)
    mm._handle_connect()
    return mm, pm, bmc


class FakeWrap:
    """bed_mesh lookup_object surface: only .bmc is used."""

    def __init__(self, bmc):
        self.bmc = bmc


# ---------------------------------------------------------------------
# zero-reference handling


def test_zref_probe_tail_appended_to_masked_path():
    mm, pm, bmc = make(zref_mode=ZREF_PROBE, zero_ref_pos=[250.0, 250.0])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)  # stock path
    pm.generate_points = lambda *a, **k: None
    # route through the installed wrapper:
    mm._apply_mask(pm)
    issued = pm.probe_helper.points
    assert len(issued) < len(pm.base)          # masking actually engaged
    assert issued[-1] == (250.0, 250.0)        # ref tail present, ONCE
    assert [p for p in issued if p == (250.0, 250.0)].__len__() == 1


def test_zref_probe_finalize_gets_full_grid_plus_ref():
    mm, pm, bmc = make(zref_mode=ZREF_PROBE, zero_ref_pos=[250.0, 250.0])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    probed = [mm_mod._ProbedPoint(x, y, 0.5)
              for x, y in pm.probe_helper.points]
    shim_cb = pm.probe_helper.finalize_callback
    shim_cb(probed)
    got = bmc.finalized[-1]
    assert len(got) == len(pm.base) + 1        # full grid + ref tail
    assert (got[-1].bed_x, got[-1].bed_y) == (250.0, 250.0)


def test_zref_disabled_no_tail():
    mm, pm, bmc = make(zref_mode=ZREF_DISABLED)
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    assert len(pm.probe_helper.points) < len(pm.base)


def test_finalize_shim_v13_two_arg_callback():
    # klipper v0.13+ probe.py: finalize_callback(probe_offsets, results)
    mm, pm, bmc = make(v13=True)
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    # v0.13 truth: probe_session.pull_probed_results() returns
    # homing.probing_move() positions — plain [x, y, z] LISTS, not
    # objects (live crash 2026-11-26: 'list' has no attribute 'bed_z')
    probed = [[x, y, 0.5] for x, y in pm.probe_helper.points]
    pm.probe_helper.finalize_callback((0.0, 0.0, 0.0), probed)
    assert bmc.last_offsets == (0.0, 0.0, 0.0)      # untouched passthrough
    got = bmc.finalized[-1]
    assert len(got) == len(pm.base)                  # expanded to full grid
    # container-type parity: bed_mesh v0.13 maps p[0], p[1], p[2]
    assert all(isinstance(p, list) and len(p) == 3 for p in got)


def test_finalize_shim_v13_passthrough_unmasked():
    mm, pm, bmc = make(v13=True)
    probed = [[x, y, 0.5] for x, y in pm.base]
    pm.probe_helper.finalize_callback((1.0, 2.0, 3.0), probed)
    assert bmc.last_offsets == (1.0, 2.0, 3.0)
    assert bmc.finalized[-1] is probed               # identity passthrough


def test_finalize_shim_pre_v13_namedtuple_results():
    # Real pre-v0.13 shape (klipper 29d4ec2, virtual-printer rig): the
    # session appends manual_probe `probe_result` NAMEDTUPLES — a tuple
    # subclass — and that revision's bed_mesh.probe_finalize reads
    # p.bed_x. An isinstance(p, (list, tuple)) form test therefore misreads
    # them as v0.13 position lists, the splice emits plain lists, and the
    # calibrate dies AFTER all probing is paid for
    # (AttributeError: 'list' object has no attribute 'bed_x').
    from collections import namedtuple
    # real manual_probe shape: six fields, not three
    probe_result = namedtuple(
        'probe_result', ['bed_x', 'bed_y', 'bed_z',
                         'test_x', 'test_y', 'test_z'])
    probe_result.__new__.__defaults__ = (0.0, 0.0, 0.0)
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    probed = [probe_result(x, y, 0.5)
              for x, y in pm.probe_helper.points]
    pm.probe_helper.finalize_callback(probed)
    got = bmc.finalized[-1]
    assert len(got) == len(pm.base)
    # this is exactly stock's read: round(p.bed_x, 2)
    assert all(round(p.bed_x, 2) is not None for p in got)
    assert all(p.bed_z == 0.5 for p in got)


# ---------------------------------------------------------------------
# round beds


def test_round_bed_disables_masking_loudly(caplog):
    import logging
    with caplog.at_level(logging.INFO):
        mm, pm, bmc = make(is_round=True)
        mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
        mm._adaptive = True
        pm.probe_helper.points = _serpentine(pm.base, XS, YS)
        mm._apply_mask(pm)
    assert pm.probe_helper.points == _serpentine(pm.base, XS, YS)  # full
    assert "round" in caplog.text.lower()
    assert mm._last_run and not mm._last_run['masked']
    assert "round" in mm._last_run['reason'].lower()
    # round-3: kept==total pinned PER PATH — a round-bed-only kept=0
    # regression is the exact round-2 symptom and stayed GREEN on the
    # shared default alone
    assert mm._last_run['kept'] == mm._last_run['total'] == len(pm.base)


def test_disable_reasons_surface_in_status():
    # every unmasked (native adaptive bbox) fallback must answer "why was
    # nothing masked?" through MASKMESH_STATUS, not just the log
    def status_text(mm):
        g = FakeGcmd()
        mm.cmd_MASKMESH_STATUS(g)
        return "".join(g.get('_responses') or [])

    mm, pm, bmc = make(is_round=True)
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    assert "round" in status_text(mm).lower()

    mm2, pm2, _ = make(adaptive_ok=False)
    mm2.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm2._adaptive = False
    pm2.probe_helper.points = _serpentine(pm2.base, XS, YS)
    mm2._apply_mask(pm2)
    assert "non-adaptive" in status_text(mm2)


# ---------------------------------------------------------------------
# fail-loud seam errors must use printer.config_error (has no .config)


def test_seam_error_uses_config_error(monkeypatch):
    # bed_mesh absent entirely, enable=True -> config_error, not AttributeError
    printer = FakePrinter(bed_mesh=None)
    cfg = FakeConfig(printer, {'mask_enable': True})
    mm = mm_mod.MaskMesh(cfg)
    with pytest.raises(_Err):
        mm._handle_connect()


def test_foreign_wrapper_detected_raises_config_error():
    pm = FakeProbeManager(XS, YS)
    bmc = FakeBedMesh(pm)
    bmc.update_config = lambda gcmd: None       # instance-dict shadow
    printer = FakePrinter(bed_mesh=FakeWrap(bmc))
    mm = mm_mod.MaskMesh(FakeConfig(printer))
    with pytest.raises(_Err):
        mm._handle_connect()


# ---------------------------------------------------------------------
# MASKMESH_SET validation


@pytest.mark.parametrize("raw", ["[[]]", "[[[1,2]]]", "not json",
                                 '[[[1,2],[3,4]]]', '[[1,2,3]]', '{"a":1}'])
def test_maskmesh_set_rejects_bad_polygons(raw):
    mm, pm, bmc = make()
    with pytest.raises(_Err):
        mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=raw))


def test_maskmesh_set_empty_clears():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS="[]"))
    assert mm._polygons == []


def test_maskmesh_set_accepts_valid():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    assert mm._polygons


# ---------------------------------------------------------------------
# stale state + live parity


def test_polygons_cleared_after_calibrate():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    probed = [mm_mod._ProbedPoint(x, y, 0.5)
              for x, y in pm.probe_helper.points]
    pm.probe_helper.finalize_callback(probed)
    assert mm._polygons == []                  # no stale carry-over


def test_live_objects_win_over_stale_set():
    live = json.dumps([[[150.0, 150.0], [200.0, 150.0],
                        [200.0, 200.0], [150.0, 200.0], [150.0, 150.0]]])
    exc = FakeExclude([{"name": "A", "polygon": json.loads(live)[0]}])
    mm, pm, bmc = make(exclude=exc)
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))   # stale, top-left
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    # every kept point must be near the LIVE object (>=125 on both axes),
    # not the stale one (<125)
    assert all(not (50.0 <= x <= 125.0 and 50.0 <= y <= 125.0)
               for x, y in pm.probe_helper.points)  # no stale cells
    inside = sum(1 for x, y in pm.probe_helper.points
                 if 130.0 <= x <= 220.0 and 130.0 <= y <= 220.0)
    assert inside >= 2                           # mask followed live state


# ---------------------------------------------------------------------
# status


def test_status_reports_last_completed_calibrate():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    probed = [mm_mod._ProbedPoint(x, y, 0.5)
              for x, y in pm.probe_helper.points]
    n_masked = len(pm.probe_helper.points)
    pm.probe_helper.finalize_callback(probed)
    st = mm.get_status(0)
    assert st['masked'] is True                  # finalize cleared _plan
    assert st['kept'] == n_masked
    assert st['total'] == len(pm.base)


def test_kept_every_cell_passthrough():
    big = json.dumps([[[-100.0, -100.0], [500.0, -100.0],
                       [500.0, 500.0], [-100.0, 500.0], [-100.0, -100.0]]])
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=big))
    mm._adaptive = True
    stock = _serpentine(pm.base, XS, YS)
    pm.probe_helper.points = stock
    mm._apply_mask(pm)
    assert pm.probe_helper.points == stock       # untouched
    # fail-loud law: EVERY unmasked outcome explains itself in status
    run = mm._last_run
    assert run and not run['masked']
    assert run['kept'] == run['total'] > 0
    assert run.get('reason')


# ---------------------------------------------------------------------
# round-2 pins: calibrate-boundary anchoring + honest grid numbers

def test_start_probe_wrapper_applies_mask():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    pm.start_probe(FakeGcmd())            # via the installed wrapper
    assert pm.probing                        # stock probe session started
    assert len(pm.probe_helper.points) < len(pm.base)
    assert mm._last_run and mm._last_run['masked'] is True


def test_dump_path_leaves_last_run_intact():
    # bed_mesh dump: update_config + generate_points, NEVER start_probe
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    probed = [mm_mod._ProbedPoint(x, y, 0.5)
              for x, y in pm.probe_helper.points]
    pm.probe_helper.finalize_callback(probed)
    truth = dict(mm._last_run)
    bmc.update_config(FakeGcmd())
    pm.generate_points(None, None, None, None, None)
    assert mm._last_run == truth           # diagnostics cannot clobber
    assert mm._plan is None


def test_get_status_exposes_reason():
    mm, pm, bmc = make(is_round=True)
    mm._adaptive = True
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._apply_mask(pm)
    st = mm.get_status(0.0)
    assert 'round bed' in st['reason']
    assert st['masked'] is False


def test_disable_paths_report_real_totals():
    for name, setup in (('scan', lambda mm, pm: setattr(mm, '_scan_method', True)),
                        ('manual', lambda mm, pm: setattr(mm, '_manual_method', True)),
                        ('substitutes', lambda mm, pm: pm.substitutes.update({'r': []}))):
        mm, pm, bmc = make()
        mm._adaptive = True
        setup(mm, pm)
        mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
        mm._apply_mask(pm)
        assert mm._last_run['total'] == len(pm.base), name
        assert mm._last_run['kept'] == len(pm.base), name
        assert mm._last_run['reason'], name
        assert mm.get_status(0.0)['reason'], name


def test_grid_too_small_reports_real_total():
    mm, pm, bmc = make()
    pm.base = pm.base[:2]
    mm._adaptive = True
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._apply_mask(pm)
    assert mm._last_run['total'] == 2
    assert mm._last_run['kept'] == 2


def test_lt3_kept_records_kept_not_zero():
    mm, pm, bmc = make(options={'mask_margin': 0.0})
    tiny = json.dumps([[[99.0, 99.0], [101.0, 99.0], [101.0, 101.0],
                       [99.0, 101.0], [99.0, 99.0]]])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=tiny))
    mm._adaptive = True
    mm._apply_mask(pm)
    run = mm._last_run
    assert run['masked'] is False
    assert run['total'] == len(pm.base)
    # kept counts PROBES (every cell); the SELECTED count lives in the
    # reason text only (round-2: kept=1 while the reason claimed the whole
    # grid was probed contradicted the universal kept=actually-probed law)
    assert run['kept'] == run['total']
    assert run['reason'].startswith("mask selected 1 cells (<3)")
    # L5: the disable WORDING is pinned, not just its prefix - a
    # regression back to 'full grid probed' must fail here (wording law)
    assert run['reason'].endswith("native adaptive bbox probed, every"
                                  " cell measured")


def test_mismatch_kept_counts_real_probes():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    assert mm._plan
    full = [mm_mod._ProbedPoint(x, y, 0.5)
            for x, y in _serpentine(pm.base, XS, YS)]
    pm.probe_helper.finalize_callback(full)   # scan-style count mismatch
    assert mm._last_run['masked'] is False
    assert mm._last_run['kept'] == len(full)


def test_polygons_source_order_is_a_unit_pin_not_a_flow():
    # SELECTION-ORDER unit pin ONLY: _adaptive True + empty live list is
    # UNREACHABLE via any calibrate on stock (set_adaptive_mesh needs a
    # non-empty live list, bed_mesh.py:453-462), so MASKMESH_SET polygons
    # never actually drive masking on stock — configuration.md/README say
    # exactly this (round-2 R2-F2: the old name sold this as a flow).
    exc = FakeExclude([])   # [exclude_object] present, no objects yet
    mm, pm, bmc = make(exclude=exc)
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)
    assert mm._last_run['masked'] is True


def test_disabled_config_explains_itself_in_status():
    # production CANNOT reach _apply_mask when disabled (start_probe is
    # never wrapped), so the documented reason must come from the
    # reachable surfaces: get_status and MASKMESH_STATUS.
    mm, pm, bmc = make(enabled=False)
    st = mm.get_status(0.0)
    assert st['masked'] is False
    assert st['reason'] == 'mask_enable is False (stock meshing)'
    g = FakeGcmd()
    mm.cmd_MASKMESH_STATUS(g)
    text = "".join(g.get('_responses') or [])
    assert "\u2014 mask_enable is False (stock meshing)" in text


def test_disabled_never_wraps_start_probe():
    # why the OLD test shape was fiction: disabling installs NO masking
    # hook at all; a direct _apply_mask call tested an unreachable path.
    mm, pm, bmc = make(enabled=False)
    assert 'start_probe' not in pm.__dict__
    assert mm._last_run is None


# ---------------------------------------------------------------------
# the ADAPTIVE gate, behaviorally (PR #5 headline claim)

def test_adaptive_gate_bare_calibrate_stays_stock():
    # battery S15 can only grep ONE spelling of the old injection; this
    # pins the PROPERTY: stock's verdict drives masking, and a bare
    # calibrate leaves the full grid untouched with a truthful reason
    # and an honest kept count (kept = cells ACTUALLY probed).
    mm, pm, bmc = make()
    stock = _serpentine(pm.base, XS, YS)
    pm.probe_helper.points = stock
    bmc.update_config(FakeGcmd(METHOD='automatic'))
    bmc.set_adaptive_mesh(FakeGcmd())          # bare: stock says no
    assert mm._adaptive is False
    assert mm._adaptive_requested is False
    pm.start_probe(FakeGcmd())
    assert pm.probe_helper.points == stock     # untouched
    run = mm._last_run
    assert run['masked'] is False
    assert 'non-adaptive' in run['reason']
    assert run['kept'] == run['total'] == len(pm.base)


def test_adaptive_gate_masks_when_requested():
    poly = json.loads(SQUARE)[0]
    exc = FakeExclude([{"name": "A", "polygon": poly}])
    mm, pm, bmc = make(exclude=exc)
    stock = _serpentine(pm.base, XS, YS)
    pm.probe_helper.points = stock
    bmc.update_config(FakeGcmd(METHOD='automatic'))
    bmc.set_adaptive_mesh(FakeGcmd(ADAPTIVE=1))
    assert mm._adaptive is True
    pm.start_probe(FakeGcmd())
    assert mm._last_run['masked'] is True
    assert len(pm.probe_helper.points) < len(pm.base)


def test_adaptive_requested_but_stock_declined():
    # ADAPTIVE=1 passed, [exclude_object] present, ZERO objects yet
    # (stock bed_mesh.py:460-462 declines): the reason must NOT tell
    # the user to pass ADAPTIVE=1 they already passed.
    exc = FakeExclude([])
    mm, pm, bmc = make(exclude=exc)
    bmc.update_config(FakeGcmd(METHOD='automatic'))
    bmc.set_adaptive_mesh(FakeGcmd(ADAPTIVE=1))
    assert mm._adaptive is False
    assert mm._adaptive_requested is True
    pm.start_probe(FakeGcmd())
    run = mm._last_run
    assert run['masked'] is False
    assert run['reason'] == ('ADAPTIVE requested but stock declined '
                             'adaptive meshing')
    assert run['kept'] == len(pm.base)


def test_stale_adaptive_request_resets_on_bare_calibrate():
    # round-2 F4: the wrapper assigns _adaptive_requested UNCONDITIONALLY
    # (stock update_config calls set_adaptive_mesh every calibrate) — a
    # mutant recording only when 'ADAPTIVE' in gcmd kept the whole suite
    # GREEN while a declined ADAPTIVE=1 leaked into the NEXT bare
    # calibrate's reason. Two-calibrate pin makes the reset load-bearing.
    exc = FakeExclude([])
    mm, pm, bmc = make(exclude=exc)
    bmc.update_config(FakeGcmd(METHOD='automatic'))
    bmc.set_adaptive_mesh(FakeGcmd(ADAPTIVE=1))    # stock declines: 0 objects
    pm.start_probe(FakeGcmd())
    assert mm._last_run['reason'].startswith("ADAPTIVE requested but stock declined")
    bmc.update_config(FakeGcmd(METHOD='automatic'))
    bmc.set_adaptive_mesh(FakeGcmd())              # next calibrate: bare
    pm.start_probe(FakeGcmd())
    assert mm._adaptive_requested is False
    assert mm._last_run['reason'].startswith("calibrate ran non-adaptive")


def test_unmasked_fallback_reason_reaches_log_and_verbose_echo(caplog):
    # round-2 F3: the early-return fallback was silent on BOTH surfaces
    # while installation.md promises 'grep mask_mesh klippy.log gives the
    # detail'; _disable logged via _respond — mirror it. verbose defaults
    # True (configuration.md:16), so the echo reaches the calibrate gcmd.
    import logging
    mm, pm, bmc = make()
    with caplog.at_level(logging.INFO):
        pm.start_probe(FakeGcmd())                # bare -> early-return path
    assert any("mask_mesh: calibrate ran non-adaptive" in r.getMessage()
               for r in caplog.records)
    cal = FakeGcmd()
    pm.start_probe(cal)
    resp = "".join(cal.get('_responses') or [])
    assert "calibrate ran non-adaptive" in resp


def test_precheck_disable_clears_previous_run_margin():
    # review-round-4 A-4/L4: a pre-check disable (masking never engaged)
    # runs BEFORE any margin is derived, so it must clear the PREVIOUS
    # masked run's margin - "a disabled run derives no margin, so a
    # stale margin is never attributed to it" (how-it-works law).
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    mm._apply_mask(pm)                     # run 1: masked, derives margin
    assert mm._last_run['masked'] is True
    assert mm._last_margin is not None
    mm._adaptive = False                   # run 2: bare -> pre-check disable
    mm._apply_mask(pm)
    assert mm._last_run['masked'] is False
    assert mm._last_margin is None         # the fix: no stale margin


# ---------------------------------------------------------------------
# verbose console echo law: masking diagnostics reach the CALIBRATE gcmd

def test_verbose_echo_reaches_calibrate_gcmd():
    # update_config's gcmd is cleared by its finally long before
    # start_probe runs, so 'masked calibrate: ...' reached only
    # klippy.log despite the shipped cfg promising console echo.
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    cal = FakeGcmd()
    pm.start_probe(cal)
    resp = "".join(cal.get('_responses') or [])
    assert "masked calibrate:" in resp
    assert mm._gcmd is None                  # restored after the phase


# ---------------------------------------------------------------------
# seam preflight covers the round-bed POLICY

def test_seam_preflight_requires_is_round():
    pm = FakeProbeManager(XS, YS)
    del pm.is_round
    bmc = FakeBedMesh(pm)
    printer = FakePrinter(bed_mesh=FakeWrap(bmc))
    # wire finalize like make() does: otherwise the FINALIZE-registrant
    # seam check raises FIRST and the test passes for the wrong reason
    pm.probe_helper.finalize_callback = bmc.probe_finalize
    mm = mm_mod.MaskMesh(FakeConfig(printer, {'mask_enable': True}))
    with pytest.raises(_Err):
        mm._handle_connect()


# ----------------------------------------------------------------------
# object_source (Phase 1, plan 2026-12-03): the four-mode menu wired
# through the REAL mask path. Fixtures are 4x4 lattices (XS/YS=50..200):
#   arch   = upside-down-U class: projection covers the whole bed, layer
#            1 contacts only the two leg columns -> polygon keeps 16,
#            every derived mode keeps 8 (the whole product case).
#   brim   = Q1 class: a purge/brim line across row 0 outside every
#            polygon + a 4-cell blob inside -> footprint keeps 8 (and
#            says so), hybrid's AND trims to 4.

ARCH_POLY = [[40, 40], [210, 40], [210, 210], [40, 210]]
LEGS_A = [[40, 40], [60, 40], [60, 160], [40, 160]]
LEGS_B = [[190, 40], [210, 40], [210, 160], [190, 160]]
BLOB_POLY = [[80, 80], [200, 80], [200, 200], [80, 200]]


def _write_gcode(tmp_path, lines):
    p = tmp_path / "plate.gcode"
    p.write_text("\n".join(lines) + "\n")
    return str(p)


def _arch_gcode(tmp_path):
    import itertools
    e = itertools.count(0.5, 0.5)            # absolute E, always rising
    leg_rows = []
    for y in (50.0, 100.0, 150.0, 200.0):
        leg_rows += ["G1 X45 Y%.0f F5000" % y,
                     "G1 X55 Y%.0f E%.1f F1200" % (y, next(e)),
                     "G1 X195 Y%.0f F5000" % y,
                     "G1 X205 Y%.0f E%.1f" % (y, next(e))]
    return _write_gcode(tmp_path, [";LAYER_CHANGE",
                                   "EXCLUDE_OBJECT_DEFINE NAME=arch "
                                   "POLYGON=%s" % json.dumps([ARCH_POLY]),
                                   "G1 Z0.2 F600"] + leg_rows +
                                   [";LAYER_CHANGE"])


def _brim_gcode(tmp_path):
    return _write_gcode(tmp_path, [
        ";LAYER_CHANGE",
        "EXCLUDE_OBJECT_DEFINE NAME=a POLYGON=%s" % json.dumps(LEGS_A),
        "EXCLUDE_OBJECT_DEFINE NAME=b POLYGON=%s" % json.dumps(LEGS_B),
        "G1 X45 Y50 F5000", "G1 X205 Y50 E1 F1200",     # brim, row 0
        "G1 X100 Y100 F5000", "G1 X150 Y100 E2",
        "G1 X100 Y150 F5000", "G1 X150 Y150 E3",
        ";LAYER_CHANGE"])


def _run_source(tmp_path, source, gcode, polys, margin=0.0):
    opts = {'mask_margin': margin}
    if source is not None:
        opts['object_source'] = source
    mm, pm, bmc = make(options=opts, gcode_file=gcode)
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=json.dumps(polys)))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    msgs = []
    mm._respond = msgs.append            # capture the echo channel
    mm._apply_mask(pm)
    return mm, pm, msgs


def test_object_source_default_is_polygon_and_never_parses(tmp_path):
    # dark-ship law: with no object_source set, a loaded gcode must not
    # change a single kept cell (S15-era behavior, byte-identical)
    mm, pm, msgs = _run_source(tmp_path, None, _arch_gcode(tmp_path),
                               [ARCH_POLY])
    assert mm.get_status(0)['source'] == 'polygon'
    assert len(pm.probe_helper.points or []) == len(pm.base)  # keeps everything
    assert not any('source=' in m for m in msgs)


def test_object_source_rejects_unknown_value():
    printer = FakePrinter(bed_mesh=FakeWrap(FakeBedMesh(
        FakeProbeManager(XS, YS))))
    with pytest.raises(_Err):
        mm_mod.MaskMesh(FakeConfig(printer, {'mask_enable': True,
                                            'object_source': 'vibes'}))


def test_footprint_prunes_the_arch_shadow(tmp_path):
    # the product case, runtime: polygon keeps 16 (all 'inside' the
    # arch), footprint keeps the 8 cells plastic actually touches
    mm, pm, _ = _run_source(tmp_path, 'footprint', _arch_gcode(tmp_path),
                            [ARCH_POLY])
    assert len(pm.probe_helper.points or []) == 8
    run = mm.get_status(0)
    assert run['masked'] and run['kept'] == 8 and run['total'] == 16
    assert run['source'] == 'footprint'
    assert mm._last_run['islands'] == 2


def test_hybrid_ands_the_two_signals(tmp_path):
    mm, pm, _ = _run_source(tmp_path, 'hybrid', _arch_gcode(tmp_path),
                            [ARCH_POLY])
    assert len(pm.probe_helper.points or []) == 8     # AND here = footprint
    assert mm._last_run['source'] == 'hybrid'


def test_island_bbox_mode_selects_the_box_set(tmp_path):
    mm, pm, _ = _run_source(tmp_path, 'island-bbox',
                            _arch_gcode(tmp_path), [ARCH_POLY])
    assert len(pm.probe_helper.points or []) == 8     # two leg-column boxes
    assert mm._last_run['islands'] == 2


def test_footprint_keeps_brim_contact_and_says_so(tmp_path):
    # Q1 policy as implemented: derived modes KEEP out-of-polygon
    # contact (it is plastic) but the containment line names the count,
    # an XY, and the verdict — never silent either way
    mm, pm, msgs = _run_source(tmp_path, 'footprint',
                               _brim_gcode(tmp_path), [BLOB_POLY])
    assert len(pm.probe_helper.points or []) == 8     # 4 blob + 4 brim
    assert any('containment' in m and '4 contact' in m and '50.0,50.0' in m
               and 'footprint' in m for m in msgs)


def test_hybrid_brim_is_trimmed_by_the_and(tmp_path):
    mm, pm, msgs = _run_source(tmp_path, 'hybrid', _brim_gcode(tmp_path),
                               [BLOB_POLY])
    assert len(pm.probe_helper.points or []) == 4     # brim row dropped
    assert any('containment' in m and 'AND' in m for m in msgs)


def test_footprint_unavailable_first_layer_falls_back_to_polygon(tmp_path):
    # Unified policy (2026-12-08): EVERY derived mode falls back to the
    # polygon source when layer 1 cannot be read — polygon is the shipped,
    # real-device-verified path, so a derived failure returns to it rather
    # than to the maximal native adaptive bbox. The fallback is loud and
    # carries the brim caveat (polygon probes the projection only).
    mm, pm, msgs = _run_source(tmp_path, 'footprint', '', [BLOB_POLY])
    assert len(pm.probe_helper.points or []) == 9      # polygon blob
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert run['reason'] is None          # masked fallback carries no reason
    assert 'no print file loaded' in (run['source_note'] or '')
    assert any('brim/raft contact outside' in m for m in msgs)


def test_hybrid_unavailable_first_layer_falls_back_to_polygon(tmp_path):
    # Same unified fallback as footprint/island-bbox (2026-12-08): every
    # derived mode returns to the polygon source when layer 1 cannot be
    # read. hybrid = footprint AND polygon, so polygon is a superset here.
    mm, pm, msgs = _run_source(tmp_path, 'hybrid', '', [BLOB_POLY])
    assert len(pm.probe_helper.points or []) == 9      # polygon blob
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert run['reason'] is None          # masked fallback carries no reason
    assert 'no print file loaded' in (run['source_note'] or '')
    g = FakeGcmd()
    mm.cmd_MASKMESH_STATUS(g)
    assert 'source=polygon (fallback: no print file loaded)' \
        in g['_responses'][-1]


def test_unparsable_file_falls_back_to_polygon(tmp_path):
    gcode = _write_gcode(tmp_path, ["G1 X50 Y50 E1 F1200",   # no markers
                                    "G1 X150 Y50 E2"])
    mm, pm, msgs = _run_source(tmp_path, 'hybrid', gcode, [ARCH_POLY])
    assert len(pm.probe_helper.points or []) == len(pm.base)
    assert any('layer marker' in m for m in msgs)
    assert mm._last_run['source'] == 'polygon'


def test_derived_floor_still_degrades_to_native_adaptive_bbox(tmp_path):
    # two contact cells, margin pinned 0 so growth cannot save it ->
    # the same (<3) law as the polygon path: degrade to the native
    # adaptive bbox (stock probes every cell), stamped source
    gcode = _write_gcode(tmp_path, [";LAYER_CHANGE",
                                    "G1 X45 Y50 F5000",
                                    "G1 X55 Y50 E0.5 F1200",
                                    "G1 X195 Y50 F5000",
                                    "G1 X205 Y50 E1.0",
                                    ";LAYER_CHANGE"])
    mm, pm, msgs = _run_source(tmp_path, 'footprint', gcode, [ARCH_POLY])
    assert mm.get_status(0)['masked'] is False
    assert '(<3)' in mm._last_run['reason']
    assert mm._last_run['source'] == 'footprint'


def test_fallback_to_polygon_that_yields_lt3_disables_loudly(tmp_path):
    # review-round-4 M1/B-3: the derived->polygon fallback does NOT
    # guarantee masking. If the polygon source itself yields <3 cells,
    # the run disables to the native adaptive bbox; status carries BOTH
    # the fallback note AND the <3 reason, and source is re-stamped to
    # what RAN (polygon), never 'none'.
    tiny = [[[99.0, 99.0], [101.0, 99.0], [101.0, 101.0],
             [99.0, 101.0], [99.0, 99.0]]]
    mm, pm, msgs = _run_source(tmp_path, 'footprint', '', tiny, margin=0.0)
    run = mm.get_status(0)
    assert run['masked'] is False
    assert run['source'] == 'polygon'          # re-stamped, not 'none'
    assert '(<3)' in run['reason']
    assert 'fallback: no print file loaded' in (run['source_note'] or '')


def test_status_line_reports_source_and_islands(tmp_path):
    mm, pm, _ = _run_source(tmp_path, 'footprint', _arch_gcode(tmp_path),
                            [ARCH_POLY])
    g = FakeGcmd()
    mm.cmd_MASKMESH_STATUS(g)
    txt = g['_responses'][-1]
    assert 'source=footprint islands=2' in txt
    assert 'kept=8/16' in txt


# --- chunked derivation wiring (motion-safety, rig 2026-12-07) --------
# The derived path must hand first_layer a tick that yields to the
# reactor (MCU 'Timer too close' on the wbrim rig arm: ~475 ms of
# synchronous Python mid-print), and ANY tick raise (pause during a
# cancel) must fall back to the polygon source, never crash the
# calibrate. These fixtures finish far under the 15 ms budget, so only
# the count fallback can drive them: TICK_WORK (the ceiling) AND
# TICK_CHECK (the check granularity, must be <= TICK_WORK) are shrunk.

def _force_chunking(monkeypatch, mm_mod):
    monkeypatch.setattr(mm_mod.fl, 'TICK_WORK', 8)
    monkeypatch.setattr(mm_mod.fl, 'TICK_CHECK', 4)


def test_derived_path_yields_to_reactor(tmp_path, monkeypatch):
    _force_chunking(monkeypatch, mm_mod)
    FakeReactor.pauses = 0
    mm, pm, _ = _run_source(tmp_path, 'footprint', _arch_gcode(tmp_path),
                            [ARCH_POLY])
    assert FakeReactor.pauses >= 1
    assert len(pm.probe_helper.points or []) == 8      # result unchanged


def test_persistent_tick_raise_disables_to_native_adaptive_bbox(tmp_path, monkeypatch):
    # A persistent tick raise (pause during cancel) aborts the derived
    # pass AND the polygon retry: masking disables to the native
    # adaptive bbox, never crashes the calibrate. Mode-independent —
    # every derived mode attempts the polygon fallback first.
    monkeypatch.setattr(mm_mod.fl, 'TICK_WORK', 8)
    class _Cancel(Exception):
        pass
    def boom(self):
        def tick():
            raise _Cancel()
        return tick
    monkeypatch.setattr(mm_mod.MaskMesh, '_yield_tick', boom)
    mm, pm, msgs = _run_source(tmp_path, 'hybrid', _arch_gcode(tmp_path),
                               [ARCH_POLY])
    assert mm.get_status(0)['masked'] is False
    assert mm.get_status(0)['source'] == 'none'
    assert any('native adaptive bbox' in m for m in msgs)


def test_hybrid_inloop_derived_failure_uses_polygon(tmp_path, monkeypatch):
    # A derived_masks failure (not the parser) with a WORKING tick: hybrid
    # falls back to the polygon source and stays masked (polygon is a
    # superset of footprint AND polygon).
    def boom(*a, **k):
        raise RuntimeError("derived exploded")
    monkeypatch.setattr(mm_mod.fl, 'derived_masks', boom)
    mm, pm, msgs = _run_source(tmp_path, 'hybrid', _arch_gcode(tmp_path),
                               [BLOB_POLY])
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert any('polygon source used' in m for m in msgs)


def test_footprint_inloop_derived_failure_uses_polygon(tmp_path, monkeypatch):
    # review-round-4 M3: the in-loop derived_masks fallback is UNIFORM
    # across derived modes - footprint (not just hybrid) returns to the
    # polygon source when derived_masks raises mid-pass (pause/cancel).
    # Pins the changed branch for a NON-hybrid mode, and (L1) that the
    # in-loop fallback carries the SAME brim caveat as parse-time.
    def boom(*a, **k):
        raise RuntimeError("derived exploded")
    monkeypatch.setattr(mm_mod.fl, 'derived_masks', boom)
    mm, pm, msgs = _run_source(tmp_path, 'footprint', _arch_gcode(tmp_path),
                               [BLOB_POLY])
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert any('polygon source used' in m for m in msgs)
    assert any('brim/raft contact outside' in m for m in msgs)


def test_island_bbox_unavailable_falls_back_to_polygon(tmp_path):
    # The third derived mode obeys the same unified fallback (2026-12-08):
    # island-bbox with no readable layer 1 returns to the polygon source
    # and stays masked, rather than probing the whole native bbox.
    mm, pm, msgs = _run_source(tmp_path, 'island-bbox', '', [BLOB_POLY])
    assert len(pm.probe_helper.points or []) == 9      # polygon blob
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert run['reason'] is None          # masked fallback carries no reason
    assert 'no print file loaded' in (run['source_note'] or '')


# --- review-round pins (2026-12-08) -----------------------------------

def _by_object_gcode(tmp_path, starts=("a",)):
    """Sequential ('by object') slice shape: the captured layer-1 window
    of object A ends at A's own layer-2 marker; object B's START never
    appears before that boundary."""
    lines = [";LAYER_CHANGE",
             "EXCLUDE_OBJECT_DEFINE NAME=a POLYGON=%s" % json.dumps(LEGS_A),
             "EXCLUDE_OBJECT_DEFINE NAME=b POLYGON=%s" % json.dumps(LEGS_B)]
    if "a" in starts:
        lines += ["EXCLUDE_OBJECT_START NAME=a",
                  "G1 X45 Y50 F5000", "G1 X55 Y50 E1 F1200"]
    if "b" in starts:
        lines += ["EXCLUDE_OBJECT_START NAME=b",
                  "G1 X195 Y50 F5000", "G1 X205 Y50 E2 F1200"]
    lines += [";LAYER_CHANGE",
              "G1 X45 Y60 F5000", "G1 X55 Y60 E3 F1200"]
    return _write_gcode(tmp_path, lines)


def test_by_object_print_refuses_derived_source(tmp_path):
    # One contiguous layer-1 window holds only the first-printed
    # object's contact, so the DERIVED source is refused (witness: the
    # layer-1 window sees 1 of 2 object starts). Unified fallback: the
    # mode returns to the polygon source — built from ALL defined
    # objects — so the print still gets a mask covering every object
    # instead of a whole-bbox probe (measured: a real 3-object slice
    # kept 3/49 under derived masking).
    mm, pm, msgs = _run_source(tmp_path, 'footprint',
                               _by_object_gcode(tmp_path), [LEGS_A, LEGS_B])
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert run['reason'] is None          # masked fallback carries no reason
    assert 'covers 1 of 2 objects' in (run['source_note'] or '')
    points = pm.probe_helper.points or []
    assert len(points) == 6                      # both legs, polygon
    assert {round(p[0]) for p in points} == {50, 200}   # no object dropped


def test_by_layer_multi_object_still_derives(tmp_path):
    # Same plate sliced by LAYER: both objects start inside layer 1, so
    # the witness passes and footprint runs (no false refusal).
    mm, pm, msgs = _run_source(tmp_path, 'footprint',
                               _by_object_gcode(tmp_path, starts=("a", "b")),
                               [LEGS_A, LEGS_B], margin=25.0)
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'footprint'
    assert len(pm.probe_helper.points or []) < len(pm.base)


def test_inloop_fallback_after_success_is_polygon_not_keyerror(
        tmp_path, monkeypatch):
    # Regression: a derived_masks exception on a LATER margin-growth pass
    # (pause/cancel) used to set source='polygon' while leaving fp_mem
    # from the previous pass, so the containment block raised
    # KeyError('polygon') out of start_probe and killed the calibrate.
    # Every derived mode falls back to polygon (2026-12-08), so the
    # stale derived state has to be cleared on that path.
    real = mm_mod.fl.derived_masks
    calls = {"n": 0}

    def flaky(*a, **k):
        calls["n"] += 1
        if calls["n"] >= 2:
            raise RuntimeError("pause during cancel")
        return real(*a, **k)

    monkeypatch.setattr(mm_mod.fl, 'derived_masks', flaky)
    gcode = _write_gcode(tmp_path, [
        ";LAYER_CHANGE",
        "EXCLUDE_OBJECT_DEFINE NAME=a POLYGON=%s" % json.dumps(LEGS_A),
        "G1 X50 Y50 F5000", "G1 X55 Y50 E1 F1200",   # one contact cell
        ";LAYER_CHANGE"])
    mm, pm, msgs = _run_source(tmp_path, 'hybrid', gcode, [BLOB_POLY],
                               margin=0.0)
    run = mm.get_status(0)
    assert run['masked'] is True and run['source'] == 'polygon'
    assert calls["n"] >= 2


def test_status_source_is_none_when_no_object_rule_ran():
    # A disabled/never-run install must not advertise the configured
    # source as if it had run.
    printer = FakePrinter(bed_mesh=FakeWrap(FakeBedMesh(
        FakeProbeManager(XS, YS))))
    mm = mm_mod.MaskMesh(FakeConfig(printer, {
        'mask_enable': False, 'object_source': 'footprint'}))
    mm._handle_connect()
    assert mm.get_status(0)['source'] == 'none'


def test_maskmesh_set_rejects_non_numeric_coordinates():
    # Shape-valid but string coordinates used to reach geometry and
    # TypeErrors inside a running calibrate.
    mm, pm, bmc = make(options={'mask_enable': True})
    with pytest.raises(_Err):
        mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=json.dumps(
            [[[0, 0], ["a", "b"], [1, 1]]])))


# ---------------------------------------------------------------------
# verbose probe map: o probed, + added margin, F floor, . interpolated

def _glyph_grid(map_msg):
    """Parse probe_map_lines output into (header, [(y_label, glyphs)]).
    Message shape: header, x-ruler, rows (top-down), legend, optional
    zero-ref note — legend/zero-ref lines are excluded from rows."""
    body = map_msg.splitlines()
    head = body[0].split("mask_mesh: ")[-1]      # _respond prefixes line 1
    assert head.startswith("probe map "), body[0]
    leg_idx = next(i for i, ln in enumerate(body)
                   if ln.startswith("legend:"))
    rows = []
    for ln in body[2:leg_idx]:
        parts = ln.split()
        rows.append((parts[0], parts[1:]))
    return body[0], rows


def test_probe_map_lines_glyphs_rows_and_legend():
    xs = [10.0, 60.0, 110.0]
    ys = [10.0, 60.0]
    membership = [[True, True, False],
                  [False, True, False]]      # rows follow ys, cols xs
    core = [[False, True, False],
            [False, True, False]]
    lines = mm_mod.probe_map_lines(xs, ys, membership, core)
    header, rows = _glyph_grid("\n".join(lines))
    assert [r[0] for r in rows] == ["60.0", "10.0"]      # top-down (max y first)
    assert [g for _, g in rows] == [[".", "o", "."],
                                    ["+", "o", "."]]
    legend = lines[-1]
    assert "o probed" in legend and "+ probed via added margin" in legend
    assert ". interpolated" in legend
    assert "F" not in legend.split("interpolated")[1]    # no floor, no F key


def test_probe_map_lines_floor_and_zref_notes():
    xs = ys = [50.0, 100.0]
    membership = [[True, True], [True, False]]
    core = [[False, False], [False, False]]
    lines = mm_mod.probe_map_lines(xs, ys, membership, core,
                                   floor={(0, 1)}, zref=(250.0, 10.0))
    # full-string pin: the '(bed reference, not a lattice cell)' tail
    # carries the off-lattice contract docs/configuration.md states —
    # a prefix-only pin cannot see a tail revert
    assert lines[-1] == ("zero-ref probed at 250.0,10.0 (bed reference,"
                         " not a lattice cell)")
    assert lines[-2].startswith("legend:")
    _, rows = _glyph_grid("\n".join(lines[:-1]))
    # row y=100 first (top-down): (0-based membership rows follow ys)
    assert rows[0][1] == ["+", "."] and rows[1][1] == ["+", "F"]
    assert "F probed (min-coverage floor)" in lines[-2]


def test_probe_map_echoed_after_masked_calibrate():
    mm, pm, bmc = make()
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    cal = FakeGcmd()
    pm.start_probe(cal)
    resp = cal['_responses']
    flat = "\n".join(resp)
    # the existing echo line is untouched, byte-for-byte
    assert "masked calibrate: 4/16 cells probed (margin 25.00 auto)" in flat
    maps = [m for m in resp if "probe map" in m]
    assert len(maps) == 1
    cal_idx = next(i for i, m in enumerate(resp) if "masked calibrate" in m)
    assert resp.index(maps[0]) > cal_idx
    _, rows = _glyph_grid(maps[0])
    glyphs = [g for _, row in rows for g in row]
    assert glyphs.count("o") == 1 and glyphs.count("+") == 3
    assert glyphs.count(".") == 12 and "F" not in glyphs
    assert [y for y, _ in rows] == ["200.0", "150.0", "100.0", "50.0"]


def test_probe_map_absent_when_passthrough():
    # keep-every-cell is not a masked outcome: no map (a wall of 'o'
    # would misrepresent it), only the existing reason record
    mm, pm, bmc = make()
    big = json.dumps([[[40.0, 40.0], [210.0, 40.0], [210.0, 210.0],
                       [40.0, 210.0], [40.0, 40.0]]])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=big))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    msgs = []
    mm._respond = msgs.append
    mm._apply_mask(pm)
    assert mm._last_run['masked'] is False
    assert not any("probe map" in m for m in msgs)


def test_probe_map_echo_gated_by_verbose(caplog):
    import logging
    mm, pm, bmc = make(options={'verbose': False})
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    cal = FakeGcmd()
    with caplog.at_level(logging.INFO):
        pm.start_probe(cal)
    assert not any("probe map" in m for m in (cal.get('_responses') or []))
    assert any("probe map" in r.getMessage() for r in caplog.records)


def test_probe_map_forced_floor_cell_gets_glyph():
    # triangle between lattice points: min-coverage force-keeps (100,50)
    # which the map must show as F, not as the margin ring it also is
    mm, pm, bmc = make()
    polys = json.dumps([[[60.0, 60.0], [120.0, 60.0], [120.0, 120.0],
                         [60.0, 120.0], [60.0, 60.0]],
                        [[118.0, 18.0], [132.0, 18.0], [125.0, 32.0]]])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=polys))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    msgs = []
    mm._respond = msgs.append
    mm._apply_mask(pm)
    maps = [m for m in msgs if "probe map" in m]
    assert len(maps) == 1
    _, rows = _glyph_grid(maps[0])
    glyphs = [g for _, row in rows for g in row]
    assert glyphs.count("F") == 1 and glyphs.count("o") == 1
    assert glyphs.count("+") == 2 and glyphs.count(".") == 12


def test_probe_map_footprint_core_is_plastic_not_projection(tmp_path):
    # raster-cell consumption: the 4 brim contact cells are probed
    # core ('o'), NOT margin ('+') — if the wiring fell back to a
    # polygon-core test they would render '+' (polygon ignores brim)
    mm, pm, msgs = _run_source(tmp_path, 'footprint',
                               _brim_gcode(tmp_path), [BLOB_POLY])
    maps = [m for m in msgs if "probe map" in m]
    assert len(maps) == 1
    _, rows = _glyph_grid(maps[0])
    glyphs = [g for _, row in rows for g in row]
    assert glyphs.count("o") == 8 and "+" not in glyphs
    # law lock: ensure_min_coverage is polygon-path-only, so a derived
    # map can never carry an F glyph (the :575-per-loop reset)
    assert "F" not in glyphs


def test_probe_map_notes_zref_probe():
    mm, pm, bmc = make(zref_mode=ZREF_PROBE, zero_ref_pos=[250.0, 250.0])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    msgs = []
    mm._respond = msgs.append
    mm._apply_mask(pm)
    maps = [m for m in msgs if "probe map" in m]
    assert len(maps) == 1
    # full-string pin: off-lattice ref keeps the footnote, tail intact
    assert maps[0].splitlines()[-1] == (
        "zero-ref probed at 250.0,250.0 (bed reference, not a lattice"
        " cell)")


def test_probe_map_zref_note_gated_off_lattice():
    # docs/configuration.md contract: the footnote is noted when the
    # zero-ref sits OFF-lattice. An on-lattice ref (150,150 here — the
    # lattice is 50..200 step 50) already carries its own glyph; the
    # '(bed reference, not a lattice cell)' text would be false.
    mm, pm, bmc = make(zref_mode=ZREF_PROBE, zero_ref_pos=[150.0, 150.0])
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    msgs = []
    mm._respond = msgs.append
    mm._apply_mask(pm)
    maps = [m for m in msgs if "probe map" in m]
    assert len(maps) == 1
    assert "zero-ref" not in maps[0]
    # the ref-tail contract is untouched by the gate: still probed,
    # still exactly once
    assert len([p for p in pm.probe_helper.points
                if p[:2] == (150.0, 150.0)]) == 1


def test_probe_map_no_zref_note_when_ref_disabled():
    # Negative direction: a ZREF_DISABLED run must never carry the
    # footnote (a leak that fetches the ref unconditionally would
    # emit a spurious note on every masked calibrate)
    mm, pm, bmc = make()          # zref_mode defaults to ZREF_DISABLED
    mm.cmd_MASKMESH_SET(FakeGcmd(POLYGONS=SQUARE))
    mm._adaptive = True
    pm.probe_helper.points = _serpentine(pm.base, XS, YS)
    msgs = []
    mm._respond = msgs.append
    mm._apply_mask(pm)
    maps = [m for m in msgs if "probe map" in m]
    assert len(maps) == 1
    assert "zero-ref" not in maps[0]


def test_map_core_hybrid_requires_both_signals():
    # hybrid core = raster AND margin-0 polygon membership. Cell (0,0)
    # has plastic but sits outside the polygon: the AND must drop it.
    # Dropping 'and poly0[r][c]' would render it 'o' (core [[T,F],..]).
    xs = [10.0, 60.0]
    ys = [10.0, 60.0]
    polys = [[[55.0, 55.0], [65.0, 55.0], [65.0, 65.0], [55.0, 65.0]]]
    dinfo = {"raster_cells": {(0, 0), (1, 1)}}
    core = mm_mod._map_core(xs, ys, polys, dinfo, 'hybrid')
    assert core == [[False, False], [False, True]]


def test_map_core_island_bbox_reads_margin0_boxes():
    # island-bbox core = the margin-0 island boxes, never the dilated
    # bbox_mem membership. The decoy bbox_mem is all-True: a core that
    # consulted it (the dilated-membership regression) renders every
    # cell and fails this pin.
    xs = [10.0, 60.0, 110.0]
    ys = [10.0, 60.0]
    dinfo = {"boxes": [(55.0, 55.0, 65.0, 65.0)],
             "bbox_mem": [[True, True, True], [True, True, True]],
             "raster_cells": set()}
    core = mm_mod._map_core(xs, ys, [], dinfo, 'island-bbox')
    assert core == [[False, False, False], [False, True, False]]


def test_probe_map_hybrid_glyphs_drop_brim(tmp_path):
    # hybrid's AND keeps the brim row OUT of the probed set entirely:
    # '.' glyphs, not 'o'/'+' (brim is outside the polygon, so a
    # membership-AND drop would surface it as '+').
    mm, pm, msgs = _run_source(tmp_path, 'hybrid',
                               _brim_gcode(tmp_path), [BLOB_POLY])
    maps = [m for m in msgs if "probe map" in m]
    assert len(maps) == 1
    _, rows = _glyph_grid(maps[0])
    glyphs = [g for _, row in rows for g in row]
    assert glyphs.count("o") == 4          # the blob cells only
    assert "+" not in glyphs and "F" not in glyphs
    assert len(pm.probe_helper.points or []) == 4


def test_probe_map_failure_degrades_loudly_not_fatal(tmp_path, monkeypatch):
    # The map renders AFTER update_probe_points commits the calibrate:
    # a render-time failure (stale first_layer.py without raster_cells
    # — the add-a-file skew class) must degrade loudly, never take the
    # committed calibrate down with it.
    real = mm_mod.fl.derived_masks

    def stale(*a, **k):
        fp, hy, info = real(*a, **k)
        info.pop("raster_cells", None)      # simulate a pre-map build
        return fp, hy, info

    monkeypatch.setattr(mm_mod.fl, 'derived_masks', stale)
    mm, pm, msgs = _run_source(tmp_path, 'footprint', _arch_gcode(tmp_path),
                               [ARCH_POLY])
    assert mm.get_status(0)['masked'] is True       # calibrate committed
    assert len(pm.probe_helper.points or []) == 8   # mask still applied
    assert any(m.startswith("probe map unavailable") for m in msgs)
    assert not any(m.startswith("probe map 4x4") for m in msgs)
