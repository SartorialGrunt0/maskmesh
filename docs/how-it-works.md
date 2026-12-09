# How MaskMesh works

MaskMesh modifies no Klipper source file. It wraps a small number of
`bed_mesh` internals at `klippy:connect`, reduces the probe list through the
**public** `ProbePointsHelper.update_probe_points` API, then re-expands the
measured values back into the exact lattice stock would have probed before
handing them to stock `probe_finalize`. Everything downstream — `ZMesh`,
bicubic smoothing, profiles, Mainsail maps, `Z_TILT` interaction — sees a
completely stock grid.

## The calibrate, step by step

```
BED_MESH_CALIBRATE ADAPTIVE=1       (masking is opt-in per call)
  └─ wrapper macro (cfg/mask_mesh_settings.cfg)
       captures printer.exclude_object.objects polygons
       → MASKMESH_SET POLYGONS=...            (consumed exactly once)
       forwards the call unchanged — a bare calibrate stays stock
  └─ bed_mesh.cmd_BED_MESH_CALIBRATE
       update_config      → wrapper records METHOD (rapid_scan/manual)
       set_adaptive_mesh  → wrapper records whether adaptive won
       generate_points    → wrapper only clears the stored plan
       probe_mgr.start_probe
                          → MASKING IS APPLIED HERE: membership, margin,
                            fill plan, re-planned probe path
       ... probing of the kept cells only ...
       probe_helper.finalize_callback (shim)
                          → measured Z spliced back to the full lattice
       bed_mesh.probe_finalize (stock)
                          → length contract enforced, mesh saved as usual
```

`start_probe` is the anchor because it is the real calibrate boundary. The
diagnostic paths (`bed_mesh` dump / `dump_calibration`) do reach
`update_config` and `generate_points` but never `start_probe`, so they cannot
overwrite the record of the last real calibrate. Do not re-anchor masking
logic on `generate_points` without re-checking which non-calibrating callers
reach it.

## Seam verification (fail-loud)

At connect, before any wrapper is installed, every seam is checked for presence,
signature and foreign ownership. Any mismatch raises
`printer.config_error(...)`, i.e. klipper refuses to start rather than meshing
less of the bed quietly:

| seam | expected signature | what it gives us |
|---|---|---|
| `bed_mesh.bmc.update_config` | `(gcmd)` | which METHOD was requested (rapid_scan/manual both disable masking) |
| `bed_mesh.bmc.set_adaptive_mesh` | `(gcmd)` | whether adaptive mode actually won |
| `bed_mesh.bmc.probe_finalize` | `(positions)` | the consumer of the spliced lattice |
| `ProbePointsHelper.generate_points` | `(mesh_config, mesh_min, mesh_max, radius, origin)` | plan hygiene (clears the stored plan) |
| `ProbePointsHelper.start_probe` | `(gcmd)` | the masking boundary |
| `ProbePointsHelper.update_probe_points` | `(points, min_points)` | public API for re-issuing the path |

A name alone is not enough: a registrant check (`name in owner.__dict__`,
plus `__name__`/`__self__` on the finalize callback) rejects another plugin's
wrapper instead of stacking on top of it. `update_probe_points` now lives in
`probe.py`, not `bed_mesh.py` — a check that greps only `bed_mesh.py` rejects
every modern klipper.

## Membership and margin

A lattice cell is **kept** if its point is inside any object polygon
(point-in-polygon with hole support, boundary inclusive) **or** within `mask_margin`
of a polygon edge. The shipped default margin is *derived*, not fixed:

```
margin = min(mask_margin_factor * d, mask_margin_cap)   # 0.5 * d, cap 25 mm
d      = larger adapted probe spacing of this calibrate's lattice
```

A fixed mm margin is a fixed fraction of one cell, and the adaptive lattice
cell size changes every print — so capture becomes luck of sub-cell placement.
The guarantee of the derived rule: every part edge has a probe within
`factor * d` of it, which makes the mask placement- and scale-invariant. See
[trade-offs](trade-offs.md) for the cost.

Order of operations inside `_apply_mask`:

1. Unmasked (native adaptive bbox) fallbacks, each recording **why** plus the real grid size:
   `mask_enable` false · non-adaptive calibrate · no polygons · rapid_scan ·
   manual method · faulty regions (`pm.substitutes`) · round bed · grid smaller
   than 4 points · every polygon outside the lattice box.
