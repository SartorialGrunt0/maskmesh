<p align="center"><img src="docs/assets/logo.svg" alt="MaskMesh" width="620"/></p>

# MaskMesh — shape-aware adaptive bed mesh for Klipper

![CI](https://github.com/SartorialGrunt0/maskmesh/actions/workflows/ci.yml/badge.svg)

Stock `BED_MESH_CALIBRATE ADAPTIVE=1` probes the **bounding box** of your objects.
On a large bed with a part in a corner, most of that calibration is wasted on empty space.
MaskMesh is a Klipper plugin that probes only the points **within your object's silhouette**, skips the rest, then reconstructs a standard rectangular mesh for compatibility.

**[Key Features](#key-features)** • [Stock Adaptive Mesh vs. MaskMesh](#stock-adaptive-mesh-vs-maskmesh) • [Install](#install) • [Is it working?](#is-it-working) • [Commands](#commands) • [Troubleshooting](#troubleshooting) • [Appendix](#appendix)

![Same bed, same 7x7 lattice, two ways to pick where to probe](docs/assets/stock-adaptive-vs-maskmesh.svg)

## Key Features

* **No wasted probes**
  - Probes only the points your objects' silhouette actually covers.
  - Optional `object_source` modes measure contact from the print's actual layer-1 extrusion instead of trusting the slicer's projection alone.
* **No Klipper source changes**
  - The adaptive seams are wrapped at startup and re-verified on every boot; an untested Klipper revision is flagged (`known_good=False`) rather than silently trusted.
* **Stock output downstream**
  - The reconstructed mesh is a normal rectangular grid, so `ZMesh`, probing order, profiles, Mainsail maps, and `Z_TILT` all see exactly what they would with stock adaptive.

## Stock Adaptive Mesh vs. MaskMesh

| | stock `ADAPTIVE=1` | MaskMesh |
|---|---|---|
| where it probes | the objects' **bounding box** | probe points **within the objects' boundaries**, with margin |
| probes on the example layout | 25 | 15 |
| margin | `adaptive_margin`, default 0 | derived: `min(0.5 × probe spacing, 25 mm)` per calibrate |
| mesh handed downstream | rectangular grid | **the same** grid, with unprobed cells reconstructed from neighbors |

### Savings vs full bed mesh

| Object shape | stock `ADAPTIVE=1` | mask_mesh `polygon` | mask_mesh `hybrid` |
|---|---|---|---|
| Objects with large overhangs | 51% | 51% | 22% |
| Objects with large overhangs and a brim | 51% | 51% | 33% |
| Objects with small footprint but large silhouette | 33% | 24% | 8% |
| Large curvy (S-shape) object | 86% | 78% | 71% |
| Small object on each corner of the bed | 86% | 37% | 24% |
| Wide rectangle | 57% | 57% | 57% |
| 45-degree rectangle | 100% | 14% | 14% |

Percentages are based on test objects on a 7x7 mesh grid. Results will vary by geometry and bed mesh configuration.

## Install

### Prerequisites

The same requirements as stock klipper adaptive bed mesh and cancel object support.

- Add `[exclude_object]` to your `printer.cfg`
- Ensure `EXCLUDE_OBJECT_DEFINE` is enabled in your slicer (Most slicers, including OrcaSlicer and Cura, emit them by default for Klipper printers).

Note: Delta kinematics and Bed Scanner probes are not supported.

### Installing

```bash
git clone https://github.com/SartorialGrunt0/maskmesh
cd maskmesh
sudo -u klipper ./install.sh      # install or upgrade
```

- If you are not using the Klipper default file paths, pass `--klipper-dir DIR --config-dir DIR` when calling `install.sh`.
- To replace an edited `mask_mesh_settings.cfg` with the shipped copy on install, pass `--force-config`.
- If `moonraker.conf` is found, install also registers MaskMesh with Moonraker's update manager — a `maskmesh-update.cfg` file plus one include line, both removed again by uninstall.

Then add this line to `printer.cfg`:

```ini
[include maskmesh/mask_mesh_settings.cfg]
```
Modify your print start macro to call `BED_MESH_CALIBRATE ADAPTIVE=1` if not already configured.

Restart Klipper after adding it.

### Updating

The Mask Mesh install adds an entry to the moonraker update manager to keep it up to date.

```ini
[update_manager maskmesh]
type: git_repo
path: ~/maskmesh
origin: https://github.com/SartorialGrunt0/maskmesh.git
primary_branch: main
managed_services: klipper
```

### Uninstalling

```bash
sudo -u klipper ./install.sh uninstall
```

Remove `[include maskmesh/mask_mesh_settings.cfg]` after uninstalling.

## How to use `mask_mesh_settings.cfg`

> **Note:** All MaskMesh configuration is contained inside of `mask_mesh_settings.cfg`. Masking changes can be found here, and takes effect on a firmware restart.

- Masking:
  - `mask_enable:` Defaults to `True`. Set it to `False` stock Klipper behavior.
- Object source — defines the masking method:
  - `object_source:` Commented out in the shipped file, and uses the default mode. Uncomment to choose one of the four below.
    - `polygon` — Probes any point within the silhouette shape of the object. Best compatibility, saves probes on non square/round objects or spaced out objects. 
    - `footprint` — Probes any point within the first layer of the objects. Saves probes on bridges, overhangs, and tapered parts in addition to the benefits of polygon. Can be throw off by large brims, distant purge lines, or other non-object geometry.
    - `island-bbox` — One rectangle per footprint of contact. Boxier coverage, useful mostly for diagnostics; can match stock on long diagonal parts.
    - `hybrid` — Probes where both polygon and footprint align. Fewest probes that matches `footprint` on cleanly annotated files without its disadvantages.
> **Note:** If the first layer can't be read, or print **by object** is used, footprint, hybrid, and island-bbox fall back to `polygon` method.
- Margin — adds additional probes near an object's edge; everything else is reconstructed:
  - `mask_margin_factor:` How wide that extra ring is, as a fraction of probe spacing. By default this value is `0.5`; raise it for more probes, lower it for fewer.
  - `mask_margin_cap:` The ring's ceiling, in millimeters. By default this value is `25.0`, so a coarse mesh doesn't probe far across empty bed.
  - `mask_margin:` Uncomment to pin a fixed distance and bypass the auto method (and its cap).
  - `verbose:` By default `True`: each calibrate echoes what it kept to the console. `MASKMESH_STATUS` reports the same facts.
- Do not edit the `BED_MESH_CALIBRATE` macro at the bottom of the file — it is what hands the live object shapes to meshing, and removing it disables masking.

## Is it working?

Run `MASKMESH_STATUS` after a calibrate:

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49 source=polygon
```

`kept=8/49` is how many cells were probed; the rest were reconstructed. `source=` is which object rule ran — a derived mode that fell back reports the fallback method, if no object rule is used it reports `source=none`.

## Commands

| Command | What it does |
|---|---|
| `MASKMESH_STATUS` | Shows whether masking is on, which Klipper version is covered, and what the last calibrate actually did |
| `MASKMESH_SET POLYGONS=...` | Sets shapes manually — inspection/debug only: on stock bed_mesh masking always follows the live `[exclude_object]` verdict, so hand-set polygons never drive it alone (see configuration.md) |
| `BED_MESH_CALIBRATE ADAPTIVE=1` | Calls the MaskMesh adaptive mesh. A bare `BED_MESH_CALIBRATE` calls stock full-bed meshing |

## Troubleshooting

* **The mask is on, but the calibrate probed the whole native bbox.**
  Read the `— <reason>` suffix on the `last calibrate` line in `MASKMESH_STATUS`: e.g. `no object polygons available` (your slicer didn't emit `EXCLUDE_OBJECT_DEFINE` lines), or `calibrate ran non-adaptive (pass ADAPTIVE=1 to mask)`.
* **A derived `object_source` reports `source=polygon (fallback: ...)`.**
  The first layer could not be read from the print in progress, so the mode fell back to the polygon source — the shipped, real-device-verified path — and says why on the status line. Polygon probes the projection only, so brim/raft contact outside the slicer's shapes is not measured. `no print file loaded` means the calibrate ran outside a print (the file is only known mid-print); `cannot read` / a parse error names the file problem; `covers N of M objects` means a **by-object** (sequential) slice, where one layer-1 window cannot see every object (the polygon fallback still masks every defined object). `grep mask_mesh klippy.log` shows the run-detail line with segment and cell counts for whichever rule ran.
* **Klipper config errors on startup.**
  Usually a seam mismatch, or a second plugin that renames `BED_MESH_CALIBRATE` (KAMP's `Adaptive_Meshing` does too; one rename per command is allowed, so uninstall KAMP first — the installer detects it in your include tree).
* **Status shows `known_good=False`.**
  That Klipper revision isn't in the pinned test set. The mask still runs, but a warranty line is logged and the coverage claim doesn't apply.
* **The mask ran, but the print (or the heightmap) behaves like an older, different mesh.**
  Look for a `BED_MESH_PROFILE LOAD=...` line running *after* your calibrate call, typically in a start macro. Stock Klipper saves an adaptive calibrate — masked or not — only as a session-scoped `adaptive-…` profile and never writes `default`, so loading any stored profile afterwards silently discards the calibrate you just paid for. The same `LOAD` line is a harmless no-op after a *plain* calibrate, which is how such lines survive in old macros. Comment it out (or keep it ahead of the calibrate); loading before a calibrate is always safe.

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
