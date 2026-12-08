# Development

## Layout

| path | what |
|---|---|
| `mask_geometry.py` | pure geometry: point-in-polygon, margin derivation, membership, probe-path planning, fill plan, lattice expansion (coordinate-normalized keys) |
| `klippy/mask_mesh.py` | the `[mask_mesh]` extra: seam verification, wrappers, mask application, splice |
| `cfg/mask_mesh_settings.cfg` | user-facing `[mask_mesh]` settings + the `BED_MESH_CALIBRATE` wrapper macro |
| `install.sh` | installer / uninstaller (see [installation](installation.md)) |
| `scripts/corpus_report.py` | offline report over sliced gcode: stock-adaptive vs mask, per file |
| `scripts/gen_corpus_gcode.py` | synthetic corpus generator (corner circles, rectangles, tapered parts) |
| `scripts/make_readme_figure.py` | regenerates the README figure from `mask_geometry` (see below) |
| `scripts/vp_*.py` / `vp_deploy.sh` | author's virtual-printer dev harness (see below) |
| `docs/` | the material the README intentionally keeps out |
| `tests/` | unit + klippy-layer pins and the installer battery |
| `corpus/` | synthetic gcodes; `corpus/real/` is gitignored (slicer slices) |

## Portable gates (what CI runs)

```bash
python -m pytest tests/ -q        # 188: geometry + klippy-layer + macro-render pins
bash tests/install_battery.sh     # 91 checks, PASS=*** FAIL=0
```

CI (`.github/workflows/ci.yml`) runs both on every push and PR; it installs
`pytest` and `jinja2` (the macro-render pin renders the shipped wrapper macro
under klipper's Jinja environment). The battery builds its fake trees from a
shallow `Klipper3d/klipper` clone, so `~/klipper` is only needed locally.

**Read the step log's own counters.** A green CI row proves nothing until the
`PASS=/FAIL=` line comes back with `FAIL=0` — the battery is scenario-based
and prints its own tally.

Unit suite, by file: `test_mask_geometry.py` (19), `test_klippy_layer.py` (60),
`test_derive_margin.py` (8), `test_min_coverage.py` (4), `test_offbed_reject.py`
(6), `test_corpus_report.py` (10), `test_first_layer.py` (74),
`test_macro_render.py` (7) — 188 collected. Read the counters, not this list, if
a run disagrees.

## Klippy-layer pins, not component tests

There is no klippy import in tests: `tests/test_klippy_layer.py` drives the real
`mask_mesh.py` against fake printers (`FakeProbeManager`, `FakeBedMesh`,
`FakeBedMeshV13`). The rule those fakes must obey: **mirror the seam's real
return shape**, read the target's `pull_probed_results`, not just the callback
call site. An object-form fake stayed green while real printers crashed twice
(v0.13 list positions, then 6-field `probe_result` namedtuples). Similarly,
`ZrefMode` is an int-constant class, so zero-ref pins compare integers.

`mask_mesh.py` uses `from . import mask_geometry`; tests import it standalone
— keep the `try/except ImportError` shim or the klippy-layer file cannot be
collected. A fake printer needs real `generate_points` /
`probe_finalize` attributes, or the seam preflight raises — no
reactor/GetStatusWrapper scaffolding is needed (the seam preflight never
renders a macro; the old `get_reactor()`/`assert_no_pause()` claim here
was stale, dropped on the round-2 audit).

## Virtual-printer rig (author's harness, not required for users)

`scripts/vp_deploy.sh`, `scripts/vp_enable_probe_switch.py`,
`scripts/vp_relief_test.py` and `tests/klippy/vp/maskmesh_rig.cfg` expect a
local `~/virtual-printer` container. They run an analytic tilted-plane bed
(`x/400 + y/800 - 0.355`): a full 49-point baseline plus a masked calibrate,
asserting every lattice cell.

Last recorded run on this harness: baseline fit `b=0.002500` (want 0.002500),
`c=0.001276` (want 0.001250); masked **8/49 probed at margin 19.17 mm (auto)**;
probed-cell deviation ≤0.1592 mm (tol 0.20), interpolated cells inside the
computed IDW bound. Absolute heights carry the simulator's trigger-timing
bias (0.00–0.11 mm, serpentine-parity pattern) — **gradients are the honest
invariant**, not Z values.

## Regenerating the README figure

```bash
python scripts/make_readme_figure.py     # -> docs/assets/stock-adaptive-vs-maskmesh.svg
```

It calls `mask_geometry.build_membership` / `derive_margin` with the shipped
defaults on a 350 mm bed with a 7×7 mesh, so the two probe counts in the
README (25 stock-adaptive vs 15 masked for that layout) are computed, not
drawn. If the shipped margin defaults ever change, regenerate rather than
redraw.

The rig test mirrors those constants too: `vp_relief_test.py` computes its
expected mask via `derive_margin` with `MARGIN_FACTOR`/`MARGIN_CAP` copied from
the shipped cfg — if config defaults change, sync the test constants or the
rig silently tests yesterday's rule. Cross-check any margin change against
klippy.log's own `masked calibrate: N/M (margin X auto)` line, not just the
test verdict.

## Offline corpus sweeps

```bash
python scripts/corpus_report.py <file.gcode ...> \
    --margin auto|<mm> --mesh-min 5,5 --mesh-max 345,345 --count 7,7
```

The script's built-in defaults mirror the virtual rig (30,30–270,270), **not**
a real machine — always pass the printer's real `[bed_mesh]` numbers. Real
slicer files carry `EXCLUDE_OBJECT_DEFINE ... NAME=... CENTER=... POLYGON=...`,
so any parser assumption about adjacency must be pinned against a real slice
before it is trusted.

## Upstream path

Phase 4: run it on the Trident (.15) next to stock adaptive, compare wall time
and first-layer quality, then propose it upstream to Klipper's `bed_mesh` as an
`adaptive_mode: mask` option. A/B protocol worth reusing: three arms on one
slice (stock full grid, stock `ADAPTIVE=1`, masked), driven over Moonraker,
detecting completion by REST polling plus the subsystem's own completion log
line, with the masked arm going through the production macro path
(`EXCLUDE_OBJECT_DEFINE` + `BED_MESH_CALIBRATE ADAPTIVE=1`) rather than hand-set
polygons.
