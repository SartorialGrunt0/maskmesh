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

Then add this line to `printer.cfg`:

```ini
[include maskmesh/mask_mesh_settings.cfg]
```

Restart Klipper after adding it.

### Uninstalling

```bash
sudo -u klipper ./install.sh uninstall
```

Remove `[include maskmesh/mask_mesh_settings.cfg]` after uninstalling.

## How to use `mask_mesh_settings.cfg`

> **Note:** For ease of use and understanding, all MaskMesh configuration is contained inside of `mask_mesh_settings.cfg`. Any change you wish to make to masking specifically can be found here, and takes effect on a firmware restart.

- Masking:
  - `mask_enable:` The master switch, set to `True` in the shipped file. Set it to `False` and every calibrate runs the stock full-bed mesh, hooks armed or not — the quickest way to A/B MaskMesh against stock on one machine. Set it to `False` rather than deleting or commenting the line: a missing setting also means disabled, but silently, and re-enabling later means remembering where the line belonged.
- Object source — which rule decides whether a lattice cell touches the print:
  - `object_source:` Shipped commented out, which means `polygon`: the calibrate keeps cells inside the slicer's object polygons — what MaskMesh has always done. Uncomment and choose one of:
    - `polygon` — the slicer's word: cell contact = inside an `EXCLUDE_OBJECT_DEFINE` projection. Works on any file the slicer annotates.
    - `footprint` — the plastic's word: cells the layer-1 extrusion actually crossed, parsed from the file being printed. Sheds probes the projection only implies (bridges, overhangs, tapered parts) and sees contact the projection doesn't (brims); needs a loaded print file.
    - `island-bbox` — footprint's coarse form: one rectangle per connected contact chunk, so coverage comes back boxy. Mostly diagnostics; can equal stock on long diagonal parts.
    - `hybrid` — footprint AND polygon: a cell is probed only when both rules agree. The derived modes' coverage claim bounded by the projection; on files with clean annotations it matches `footprint` cell-for-cell.
    Any hiccup reading the first layer (unparsable file, nothing loaded) runs the `polygon` rule instead — a fallback can only add coverage, never lose it — and the status line says so: `source=polygon (fallback: no print file loaded)`.
- Margin — a cell is probed if it is inside an object polygon or within the margin of an edge; cells beyond it are reconstructed from the probed ring (for the derived sources, the same margin dilates the measured contact):
  - `mask_margin_factor:` The auto margin as a fraction of one adapted probe spacing, so the ring widens and narrows with mesh density automatically. By default this value is `0.5`. Raise it for a wider probed ring (more probes, closer to stock behavior); lower it to spend fewer probe points.
  - `mask_margin_cap:` The ceiling, in millimeters, on that auto margin. By default this value is `25.0`. It only binds on coarse lattices, where half a probe spacing would otherwise reach far across empty bed; raise it if you want the wider ring probed there anyway.
  - `mask_margin:` Shipped commented out. Uncomment it to pin a fixed distance in millimeters, which bypasses the auto rule (and its cap) entirely — useful when you want the exact behavior of a fixed-mm adaptive margin.
  - `verbose:` By default `True`: each calibrate echoes what the mask actually did (kept count, margin used, fallback reason) to the console. Set to `False` to keep the console clean; `MASKMESH_STATUS` still reports the same facts on demand.
- Do not edit the `BED_MESH_CALIBRATE` macro at the bottom of the file. It is the pass-through that captures the live object polygons from `[exclude_object]` and hands the call to stock meshing; removing or editing it disables masking no matter what the settings above say.

## Is it working?

Run `MASKMESH_STATUS` after a calibrate:

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49 source=polygon
```

`kept=8/49` is how many cells were actually probed; the rest were reconstructed at the derived margin. `source=` is which object rule actually ran — a derived mode that fell back reports `source=polygon (fallback: ...)`, never the configured word. With a derived source the line also carries the contact-island count, e.g. `source=footprint islands=2`. A `— <reason>` suffix on that last line says why a calibrate reverted to the full grid.

## Commands

| Command | What it does |
|---|---|
| `MASKMESH_STATUS` | Shows whether masking is on, which Klipper version is covered, and what the last calibrate actually did |
| `MASKMESH_SET POLYGONS=...` | Sets shapes manually — inspection/debug only: on stock bed_mesh masking always follows the live `[exclude_object]` verdict, so hand-set polygons never drive it alone (see configuration.md) |
| `BED_MESH_CALIBRATE ADAPTIVE=1` | Calls the MaskMesh adaptive mesh. A bare `BED_MESH_CALIBRATE` stays stock full-bed meshing |

## Troubleshooting

* **The mask is on, but the calibrate ran the full grid.**
  Read the `— <reason>` suffix on the `last calibrate` line in `MASKMESH_STATUS`: e.g. `no object polygons available` (your slicer didn't emit `EXCLUDE_OBJECT_DEFINE` lines), or `calibrate ran non-adaptive (pass ADAPTIVE=1 to mask)`.
* **A derived `object_source` keeps reporting `source=polygon (fallback: ...)`.**
  The first layer could not be read from the print in progress, so the safe superset ran. `no print file loaded` means the calibrate ran outside a print (the file is only known mid-print); `cannot read` / a parse error names the file problem. `grep mask_mesh klippy.log` shows the run-detail line with segment and cell counts for whichever rule ran.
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
