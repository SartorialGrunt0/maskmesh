# MaskMesh — shape-following adaptive bed mesh for Klipper.
#
# Macro layer (shipped cfg, rename_existing) captures EXCLUDE_OBJECT
# polygons and hands them to this extra; we then probe only the lattice
# cells covering the objects' real XY silhouette and re-expand the
# results so stock bed_mesh — ZMesh, profiles, moonraker visualization
# — sees an ordinary rectangular mesh. Zero edits to stock bed_mesh.py.
#
# Patched seams (all verified at klippy:connect, FAIL-LOUD):
#   bmc.update_config      — capture METHOD (read-only pass-through)
#   bmc.set_adaptive_mesh  — capture the adaptive verdict (pass-through)
#   pm.generate_points     — the mask: re-issue kept points via the
#                            PUBLIC probe_helper.update_probe_points
#   bmc.probe_finalize     — expand kept z's back to full-grid length so
#                            stock's zip/length/isclose checks run whole
#
# Policy: any seam surprise = config.error at startup. A silently-inert
# masking feature is the one unacceptable outcome (the KAMP lesson).

import inspect
import json
import logging

from . import mask_geometry as mg

KNOWN_GOOD = ("fe4eb865", "29d4ec2")


class _ProbedPoint:
    """Shim shaped like the probing result objects bed_mesh's
    probe_finalize maps over (attributes bed_x/bed_y/bed_z)."""

    def __init__(self, x, y, z):
        self.bed_x = x
        self.bed_y = y
        self.bed_z = z


def _unique_sorted(coords, key):
    # dedupe floats by rounded identity, keep raw values
    seen = {}
    for p in coords:
        seen.setdefault(round(key(p), 6), key(p))
    return sorted(seen.values())


