# MaskMesh — shape-following adaptive bed mesh for Klipper

![CI](https://github.com/SartorialGrunt0/maskmesh/actions/workflows/ci.yml/badge.svg)

Stock `BED_MESH_CALIBRATE ADAPTIVE=1` probes the **bounding box** around your
objects. On a large bed with a part parked in a corner, most of that calibration
is spent probing empty bed. MaskMesh instead probes only the lattice cells that
actually **cover the object silhouettes**, then reconstructs the ordinary
rectangular mesh so everything downstream — `ZMesh`, probing order, profiles,
Mainsail maps, `Z_TILT` interaction — sees a completely stock grid.

![Same bed, same 7x7 lattice, two ways to pick where to probe](docs/assets/stock-adaptive-vs-maskmesh.svg)

No Klipper source file is modified (the seams are wrapped at startup and re-verified
every boot), and no slicer change is needed beyond the `EXCLUDE_OBJECT_DEFINE`
lines you already get from "send exclude objects with G-code" (OrcaSlicer) or
Cura's default.

## Versus regular adaptive meshing

| | stock `ADAPTIVE=1` | MaskMesh |
|---|---|---|
| where it probes | the objects' union **bounding box** | cells **inside the polygons**, plus a margin |
| probes on the example layout | 25 | 15 |
| margin knob | `adaptive_margin`, default 0 | derived: `min(0.5 × probe spacing, 25 mm)` per calibrate |
| mesh handed downstream | rectangular grid | **the same** rectangular grid, the unprobed cells reconstructed from their neighbours |
| setup needed | `[bed_mesh]` + object definitions | the same, plus `[exclude_object]` |
| on version drift | keeps going | **refuses to start** (seams re-verified); every full-grid fallback states its reason |

The trade is honest: what you gain is time and probe count, what you accept is
that unprobed cells are *reconstructed, not measured* — so the margin and the
fill anchors are what keep error bounded for mid-print re-levelling. Savings
grow with how scattered and small your layout is; read
[docs/trade-offs.md](docs/trade-offs.md) before trusting a masked mesh over a
steep unmeasured gradient.

## Install

### Prerequisites

An `[exclude_object]` section in your config tree (the wrapper macro raises
without it), and a slicer that emits `EXCLUDE_OBJECT_DEFINE` lines.
Nothing else changes: masking engages on an ordinary adaptive calibrate.

### Installing

```bash
git clone https://github.com/SartorialGrunt0/maskmesh
cd maskmesh
sudo -u klipper ./install.sh      # install or upgrade (as the klipper user, no sudo needed for the writes)
sudo -u klipper ./install.sh uninstall
```

Non-default layouts: `--klipper-dir DIR --config-dir DIR`. If you have edited
`mask_mesh_settings.cfg`, the installer keeps your version by default;
`--force-config` replaces it (a backup is taken either way). `uninstall`
removes only the managed parts.

To opt out without uninstalling: set `mask_enable: False` in
`maskmesh/mask_mesh_settings.cfg`, then `FIRMWARE_RESTART`. Masking off also
stops the macro injecting `ADAPTIVE=1`, so you get stock meshing exactly.

Full install contract, uninstall, ownership repair and the troubleshooting chain:
[docs/installation.md](docs/installation.md). Settings, commands and the complete
list of calibrates that deliberately do **not** get masked:
[docs/configuration.md](docs/configuration.md).

## Is it working?

```
mask_mesh: hooks armed=True enable=True margin=auto (factor 0.50 cap 25.0, derived 19.17 on last masked run)
klipper=fe4eb8659a known_good=True
last calibrate: masked=True kept=8/49
```

`masked=True kept=8/49` says the mask engaged and how much of the grid was
actually measured (that layout is the virtual-printer rig: 8 probed, 41
reconstructed at the derived 19.17 mm margin). A `— <reason>` suffix on that
last line says exactly why a calibrate fell back to the full grid. If the
numbers or the reason look wrong, the chain is `MASKMESH_STATUS` →
`grep mask_mesh klippy.log` (which carries the per-run cell list and polygon
bbox) → `BED_MESH_PROFILE LIST`.

## Commands

| Command | What it does |
|---|---|
| `MASKMESH_STATUS` | the readout above: hook state, the `known_good` warranty line, and the last calibrate's masked/kept/total with any fallback reason |
| `MASKMESH_SET POLYGONS='[[[x,y],…],…]'` | hand polygons to the next calibrate (one JSON list of rings, ≥3 `[x,y]` points each); consumed once, and live slicer excludes take precedence when present — this is the manual path when your slicer isn't sending them |
| `BED_MESH_CALIBRATE` | your existing call, now a wrapper: raises if `[exclude_object]` is missing while masking is on, feeds the live exclude polygons into the mask, forwards your params verbatim, and injects `ADAPTIVE=1` only when you didn't pass `ADAPTIVE` and masking is on |

Nothing else is registered: the stock `BED_MESH_CALIBRATE` stays reachable under its rename (`_BED_MESH_CALIBRATE`), and every other command is untouched.

## Appendix

* **[docs/how-it-works.md](docs/how-it-works.md)** — the wrapped seams, the
  calibrate step-by-step, membership and margin rules, the zero-reference
  contract, the splice, and how the Klipper v0.13 probe-result drift is handled.
* **[docs/installation.md](docs/installation.md)** — prerequisites, installer
  contract, abort conditions, uninstall, upgrade, ownership repair.
* **[docs/configuration.md](docs/configuration.md)** — every `[mask_mesh]` key,
  `MASKMESH_SET` / `MASKMESH_STATUS` semantics, status-template fields, fallback
  reason catalogue.
* **[docs/trade-offs.md](docs/trade-offs.md)** — what the mask does *not* promise
  (silhouette = max XY projection, not plastic contact), fill-quality limits,
  round beds, method exclusions.
* **[docs/development.md](docs/development.md)** — repo layout, the test
  inventory and how the klippy-layer pins must mirror real seam shapes, the
  virtual-printer rig, corpus sweeps, and how to regenerate the figure above.

Support notes:

* **Klipper versions.** All seams are re-verified at startup; tested revisions
  are pinned in `KNOWN_GOOD` (`fe4eb865`, `29d4ec2`) and an untested revision
  logs a warranty line and reports `known_good=False` in `MASKMESH_STATUS`
  rather than failing.
* **Conflicts.** KAMP's `Adaptive_Meshing` renames `BED_MESH_CALIBRATE` too;
  one rename per command is allowed, so uninstall it first (the installer
  detects it in your include tree).
* **Figure provenance.** The comparison image is generated by
  `scripts/make_readme_figure.py` from `mask_geometry` with the shipped defaults,
  so its probe counts are computed rather than drawn.
* **Upstream path.** Next step is an A/B on a real machine against stock
  adaptive, then proposing an `adaptive_mode: mask` option to Klipper's
  `bed_mesh`.
* **License.** MIT.
