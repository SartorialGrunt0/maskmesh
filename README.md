<p align="center"><img src="docs/assets/logo.svg" alt="MaskMesh" width="620"/></p>

# MaskMesh — shape-aware adaptive bed mesh for Klipper

![CI](https://github.com/SartorialGrunt0/maskmesh/actions/workflows/ci.yml/badge.svg)

Stock `BED_MESH_CALIBRATE ADAPTIVE=1` probes the **bounding box** of your objects.
On a large bed with a part in a corner, most of that calibration is wasted on empty space.
MaskMesh instead probes only the points **within your object's silhouette**, then reconstructs a standard rectangular mesh.

**[Key Features](#key-features)** • [Stock Adaptive Mesh vs. MaskMesh](#stock-adaptive-mesh-vs-maskmesh) • [Install](#install) • [Is it working?](#is-it-working) • [Commands](#commands) • [Troubleshooting](#troubleshooting) • [Appendix](#appendix)

![Same bed, same 7x7 lattice, two ways to pick where to probe](docs/assets/stock-adaptive-vs-maskmesh.svg)

## Key Features

* **No wasted probes**
  - Probes only the points your objects' silhouette actually covers.
* **No Klipper source changes**
  - The adaptive seams are wrapped at startup and re-verified on every boot; an untested Klipper revision is flagged (`known_good=False`) rather than silently trusted.
* **No parameter passing**
  - The mask shapes come straight from your slicer's `EXCLUDE_OBJECT_DEFINE` lines — nothing to type at calibrate time.
* **Stock output downstream**
  - The reconstructed mesh is a normal rectangular grid, so `ZMesh`, probing order, profiles, Mainsail maps, and `Z_TILT` all see exactly what they would with stock adaptive.

## Stock Adaptive Mesh vs. MaskMesh

| | stock `ADAPTIVE=1` | MaskMesh |
|---|---|---|
| where it probes | the objects' **bounding box** | probe points **within the objects' boundaries**, with margin |
| probes on the example layout | 25 | 15 |
| margin | `adaptive_margin`, default 0 | derived: `min(0.5 × probe spacing, 25 mm)` per calibrate |
| mesh handed downstream | rectangular grid | **the same** grid, with unprobed cells reconstructed from neighbors |

## Install

### Prerequisites

Add `[exclude_object]` to your `printer.cfg`, and use a slicer that emits `EXCLUDE_OBJECT_DEFINE` lines (OrcaSlicer: enable "send exclude objects with G-code"; Cura emits them by default).

Note: Delta kinematic 3D printers are not supported.

### Installing

```bash
git clone https://github.com/SartorialGrunt0/maskmesh
cd maskmesh
sudo -u klipper ./install.sh      # install or upgrade
```

Then add this line to `printer.cfg`, **above** the `#*# … SAVE_CONFIG` block:

```ini
[include maskmesh/mask_mesh_settings.cfg]
```

The installer prints the exact line for you and never edits `printer.cfg` itself. Placement matters: an include below the autosave header makes Klipper silently discard every saved value (probe `z_offset`, profiles, PID tuning). Restart Klipper after adding it.

- If you are not using the Klipper default file paths, pass `--klipper-dir DIR --config-dir DIR` when calling `install.sh`.
- To replace an edited `mask_mesh_settings.cfg` with the shipped copy on install, pass `--force-config`.

### Uninstalling

```bash
sudo -u klipper ./install.sh uninstall
```

Removes the installed files; `printer.cfg` is never touched. Remove the `[include maskmesh/mask_mesh_settings.cfg]` line yourself — Klipper refuses to start once the included file is gone.

## Is it working?

Run `MASKMESH_STATUS` after a calibrate:

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49
```

`kept=8/49` is how many cells were actually probed; the rest were reconstructed at the derived margin. A `— <reason>` suffix on that last line says why a calibrate reverted to the full grid.

## Commands

| Command | What it does |
|---|---|
| `MASKMESH_STATUS` | Shows whether masking is on, which Klipper version is covered, and what the last calibrate actually did |
| `MASKMESH_SET POLYGONS=...` | Tells the next calibrate which shapes to mask if your slicer doesn't define them |
| `BED_MESH_CALIBRATE ADAPTIVE=1` | The only form that masks — adaptive and shape-following. A bare `BED_MESH_CALIBRATE` stays stock full-bed meshing |

## Troubleshooting

* **The mask is on, but the calibrate ran the full grid.**
  Read the `— <reason>` suffix on the `last calibrate` line in `MASKMESH_STATUS`: e.g. `no object polygons available` (your slicer didn't emit `EXCLUDE_OBJECT_DEFINE` lines), or `calibrate ran non-adaptive (pass ADAPTIVE=1 to mask)`.
* **Klipper config errors on startup.**
  Usually a seam mismatch, or a second plugin that renames `BED_MESH_CALIBRATE` (KAMP's `Adaptive_Meshing` does too; one rename per command is allowed, so uninstall KAMP first — the installer detects it in your include tree).
* **Status shows `known_good=False`.**
  That Klipper revision isn't in the pinned test set. The mask still runs, but a warranty line is logged and the coverage claim doesn't apply.

## Appendix

* **[docs/how-it-works.md](docs/how-it-works.md)** — The core mechanics: wrapped seams, calibration steps, margin rules, and Klipper v0.13 probe-drift handling.
* **[docs/installation.md](docs/installation.md)** — Detailed setup: installation contract, abort conditions, upgrade paths, and ownership repair.
* **[docs/configuration.md](docs/configuration.md)** — The full `[mask_mesh]` registry, command semantics, and the fallback reason catalogue.
* **[docs/trade-offs.md](docs/trade-offs.md)** — Limitations: what the mask doesn't promise (silhouette vs. contact), fill-quality limits, and method exclusions.
* **[docs/development.md](docs/development.md)** — Repo layout, test inventory, and how to reproduce the comparison figures.

Support notes:

* **Klipper versions.** All seams are re-verified at startup; tested revisions are pinned in `KNOWN_GOOD` (`fe4eb865`, `29d4ec2`) and an untested revision logs a warranty line and reports `known_good=False` in `MASKMESH_STATUS` rather than failing.
* **Conflicts.** KAMP's `Adaptive_Meshing` renames `BED_MESH_CALIBRATE` too; one rename per command is allowed, so uninstall it first (the installer detects it in your include tree).
* **Figure provenance.** The comparison image is generated by `scripts/make_readme_figure.py` from `mask_geometry` with the shipped defaults, so its probe counts are computed rather than drawn.
* **Upstream path.** Next step is an A/B on a real machine against stock adaptive, then proposing an `adaptive_mode: mask` option to Klipper's `bed_mesh`.
* **License.** MIT.
