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

Two seams in stock `bed_mesh.py` (zero source modifications):

1. **`ProbeManager.generate_points`** — after stock adaptive logic sets
   up the full lattice, MaskMesh computes per-cell membership
   (point-in-polygon ∪ cells within `mask_margin` of a polygon edge),
   replans the probe path so kept cells run as contiguous row/column
   runs, and installs the reduced path via the public
   `update_probe_points` API.
2. **`probe_helper.finalize_callback`** — after probing, measured
   points are spliced back into the full lattice. Masked cells are
   filled by IDW (1/d) means of the ring/row/column/2D anchors around
   them, in the exact lattice order stock expects (`isclose`-checked by
   `probe_zlist_adjustments`, so any placement bug becomes a loud
   length/position error instead of a silent wrong mesh).

A tiny macro layer captures `printer.exclude_object.objects` polygons
into the extra before `_BED_MESH_CALIBRATE` runs, so no slicer changes
are needed beyond ordinary `EXCLUDE_OBJECT_DEFINE` lines.

Design law: **fail loud at every seam.** Unknown Klipper version,
unexpected callback wiring, empty kept-cell set, fill-plan anchors
missing — all raise config/runtime errors instead of quietly meshing
less of the bed.

## Layout

## Install (real printers)

```bash
./install.sh                      # install or upgrade
./install.sh uninstall            # remove cleanly
./install.sh --klipper-dir DIR --config-dir DIR   # non-default layout
```

Copies the extra into `klippy/extras`, drops the settings config under
`config/maskmesh/`, and adds an include line to `printer.cfg` inside a
`BEGIN/END-MASKMESH-INSTALL` marker block (idempotent; a one-time
`printer.cfg.maskmesh-bak` is taken; uninstall restores `printer.cfg`
byte-identical). Aborts early if the installed `bed_mesh.py` lacks a
seam we wrap; klippy startup re-verifies signatures for real.

## Layout

| path | what |
|---|---|
| `mask_geometry.py` | pure geometry: PIP, margin, membership, path planning, fill plan, expansion (coordinate-normalized keys) |
| `klippy/mask_mesh.py` | the `[mask_mesh]` extra; seam verification + install at `CONFIGFILE_READY` |
| `cfg/mask_mesh_settings.cfg` | user-facing `[mask_mesh]` + `BED_MESH_CALIBRATE` wrapper macro |
| `tests/test_mask_geometry.py` | unit suite (TDD, no klippy import needed) |
| `tests/klippy/vp/maskmesh_rig.cfg` | integration rig for the virtual printer |
| `scripts/vp_deploy.sh` | deploy/remove into the local virtual-printer container |
| `scripts/vp_enable_probe_switch.py` | injects the analytic (and XY-relief-capable) probe switch into the simulator |
| `scripts/vp_relief_test.py` | end-to-end: tilted-bed plane → masked calibrate → assert every cell |

## Validation status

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
* `mask_margin` default (2 mm) provisional — four real Orca slices
  (2026-11-25, `corpus/real/` + Telegram-sourced) show 2 vs 5 mm is a
  REAL choice on curved footprints: a Ø150 mm cone disc goes 4→12 kept
  cells (all 8 near-edge lattice points sit 4.1 mm outside the circle,
  inside a 50 mm-spacing lattice's edge band). 5 mm's mask matches the
  disc far better; 2 mm probes only the interior and interpolates the
  rim's XY sweep (see projection note above — the ring is open bed at
  tall-layer XYs, not contact area). Straight-edge parts: 2 ≡ 5. Margin should
  track lattice spacing (capture the ring just outside every edge),
  not a fixed 2 mm. Stock `adaptive_margin` defaults to 0 and is a
  distinct knob.
* Minimum-coverage floor: an object small enough to sit entirely
  between lattice points keeps its nearest cell (found via the
  synthetic corner-circle corpus — without this, sparse lattices probe
  nothing under the part).
* Cells are *kept or dropped whole*: partial cell coverage uses the
  margin rule, not area weighting (area weighting is a v2 candidate).

## Upstream path

Phase 4: run it on the Trident (.15) next to stock adaptive, compare
wall time and print-first-layer quality, then propose as an
`adaptive_mode: mask` option to Klipper's bed_mesh.