class MaskMesh:
    def __init__(self, config):
        self.printer = config.get_printer()
        # default OFF: masking is an explicit opt-in (the shipped cfg
        # sets it True; a bare [mask_mesh] section must not silently
        # change meshing behavior)
        self.enable = config.getboolean('mask_enable', False)
        # unset => derived per calibrate from the adapted lattice
        # spacing (mg.derive_margin); an explicit value pins it.
        self.margin = config.getfloat('mask_margin', None, minval=0.0)
        self.margin_factor = config.getfloat('mask_margin_factor', 0.5,
                                            minval=0.0)
        self.margin_cap = config.getfloat('mask_margin_cap', 25.0,
                                          minval=0.0)
        self._last_margin = None
        self.verbose = config.getboolean('verbose', True)
        self.gcode = self.printer.lookup_object('gcode')
        # per-run state
        self._polygons = []
        self._adaptive = False
        self._scan_method = False
        self._manual_method = False
        self._plan = None
        self._hooks_ok = False
        self._gcmd = None
        self.printer.add_object('mask_mesh', self)
        self.printer.register_event_handler("klippy:connect",
                                            self._handle_connect)
        self.gcode.register_command(
            'MASKMESH_SET', self.cmd_MASKMESH_SET,
            desc="set polygons for shape-following mesh masking")
        self.gcode.register_command(
            'MASKMESH_STATUS', self.cmd_MASKMESH_STATUS,
            desc="report mask_mesh hook state and warranty status")

    # ------------------------------------------------------------------

    def get_status(self, eventtime):
        return {'enable': self.enable,
                # last run's effective margin; None = never masked,
                # no explicit margin configured (auto mode)
                'margin': (self._last_margin if self._last_margin
                           is not None else self.margin),
                'margin_auto': self.margin is None,
                'masked': self._plan is not None,
                'kept': len(self._plan['path']) if self._plan else 0,
                'total': len(self._plan['base_points'])
                         if self._plan else 0}

    def cmd_MASKMESH_SET(self, gcmd):
        raw = gcmd.get('POLYGONS', '[]')
        try:
            polys = json.loads(raw)
        except json.JSONDecodeError as e:
            raise gcmd.error("mask_mesh: malformed POLYGONS json: %s" % e)
        if not isinstance(polys, list):
            raise gcmd.error("mask_mesh: POLYGONS must be a list")
        self._polygons = polys

    def cmd_MASKMESH_STATUS(self, gcmd):
        ver = getattr(self.printer, 'get_klippy_git_version',
                      lambda: '?')()
        gcmd.respond_info(
            "mask_mesh: hooks armed=%s enable=%s margin=%s\n"
            "klipper=%s known_good=%s\n"
            "last calibrate: masked=%s kept=%d/%d"
            % (self._hooks_ok, self.enable,
               ("auto (factor %.2f cap %.1f)" % (self.margin_factor,
                                                 self.margin_cap))
               if self.margin is None else "%.2f" % self.margin, ver,
               any(str(ver).startswith(h) for h in KNOWN_GOOD),
               self._plan is not None,
               len(self._plan['path']) if self._plan else 0,
               len(self._plan['base_points']) if self._plan else 0))

    # ------------------------------------------------------------------
    # connect-time seam verification (fail-loud)

    def _handle_connect(self):
        bedmesh = self.printer.lookup_object('bed_mesh', None)
        if bedmesh is None:
            if self.enable:
                raise self.printer.config.error(
                    "mask_mesh: no [bed_mesh] section configured")
            return
        bmc = bedmesh.bmc
        pm = bmc.probe_mgr
        seams = [
            (bmc, 'update_config', ('gcmd',)),
            (bmc, 'set_adaptive_mesh', ('gcmd',)),
            (bmc, 'probe_finalize', ('positions',)),
            (pm, 'generate_points',
             ('mesh_config', 'mesh_min', 'mesh_max', 'radius', 'origin')),
            (pm.probe_helper, 'update_probe_points',
             ('points', 'min_points')),
        ]
        for owner, name, params in seams:
            target = getattr(owner, name, None)
            if target is None:
                raise self.printer.config.error(
                    "mask_mesh: bed_mesh internals changed: '%s' missing"
                    % name)
            sig = inspect.signature(target)
            missing = [p for p in params if p not in sig.parameters]
            if missing:
                raise self.printer.config.error(
                    "mask_mesh: bed_mesh internals changed: %s signature"
                    " lacks %s" % (name, missing))
            if name in owner.__dict__:
                raise self.printer.config.error(
                    "mask_mesh: foreign wrapper detected on '%s'" % name)
        self._hooks_ok = True
        if not self.enable:
            return
        # install wrappers
        orig_update_config = bmc.update_config
        orig_set_adaptive = bmc.set_adaptive_mesh
        orig_generate = pm.generate_points

        def update_config_wrapper(gcmd):
            method = gcmd.get('METHOD', 'automatic').lower()
            self._scan_method = method == 'rapid_scan'
            self._manual_method = method == 'manual'
            self._gcmd = gcmd
            try:
                return orig_update_config(gcmd)
            finally:
                self._gcmd = None

        def set_adaptive_wrapper(gcmd):
            res = orig_set_adaptive(gcmd)
            self._adaptive = bool(res)
            return res

        def generate_points_wrapper(*args, **kwargs):
            self._plan = None
            res = orig_generate(*args, **kwargs)
            self._apply_mask(pm)
            return res

        # bed_mesh wires probe_finalize into ProbePointsHelper as a BOUND
        # method at config init — patching bmc.probe_finalize is invisible
        # to the probe path (verified the hard way). The helper attribute
        # is the real seam; bed_mesh never reassigns it.
        fc = pm.probe_helper.finalize_callback
        if getattr(fc, '__name__', None) != 'probe_finalize' \
                or getattr(fc, '__self__', None) is not bmc:
            raise self.printer.config.error(
                "mask_mesh: unexpected finalize registrant on probe helper")
        bmc.update_config = update_config_wrapper
        bmc.set_adaptive_mesh = set_adaptive_wrapper
        pm.generate_points = generate_points_wrapper

        def finalize_shim(positions):
            plan = self._plan
            self._plan = None
            if plan is not None:
                positions = self._expand(plan, pm, positions)
            return fc(positions)

        pm.probe_helper.finalize_callback = finalize_shim
        ver = getattr(self.printer, 'get_klippy_git_version', lambda: '')()
        if not any(str(ver).startswith(h) for h in KNOWN_GOOD):
            logging.warning(
                "mask_mesh: untested klipper version %s — masking active,"
                " seams verified" % ver)

    # ------------------------------------------------------------------
    # masking

    def _respond(self, msg):
        logging.info("mask_mesh: " + msg)
        if self.verbose and self._gcmd is not None:
            self._gcmd.respond_info("mask_mesh: " + msg)

    def _apply_mask(self, pm):
        if not (self.enable and self._adaptive and self._polygons):
            return
        if self._scan_method:
            self._respond("rapid_scan method active — masking disabled")
            return
        if self._manual_method:
            self._respond("manual probe method — masking disabled")
            return
        if pm.substitutes:
            self._respond("faulty regions configured — masking disabled")
            return
        base = pm.get_base_points()
        if len(base) < 4:
            self._respond("grid too small — masking disabled")
            return
        xs = _unique_sorted(base, lambda p: p[0])
        ys = _unique_sorted(base, lambda p: p[1])
        if self.margin is None:
            margin = mg.derive_margin(xs, ys, self.margin_factor,
                                      self.margin_cap)
            mode = "auto"
        else:
            margin = self.margin
            mode = "fixed"
        self._last_margin = margin
        if mg.polygons_outside_lattice(xs, ys, self._polygons, margin):
            self._respond("all polygons outside the mesh area — masking "
                          "disabled (stale defines or bad coords?)")
            return
        membership = path = None
        for _ in range(3):
            membership = mg.build_membership(xs, ys, self._polygons,
                                             margin)
            forced = mg.ensure_min_coverage(membership, xs, ys,
                                            self._polygons, margin)
            if forced:
                self._respond("min-coverage: %d nearest cell(s) kept"
                              " for object(s) between lattice points"
                              % len(forced))
            path = mg.plan_probe_path(membership)
            if len(path) >= 3:
                break
            self._respond("kept %d cells (<3) — growing margin to %.2f"
                          % (len(path), margin * 1.5))
            margin *= 1.5
        if not path:
            self._respond("no cells at all — full grid")
            return
        plan = mg.build_fill_plan(base, membership, path, xs, ys)
        if len(plan['path']) == len(base):
            return  # mask keeps everything: stock path, stock finalize
        # re-issue the probe path through the PUBLIC api
        probe_path = [tuple(pt) for pt in plan['path']]
        if str(pm.get_zero_ref_mode()).endswith('PROBE'):
            probe_path.append(pm.get_zero_ref_pos())
        pm.probe_helper.update_probe_points(probe_path, 3)
        pm._maskmesh_mask = membership
        self._plan = {'path': plan['path'], 'fill': plan['fill'],
                      'base_points': base}
        self._respond("masked calibrate: %d/%d cells probed "
                      "(margin %.2f %s)"
                      % (len(plan['path']), len(base), margin, mode))

    def _expand(self, plan, pm, positions):
        probed = list(positions)
        tail = None
        if str(pm.get_zero_ref_mode()).endswith('PROBE'):
            tail = probed.pop()
        if len(probed) != len(plan['path']):
            # self-protection (e.g. rapid_scan probed the full grid):
            # hand the raw list to stock, loudly
            self._respond("length mismatch (%d vs %d) — passthrough"
                          % (len(probed), len(plan['path'])))
            return positions
        full = mg.expand_positions(plan['base_points'], plan,
                                   [p.bed_z for p in probed])
        shim = [_ProbedPoint(x, y, z) for x, y, z in full]
        if tail is not None:
            shim.append(tail)
        return shim


def load_config(config):
    return MaskMesh(config)
