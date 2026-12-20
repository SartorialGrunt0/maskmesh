# Configuration

## `[mask_mesh]` settings

Set these in `maskmesh/mask_mesh_settings.cfg` (installed by `install.sh`;
add the include to `printer.cfg` yourself, above the SAVE_CONFIG block:
`[include maskmesh/mask_mesh_settings.cfg]`).
This file is yours to edit — an edited copy is kept on upgrade.

| key | default | meaning |
|---|---|---|
| `mask_enable` | `True` in the shipped file (`False` in code) | master switch. `False` ⇒ masking never engages: `BED_MESH_CALIBRATE ADAPTIVE=1` runs stock adaptive, a bare calibrate runs stock full-bed meshing. |
| `mask_margin` | unset = **derived** | pin a fixed dilation around the polygons in mm (disables the automatic rule). |
| `mask_margin_factor` | `0.5` | derived margin = `factor × d`, where `d` is the larger adapted probe spacing of this calibrate. |
| `mask_margin_cap` | `25.0` | upper bound (mm) on the derived margin, so coarse lattices don't dilate into a near-full grid. |
| `verbose` | `True` | echo calibrate diagnostics into the console/gcode response, not only `klippy.log`. After each masked calibrate this includes the probe map: one glyph per lattice cell (`o` probed under an object silhouette, `+` probed via added margin, `F` probed by the min-coverage floor, `.` interpolated) with the zero-reference point noted when it sits off-lattice. Unmasked runs never draw a map; every fallback but mask-kept-every-cell echoes its reason, which `MASKMESH_STATUS` always carries. |
| `object_source` | `polygon` (commented out in the shipped file) | how bed contact is decided: `polygon` = the slicer's projection polygons (the shipped behavior, byte-identical); `footprint` = first-layer extrusion occupancy, parsed from the file under print (prunes overhang/bridge shadow, keeps brim/raft contact); `island-bbox` = each connected footprint island's bounding box; `hybrid` = footprint ∧ polygon (a cell is kept only if BOTH signals claim contact). Derived sources parse only layer 1 (~0.1 s on a dense brim-heavy layer, paced). The fallback is **loud and uniform**: every derived mode returns to the polygon source (the shipped, real-device-verified path) and keeps masking, with the reason in `MASKMESH_STATUS`; polygon probes the projection only, so brim/raft contact outside the slicer's shapes is not measured. Prints sliced **by object** (sequential) are refused for derived modes (one layer-1 window sees only the first object) and fall back to polygon, which masks every defined object. Masking disables to the native adaptive bbox when the polygon source cannot carry the run — or for any other unmasked reason in the table below. The `polygon` default is deliberate: derived modes are opt-in until the real-device A/B ships a new default. |

The margin is the only knob that changes *what* gets probed; the derivation is
explained in [how-it-works](how-it-works.md) and its cost in
[trade-offs](trade-offs.md).

Stock's own `adaptive_margin` is a **different** knob (stock default `0`,
dilation of the adaptive bounding box) and does not control the mask.

## Commands

### `MASKMESH_STATUS`

