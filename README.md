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

- If you are not using the Klipper default file paths, pass `--klipper-dir DIR --config-dir DIR` when calling `install.sh`.
- To replace an edited `mask_mesh_settings.cfg` with the shipped copy on install, pass `--force-config`.
- If `moonraker.conf` is found, install also registers MaskMesh with Moonraker's update manager — a `maskmesh-update.cfg` file plus one include line, both removed again by uninstall.

Then add this line to `printer.cfg`:

```ini
[include maskmesh/mask_mesh_settings.cfg]
```

Restart Klipper after adding it.

### Updating

The registered update manager pulls the clone and restarts Klipper. It covers files that are already installed; if a release **adds** a shipped file, run `install.sh` once more so it can create the new symlink (this release adds `first_layer.py`). A manual `git pull` needs a Klipper **service** restart — `FIRMWARE_RESTART` re-runs startup in the same process and does not re-import changed Python modules.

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

Remove `[include maskmesh/mask_mesh_settings.cfg]` after uninstalling. A Moonraker registration added at install is removed by uninstall itself; if you added the `[update_manager maskmesh]` section manually, delete it yourself.

## How to use `mask_mesh_settings.cfg`

> **Note:** For ease of use and understanding, all MaskMesh configuration is contained inside of `mask_mesh_settings.cfg`. Any change you wish to make to masking specifically can be found here, and takes effect on a firmware restart.

- Masking:
  - `mask_enable:` The master switch, shipped `True`. Set it to `False` and every calibrate runs the stock full-bed mesh — the quickest way to A/B MaskMesh against stock.
- Object source — which rule decides whether a probe point touches your print:
  - `object_source:` Commented out in the shipped file, which means `polygon` (what MaskMesh has always done). Uncomment to choose one of the four below.
    - `polygon` — Probes inside the shapes your slicer drew. Works on any annotated file.
    - `footprint` — Probes where the plastic actually lay on layer 1. Saves the most probes on bridges, overhangs, and tapered parts; only while printing a file.
    - `island-bbox` — One rectangle per connected blob of contact. Boxier coverage, useful mostly for diagnostics; can match stock on long diagonal parts.
    - `hybrid` — Probes where both rules agree. Fewest probes that never leave the slicer's shapes; matches `footprint` on cleanly annotated files.
    If the first layer can't be read, every derived mode falls back to `polygon` — the shipped, real-device-verified path — and says why on the status line (`source=polygon (fallback: ...)`). Polygon probes the projection only, so brim/raft contact outside the slicer's shapes is not measured; the fallback never probes the whole bed. Prints sliced **by object** (sequential) are refused for derived modes: one layer-1 window only contains the first-printed object, so the witness refuses derived masking and the mode falls back to `polygon`, which is built from every defined object and still masks the whole plate.
- Margin — cells near an object's edge get probed too; everything else is reconstructed from them:
  - `mask_margin_factor:` How wide that extra ring is, as a fraction of probe spacing. By default this value is `0.5`; raise it for more probes, lower it for fewer.
  - `mask_margin_cap:` The ring's ceiling, in millimeters. By default this value is `25.0`, so a coarse mesh doesn't probe far across empty bed.
  - `mask_margin:` Shipped commented out; uncomment to pin a fixed ring distance and bypass the auto rule (and its cap) entirely.
  - `verbose:` By default `True`: each calibrate echoes what it kept to the console. `MASKMESH_STATUS` reports the same facts on demand either way.
- Do not edit the `BED_MESH_CALIBRATE` macro at the bottom of the file — it is what hands the live object shapes to meshing, and removing it disables masking no matter what the settings above say.

## Is it working?

Run `MASKMESH_STATUS` after a calibrate:

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49 source=polygon
```

`kept=8/49` is how many cells were actually probed; the rest were reconstructed at the derived margin. `source=` is which object rule actually ran — a derived mode that fell back reports what ran, never the configured word, and no object rule at all reports `source=none`. With a derived source the line also carries the contact-island count, e.g. `source=footprint islands=2`. A `— <reason>` suffix on that last line says why a calibrate reverted to the native adaptive bbox (stock probing every cell of it).

## Commands

| Command | What it does |
|---|---|
| `MASKMESH_STATUS` | Shows whether masking is on, which Klipper version is covered, and what the last calibrate actually did |
| `MASKMESH_SET POLYGONS=...` | Sets shapes manually — inspection/debug only: on stock bed_mesh masking always follows the live `[exclude_object]` verdict, so hand-set polygons never drive it alone (see configuration.md) |
| `BED_MESH_CALIBRATE ADAPTIVE=1` | Calls the MaskMesh adaptive mesh. A bare `BED_MESH_CALIBRATE` stays stock full-bed meshing |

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
