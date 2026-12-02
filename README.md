# MaskMesh — shape-following adaptive bed mesh for Klipper

Stock `bed_mesh` adaptive mode probes the **bounding box** of the objects
you define. On a big bed with a tall corner part, that wastes most of a
calibration on empty bed. MaskMesh instead probes only the lattice cells
that actually **cover the object silhouettes**, then reconstructs the
ordinary rectangular mesh so that everything downstream — `ZMesh`,
bicubic probing, profiles, Mainsail maps, `Z_TILT` interaction — sees a
completely stock 7×7-style grid.

```
stock adaptive:   #######      MaskMesh:       ##......#
                  #######                        ##......#
                  #######                        ##......#
                  #######      (cells over the   ##......#
                  #######       object polygons    .......##
                  #######       + margin)          .......##
                  #######                           ......###
```

## How it works

Verified, wrapped seams in stock `bed_mesh.py` (zero source modifications):

1. **`ProbePointsHelper.start_probe`** — the real calibrate boundary
   (`BED_MESH_CALIBRATE` → `update_config` → `generate_points` →
   `start_probe`): after stock adaptive logic has set up the full
   lattice, MaskMesh computes per-cell membership
   (point-in-polygon ∪ cells within `mask_margin` of a polygon edge;
   margin defaults to DERIVED = `min(0.5 x adapted spacing, 25mm)`,
   see trade-offs), replans the probe path so kept cells run as
   contiguous row/column runs, and installs the reduced path via the
   public `update_probe_points` API. Diagnostic callers (`bed_mesh`
   dump paths) pass through `update_config`/`generate_points` but
   never reach `start_probe`, so they cannot disturb the last-calibrate
   record; `generate_points` stays wrapped for plan hygiene.
2. **`probe_helper.finalize_callback`** — after probing, measured
   points are spliced back into the full lattice. Masked cells are
   filled by IDW (1/d) means of the ring/row/column/2D anchors around
   them, in the exact lattice order stock expects. The load-bearing
   guard here is stock's LENGTH check (`probe_finalize` fails loudly
   on any count mismatch); its coordinate `isclose` comparison is
   log-only AND tautological for us (we emit base_point coordinates
   verbatim), so placement correctness rests on coordinate-keyed fill
   plans plus the klippy-layer pins in `tests/test_klippy_layer.py` —
   not on stock raising.

A tiny macro layer captures `printer.exclude_object.objects` polygons
into the extra before `_BED_MESH_CALIBRATE` runs (defaulting
`ADAPTIVE=1`, since masking engages only on an adaptive calibrate —
same contract as stock adaptive), so no slicer changes are needed
beyond ordinary `EXCLUDE_OBJECT_DEFINE` lines.

Design law: **fail loud at every seam.** Unknown Klipper version,
unexpected callback wiring, empty kept-cell set, fill-plan anchors
missing — all raise config/runtime errors instead of quietly meshing
less of the bed.

To diagnose a live install, run `MASKMESH_STATUS`: it reports hook
arm state, the Klipper-version warranty, the margin setting (its
derivation policy in auto mode), and the last calibrate's `masked=<bool> kept=<kept>/<total>` — with a
`— reason` suffix whenever masking fell back to the full grid, so
a fallback always explains itself with honest grid numbers. In auto
margin mode the margin line also reports the value derived on the
last masked run.

## Install (real printers)

Prerequisites: your printer's config tree must have an `[exclude_object]`
section (the wrapper macro raises without it), and your slicer must emit
`EXCLUDE_OBJECT_DEFINE` lines — in OrcaSlicer that's the "send exclude
objects with G-code" print setting (Cura emits them by default). No other
slicer changes are needed: masking engages on an ordinary adaptive
`BED_MESH_CALIBRATE`. To opt out without uninstalling, set
`mask_enable: False` in `maskmesh/mask_mesh_settings.cfg` and restart
(FIRMWARE_RESTART). With masking disabled the macro also stops injecting
`ADAPTIVE=1`, so calibrates run stock full-bed meshing exactly.

```bash
./install.sh                      # install or upgrade
./install.sh uninstall            # remove cleanly
./install.sh --klipper-dir DIR --config-dir DIR   # non-default layout
```

Run it as the printer's klipper user (`sudo -u klipper ./install.sh`) —
it needs no sudo and refuses to run as root, because root-owned files in
the install dirs break klipper's SAVE_CONFIG permissions. If MaskMesh
was ever installed with sudo on this machine, fix ownership first
(`sudo chown -R <klipper-user> <klipper-home>/printer_data/config
<klipper-home>/klipper/klippy/extras/mask_*` with absolute paths —
run from any shell), then the uninstall runs as the
printer user.

Copies the extra into `klippy/extras`, drops the settings config under
`config/maskmesh/`, and adds an include line to `printer.cfg` inside a
`BEGIN/END-MASKMESH-INSTALL` marker block placed ABOVE the `#*#
SAVE_CONFIG` autosave header (an include below that header makes
klipper silently discard every saved value). Idempotent; every run
that edits `printer.cfg` first writes a timestamped
`printer.cfg.maskmesh-bak.*`; uninstall removes only the managed block.
Malformed marker blocks, CRLF files, a second `BED_MESH_CALIBRATE`
renamer (KAMP), or missing seams abort BEFORE anything is written. An
edited `maskmesh/mask_mesh_settings.cfg` is kept (use `--force-config`
to replace it). klippy startup re-verifies seam signatures for real.