Always safe, and the right first command after a restart:

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49 source=polygon
```

`known_good` is the warranty flag for an untested klipper revision; the
`— <reason>` suffix on the last line appears whenever masking was disabled
(stock probes the whole native adaptive bbox), and `kept/total` are the real
grid numbers of that calibrate.
`source=` names the object source that actually ran; derived modes add
`islands=N`, and a derived mode that fell back to `polygon` carries the
`(fallback: …)` note inline.

### `MASKMESH_SET`

Manually feed polygons — one JSON list of rings, each ring at least
three `[x, y]` points. **Read the caveat before reaching for this
command: on stock bed_mesh it cannot drive masking.** Masking follows
stock's adaptive verdict, and stock's `set_adaptive_mesh` requires at
least one live `[exclude_object]` object (bed_mesh.py:453-462); hand-set
polygons are consulted exactly when the live list is empty — the same
condition under which stock declines. The two inputs are mutually
exclusive: with live objects you mask from the live polygons; hand-set
polygons never reach the mask. Use `MASKMESH_SET` to inspect what the
mask WOULD select, for debugging, or on non-stock bed_mesh forks. For a
real masked calibrate use the production macro path (`EXCLUDE_OBJECT_DEFINE
...` + `BED_MESH_CALIBRATE ADAPTIVE=1`).

```
MASKMESH_SET POLYGONS='[[[10.0,10.0],[40.0,10.0],[40.0,40.0]]]'
_BED_MESH_CALIBRATE ADAPTIVE=1   # unmasked fallback with reason 'ADAPTIVE requested but stock declined adaptive meshing'
```

Semantics worth knowing:

* Polygons are **consumed once**: the next calibrate re-reads live
  `exclude_object` state, and the shipped wrapper macro's own `MASKMESH_SET`
  line overwrites hand-set polygons by design. So test through the production
  macro path (`EXCLUDE_OBJECT_DEFINE ...` + `BED_MESH_CALIBRATE ADAPTIVE=1`),
  not by hand-setting, unless you know why — and if you do hand-set, call
  the renamed `_BED_MESH_CALIBRATE` directly, or the wrapper's capture
  line will replace your polygons first.
* Selection order in `_apply_mask`: live `exclude_object` polygons win;
  an explicit `MASKMESH_SET` list is consulted only when the live list is
  empty — and since stock's adaptive verdict needs a non-empty live list,
  on stock that consultation never fires (unit-pinned in
  `tests/test_klippy_layer.py` as a selection-order note, not a flow).
* When both masking input sources are absent, the calibrate records
  `no object polygons available`.

## Status template fields

For dashboards and Jinja (`printer.mask_mesh`), from `get_status`:

| field | notes |
|---|---|
| `enable` | the switch as loaded |
| `masked`, `kept`, `total`, `reason` | the **last completed** calibrate; `reason` set only on an unmasked (native adaptive bbox) fallback |
| `margin` | last masked run's effective margin, else the configured fixed value; `None` = never masked and auto mode |
| `margin_auto` | `True` when no fixed `mask_margin` is pinned |

## Which calibrates do **not** get masked

Each records its reason, so `MASKMESH_STATUS` always explains itself:

| situation | recorded reason |
|---|---|
| `mask_enable: False` | `mask_enable is False (stock meshing)` |
| no `ADAPTIVE=1`, masking on | `calibrate ran non-adaptive (pass ADAPTIVE=1 to mask)` |
| `ADAPTIVE=1` given but stock declined adaptive (no `[exclude_object]` section, or no objects defined yet) | `ADAPTIVE requested but stock declined adaptive meshing` |
| no polygons anywhere | `no object polygons available` |
| `METHOD=rapid_scan` | `rapid_scan method active` |
| `METHOD=manual` | `manual probe method` |
| `faulty_zones` configured | `faulty regions configured` |
| round bed (`mesh_radius`) | `round bed (lattice is not a full rectangle; cells could be probed off-bed)` |
| lattice under 4 points | `grid too small` |
| polygons all outside the mesh area | `all polygons outside the mesh area (stale defines or bad coords?)` |
| membership pass aborted (pause/cancel mid-pass) | `mask membership aborted (<error>) — native adaptive bbox probed` |
| fewer than 3 cells survive margin growth | `mask selected N cells (<3) after margin growth — native adaptive bbox probed, every cell measured` |
| mask keeps every cell | `mask kept every lattice cell` |
| probed count ≠ plan | `finalize length mismatch — raw passthrough to stock` |

Derived `object_source` modes have one fallback shape, loud: they return to the
**polygon source** and keep masking. Polygon is the shipped, real-device-verified
path, so a derived failure (unreadable layer 1, missing file, a **by-object**
sequential slice) goes back to it rather than to the maximal native adaptive
bbox. The status line reads `source=polygon (fallback: <why>)`. As long as the
polygon source carries the run the calibrate stays `masked=True` with no
`— <reason>` suffix; if the polygon produces fewer than 3 surviving cells the run
disables and the suffix appears (below), while a mask that would keep every
lattice cell passes through unmasked (`masked=False`) instead.
Polygon probes the projection only, so brim/raft contact outside the slicer's
shapes is not measured — the fallback never probes the whole bed.

This also covers prints sliced **by object** (sequential): the parser captures
one contiguous layer-1 window, which contains only the first-printed object's
contact, so the witness refuses derived masking with `first layer covers N of M
objects (by-object/sequential print?)`. The polygon fallback is built from every
defined object, so the whole plate is still masked.

Masking hands probing back to stock (`masked=False`) for any reason in the
table above — not only when the polygon source cannot carry the run. The
`source=` field reports what actually ran: the pre-check disables (masking not
applicable) and a membership abort stamp `source=none`, because no object rule
ran or it aborted before stamping; a `<3` or kept-every-cell disable instead
re-stamps the source that ran, so a derived mode that fell back to polygon
before hitting `<3` reads `source=polygon (fallback: <why>)` together with the
`— <reason>` suffix, never a bare `source=none`.

The `<why>` strings, verbatim: `no [virtual_sdcard] configured`,
`no print file loaded`, `no layer marker found — cannot establish layer-1
boundary`, `gcode read failed mid-file: <error>`, `cannot read gcode file:
<error>`, `virtual_sdcard status unreadable (<error>)`, `parse aborted
(<error>)`, `first_layer module missing (re-run install.sh)`, `first layer
covers N of M objects (by-object/sequential print?)`, plus any arc-ambiguity
message from the parser.