2. Membership at the effective margin, then the **minimum-coverage floor**
   (`ensure_min_coverage`): an object sitting entirely between lattice points
   keeps its nearest cell, checked per object. A pause or cancel that aborts
   the pass disables to the native adaptive bbox **loudly**, recording the
   reason (`mask membership aborted …`).
3. Margin-growth loop: fewer than 3 kept cells → grow the margin ×1.5 and retry
   (up to 3 attempts). Still under 3 → degrade to the native adaptive bbox
   **loudly**, because `update_probe_points(min_points=3)` would otherwise fail
   the whole command.
4. If the mask keeps every cell, stock path and stock finalize run unchanged
   — and the reason is still recorded, so no unmasked outcome is silent.
5. Otherwise: fill plan → re-planned probe path → `update_probe_points(path, 3)`.

The probe path is re-planned so kept cells run as contiguous row/column runs,
keeping travel cheap; path entries are lattice indices, coordinates come from
`build_fill_plan(...)['path']`.

## The zero-reference contract

In `ZrefMode.PROBE`, stock appends the zero reference as the **last** path point
(`get_std_path`) and stock `probe_finalize` pops the last probed point as that
reference. So the masked path strips a trailing reference and re-appends it
exactly once, and the finalize shim strips it again before the length contract,
then puts it back on the tail it received.

`ZrefMode` is a plain int-constant class (`DISABLED=0`, `IN_MESH=1`, `PROBE=2`),
not an `Enum` — `str(mode)` is `'2'`. Any string comparison against `'PROBE'`
is silently always False; compare numerically.

## Splice and the Klipper revision drift

The finalize shim must survive two independent upstream drifts, both found on
real hardware and pinned by `tests/test_klippy_layer.py`:

* **Arity.** ≤ v0.12 calls the callback `cb(results)`; v0.13+ calls
  `cb(probe_offsets, results)`. The shim takes `*args`, expands the **last**
  argument, forwards the rest verbatim — including the return value, because
  `probe.py` implements a `!= "retry"` protocol on it.
* **Container shape.** v0.13 `pull_probed_results()` returns
  `homing.probing_move()` positions — plain `[x, y, z]` lists — while older
  revisions pass `ProbePoint` objects with `.bed_x/.bed_y/.bed_z`. The shim
  normalises either input and returns the **same container form** that the
  revision's own `probe_finalize` consumes.

Expansion itself is inverse-distance-weighted (IDW) fill: each masked cell's Z is
the IDW mean of its ring/row/column/2-D anchors, emitted in the exact lattice
order (row-major over the original `base_points`) so stock's checks apply.
Keys are coordinate-normalized, so placement correctness never depends on list
ordering. The load-bearing guard is stock's **length** check; its coordinate
`isclose` comparison is log-only and tautological for MaskMesh (base_point
coordinates are emitted verbatim), which is why placement bugs must be caught by
the klippy-layer pins, not by hoping stock raises.

If the probed count disagrees with the plan (self-protection, e.g. rapid_scan
having probed the full grid), the shim hands the raw list to stock and records
"finalize length mismatch — raw passthrough to stock" in the status.

## Version warranty

Known-good klipper revisions are pinned in `KNOWN_GOOD`
(`fe4eb865`, `29d4ec2`). Anything else still verifies all seams at connect and
logs `mask_mesh: untested klipper version <ver> — masking active, seams
verified`; `MASKMESH_STATUS` reports the version plus `known_good=<bool>`.

## Diagnostics design

Every calibrate leaves one machine-readable record (`_last_run`):
`masked`, `kept`, `total`, `reason`, and the effective margin for masked runs.
Rules:

* every unmasked (native adaptive bbox) fallback carries a reason **and** the
  real grid size (`kept=0/0` after a 49-point fallback would otherwise read as
  "never calibrated");
* a disabled run derives no margin, so a stale margin is never attributed to it;
* a successful masked run additionally writes a file-only log line with polygon
  count and bbox, effective margin and the exact probed-cell coordinates, so any
  calibrate is reconstructable after the fact:

```
mask_mesh: run detail: 2 polygon(s) bbox[40.0,40.0-280.0,260.0]; margin 19.17 auto; probed cells: 40.0,40.0 78.3,40.0 78.3,76.7 40.0,76.7 231.7,223.3 270.0,223.3 270.0,260.0 231.7,260.0
```

An empty live `[exclude_object]` list must not shadow explicit `MASKMESH_SET`
polygons — otherwise the wrong reason gets attributed. Polygons are consumed
once, so a later direct `_BED_MESH_CALIBRATE` cannot silently reuse a stale
mask.