## Layout

| path | what |
|---|---|
| `mask_geometry.py` | pure geometry: PIP, margin, membership, path planning, fill plan, expansion (coordinate-normalized keys) |
| `klippy/mask_mesh.py` | the `[mask_mesh]` extra; seam verification + install at `klippy:connect` |
| `cfg/mask_mesh_settings.cfg` | user-facing `[mask_mesh]` + `BED_MESH_CALIBRATE` wrapper macro |
| `tests/test_mask_geometry.py` | unit suite (TDD, no klippy import needed) |
| `tests/test_klippy_layer.py` | klippy-layer pins (fake printer: zero-ref, stale state, fail-loud seams) |
| `tests/klippy/vp/maskmesh_rig.cfg` | integration rig for the virtual printer |
| `scripts/vp_deploy.sh` | deploy/remove into the local virtual-printer container |
| `scripts/vp_enable_probe_switch.py` | injects the analytic (and XY-relief-capable) probe switch into the simulator |
| `scripts/vp_relief_test.py` | end-to-end: tilted-bed plane → masked calibrate → assert every cell |

## Validation status

Run the portable gates with:

```bash
python -m pytest tests/ -q        # unit geometry + klippy-layer pins
bash tests/install_battery.sh     # installer scenarios (needs a ~/klipper checkout)
```

Both run in CI on every push and pull request. The `vp_*` scripts and
`tests/klippy/vp/maskmesh_rig.cfg` are the author's virtual-printer dev
harness (they expect a local `~/virtual-printer` rig); they are not needed
to use or test MaskMesh.

* Unit geometry: green (`pytest tests/`).
* Virtual-printer integration: green. `vp_relief_test.py` runs a full
  49-point baseline plus a masked (6/49) calibrate against an analytic
  tilted-plane bed (`x/400 + y/800 - 0.355`): fitted gradients match
  the commanded surface (b exact), every probed cell lands on the
  plane within the simulator's trigger-timing envelope (≤0.16 mm), and
  interpolated cells stay inside the computed IDW-vs-plane bound.

## Known trade-offs (from the design review)

* Reporting interpolated cells as measured is the core bargain; the
  margin dilation plus the fill anchors keep error bounded for
  mid-print re-level use, but a masked cell over a steep unmeasured
  gradient is the residual risk class.
* Silhouette = max XY PROJECTION, not bed contact. The slicer's
  `EXCLUDE_OBJECT_DEFINE` polygon spans the whole object envelope
  (real case: a cone standing on a Ø25 mm foot with a Ø150 mm top —
  polygon is the Ø150 rim). On tapered/tall parts no kept cell is
  under the foot (closest was 35 mm out); the min-coverage floor is
  satisfied by inside-projection cells and never fires for the foot.
  Stock adaptive has the identical blind spot (same bbox, same
  lattice), so this is no regression — but it means the mask promises
  "probe near the print's XY sweep", not "probe under the plastic".
  v2 candidates: centroid-keep per object (1 cell, cheap, also
  harmless-on-rings) or first-layer extrusion envelope parsing for
  true contact area.
* `mask_margin` default is DERIVED, not a fixed mm: `min(0.5 x adapted
  spacing, 25 mm)`, computed per calibrate from the planned lattice
  (a fixed margin is a fixed fraction of one CELL whose size changes
  every print — real-slice proof: a cone's ring points sat 4.1 mm
  outside the rim edge, missed by 2 mm and captured by 5 mm). The
  guarantee: every part edge has a probe within factor x d of it;
  masks become placement/scale-invariant. Cost is a perimeter tax
  (~perimeter/d ring cells), so long-thin parts keep noticeably more
  (Spanner 4→16 of 36) while compact parts barely move (ArmParts 3→6).
  Explicit `mask_margin` pins the old behavior; `mask_margin_factor` /
  `mask_margin_cap` tune the derivation. Verified end-to-end: VP rig
  reports `8/49 (margin 19.17 auto)`, matching the computed
  expectation exactly. Stock `adaptive_margin` defaults to 0 and is a
  distinct knob.
* Minimum-coverage floor: an object small enough to sit entirely
  between lattice points keeps its nearest cell (found via the
  synthetic corner-circle corpus — without this, sparse lattices probe
  nothing under the part).
* Cells are *kept or dropped whole*: partial cell coverage uses the
  margin rule, not area weighting (area weighting is a v2 candidate).
* Fill quality: masked z values are convex combinations of real
  probes, so no filled cell can overshoot its anchors. But anchor
  SPANS are not bounded — a diagonal staircase layout can leave a
  masked cell anchored to cells several lattice steps away (or, with
  very few kept cells, one-sided IDW over as little as one probe).
  Fewer kept cells than ~sqrt(total) means the mesh is mostly
  interpolation, not measurement; `MASKMESH_STATUS` reports kept/total
  so a low-information run is visible.
* Round beds (`mesh_radius`) are unsupported by design: stock's base
  points are a DISC, not a rectangle, so a rectangular membership
  would plan probes outside the printable radius. Masking disables
  itself loudly on round beds.

## Upstream path

Phase 4: run it on the Trident (.15) next to stock adaptive, compare
wall time and print-first-layer quality, then propose as an
`adaptive_mode: mask` option to Klipper's bed_mesh.
