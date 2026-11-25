# Prior-art comparison: whi-tw/klipper-adaptive-mesh ("ABM") vs MaskMesh

Axis: probe-planning + integration mechanics (not UI). Date: 2026-11-23.
Source read: full clone @ scratch `am/`, 29 commits, README self-declares
"Work in Progress - Not production-ready".

## Their design (evidence)

- Pure gcode-macro layer, zero klippy python. `BED_MESH_CALIBRATE` renamed
  (`macros/BED_MESH_CALIBRATE.vars.py:1`), one real stock calibrate **per
  object** using public params only:
  `_BED_MESH_CALIBRATE PROFILE=ABM_<NAME> MESH_MIN=.. MESH_MAX=.. PROBE_COUNT=.. ALGORITHM=..`
  (`macros/BED_MESH_CALIBRATE.gcode:160`).
- Regions are object **bounding boxes** (`object.polygon | min/max`,
  lines 96–99), clamped to configured mesh bounds — not shape-following.
- Probe count = ceil(bbox/spacing)+1, min 3 (lagrange) / 4 (bicubic),
  algorithm switch at >6 points (lines 116–131).
- Mid-print activation by profile swap at each `EXCLUDE_OBJECT_START`
  (`macros/EXCLUDE_OBJECT_START.gcode:1–25`).
- Fallback arm = union-bbox single mesh ≈ stock adaptive (lines 52–93).
- Fuzz option for tap/klicky bed wear (lines 62–67); probe-dock hooks.
- `multi_mesh_min_width` is declared but dead (`gcode:34` TODO).
- Tests + CI + a fake-printer Jinja harness (`tests/`, `fake_printer/`).

## Head-to-head (Corner corpus: 4x r18 circles, 39mm lattice)

| arm | probes | synthetic cells | seams |
|---|---|---|---|
| stock adaptive | 36 (full bed 6x6) | 0 | none |
| MaskMesh | 4 + fill | 32 IDW | none (one mesh) |
| ABM | 36 (4 x 3x3 min-meshes) | 0 | profile swap between objects |

Diagonal-rect fixture: ABM bbox ~103x94 -> 16 probes; MaskMesh -> 5.

## Where ABM beats MaskMesh

1. **Every probe is a measurement** — no IDW-filled cells anywhere.
2. **Zero monkeypatching** — public gcode API only, so Klipper upgrades
   cannot break it. Our #1 risk (seam signature drift) is structurally absent
   for them.
3. Quality-of-life: point fuzz (tap wear), probe-dock attach hooks.
4. Real test suite + CI culture.

## Where MaskMesh beats ABM

1. **Probe count**: bbox-per-object >= mask always; 3x3 floor per object
   means N-object sparse prints cost 9N probes (Corner: 36 vs 4).
2. **Continuity**: one mesh, one serpentine run-planned path. ABM switches
   active profile mid-layer; any geometry spanning two objects (brim, prime
   line, touching parts) gets compensation from whichever mesh started last,
   possibly extrapolating outside its rect.
3. Mid-print recalibration = N sequential calibrates for them, 1 for us.
4. They never solve the shape problem — per-object regions are still
   axis-aligned bounding boxes (their S-shape prints a rectangle mesh).

## Verdict

Neither dominates; they trade probes-for-truth with public-API robustness,
we trade synthetic-fill for minimality with one extra internal seam.
Actions:

1. Phase-4 Trident A/B gains arm C = ABM as baseline (free prior art).
2. Their zero-patch posture strengthens the pre-Trident hardening list
   (signature-mismatch -> disable-not-brick; reconsider if a pure-macro
   MaskMesh front-end is worth prototyping for the upstream PR — geometry
   stays identical, delivery via macro would trade our one seam for the
   same per-object/multi-profile machinery; likely NOT: run-planning a
   single masked lattice in Jinja is what pushed us to klippy).
3. Adopt: fuzz option (tap/klicky wear) — cheap, klippy-side, real value.

NOT recommended: multi-profile switching machinery (breaks mesh continuity),
bounding-box regions (regression to stock adaptive's waste).
