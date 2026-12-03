# MaskMesh — shape-following adaptive bed mesh for Klipper

![CI](https://github.com/SartorialGrunt0/maskmesh/actions/workflows/ci.yml/badge.svg)

Stock `BED_MESH_CALIBRATE ADAPTIVE=1` probes the **bounding box** of your objects. On a large bed with a part in a corner, most of that calibration is wasted on empty space. MaskMesh instead probes only the lattice cells that **cover your object's silhouette**, then reconstructs a standard rectangular mesh. To everything downstream—`ZMesh`, probing order, profiles, Mainsail maps, and `Z_TILT`—the grid appears completely stock.

![Same bed, same 7x7 lattice, two ways to pick where to probe](docs/assets/stock-adaptive-vs-maskmesh.svg)

MaskMesh requires no modifications to Klipper source files (the seams are wrapped at startup and re-verified on every boot) and no slicer changes beyond the `EXCLUDE_OBJECT_DEFINE` lines you already receive from \"send exclude objects with G-code\" (OrcaSlicer) or Cura's default.

## Versus regular adaptive meshing

| | stock `ADAPTIVE=1` | MaskMesh |
|---|---|---|
| where it probes | the objects' union **bounding box** | cells **inside the polygons**, plus a margin |
| probes on the example layout | 25 | 15 |
| margin knob | `adaptive_margin`, default 0 | derived: `min(0.5 × probe spacing, 25 mm)` per calibrate |
| mesh handed downstream | rectangular grid | **the same** grid, with unprobed cells reconstructed from neighbors |
| setup needed | `[bed_mesh]` + object definitions | the same, plus `[exclude_object]` |
| on version drift | keeps going | **refuses to start** (re-verifies seams on boot); every fallback provides a reason |

## Install

### Prerequisites

An `[exclude_object]` section in your config tree (the wrapper macro raises without it), and a slicer that emits `EXCLUDE_OBJECT_DEFINE` lines.
Nothing else changes: masking engages on an ordinary adaptive calibrate.

### Installing

```bash
git clone https://github.com/SartorialGrunt0/maskmesh
cd maskmesh
sudo -u klipper ./install.sh      # install or upgrade (as the klipper user, no sudo needed for the writes)
sudo -u klipper ./install.sh uninstall
```

MaskMesh requires no modifications to Klipper source files (the seams are wrapped at startup and re-verified on every boot) and no slicer changes beyond the `EXCLUDE_OBJECT_DEFINE` lines you already receive from \"send exclude objects with G-code\" (OrcaSlicer) or Cura's default.

Non-default layouts: `--klipper-dir DIR --config-dir DIR`. If you have edited `mask_mesh_settings.cfg`, the installer keeps your version by default; `--force-config` replaces it (a backup is taken either way). `uninstall` removes only the managed parts.

To opt out without uninstalling: set `mask_enable: False` in `maskmesh/mask_mesh_settings.cfg`, then `FIRMWARE_RESTART`. Masking off also stops the macro injecting `ADAPTIVE=1`, so you get stock meshing exactly.

Full install contract, uninstall, ownership repair and the troubleshooting chain:
[docs/installation.md](docs/installation.md). Settings, commands and the complete list of calibrates that deliberately do **not** get masked:
[docs/configuration.md](docs/configuration.md).

## Is it working?

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49
```

This readout (from the `MASKMESH_STATUS` command) shows whether the mask is active, which Klipper version is covered, and the results of the last calibration. The `kept=8/49` value indicates how many cells were actually probed (the rest were reconstructed at the derived margin). A `— <reason>` suffix on that last line explains why a calibration might have reverted to the full grid.

If results seem incorrect, use this chain to investigate:
`MASKMESH_STATUS` $\rightarrow$ `grep mask_mesh klippy.log` (for per-run cell/polygon data) $\rightarrow$ `BED_MESH_PROFILE LIST`.

## Commands

| Command | What it does |
|---|---|
| `MASKMESH_STATUS` | Shows whether masking is on, which Klipper version is covered, and what the last calibrate actually did |
| `MASKMESH_SET POLYGONS=...` | Tells the next calibrate which shapes to mask — for when your slicer doesn't send them itself |
| `BED_MESH_CALIBRATE` | Still your normal call: it picks up the object shapes from your slicer automatically and runs adaptively unless you say otherwise |

Nothing else changes: the stock calibrate stays available under its renamed name (`_BED_MESH_CALIBRATE`), and no other command is touched.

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
