# Installation

## Prerequisites

1. **`[exclude_object]` in your config tree.** The wrapper macro raises
   on an `ADAPTIVE=1` calibrate without it (a bare `BED_MESH_CALIBRATE`
   runs stock meshing silently; it can be silenced — see opting out
   below). Klipper's built-in
   exclude-object support ships with `[exclude_object]`; Mainsail/Fluoroline
   "exclude objects" setups already have it.
2. **Your slicer emits `EXCLUDE_OBJECT_DEFINE` lines.** OrcaSlicer: the
   "send exclude objects with G-code" print setting. Cura emits them by default.
   Nothing else about the slicer needs to change — masking engages on a call
   with an explicit `ADAPTIVE=1` (`BED_MESH_CALIBRATE ADAPTIVE=1`); a bare
   `BED_MESH_CALIBRATE` is stock full-bed meshing.
3. **No other `BED_MESH_CALIBRATE` renamer.** KAMP's `Adaptive_Meshing` renames
   the same command; klipper honours one rename per command, so the two
   macros collide (silently last-loaded-wins in some layouts, startup error in
   others). The installer resolves your **include tree** and aborts when it finds
   a competing renamer — commented-out lines are inert, dated `printer-*.cfg`
   backups inside `config/` are not scanned, includes are. Uninstall KAMP's
   adaptive meshing first.
4. A `[bed_mesh]` section, obviously; `MASKMESH_STATUS` and the seam check
   both complain if it is missing.

## Run it as the printer's klipper user

```bash
git clone https://github.com/SartorialGrunt0/maskmesh
cd maskmesh
sudo -u klipper ./install.sh        # install, or upgrade over an old copy
```

Every write lands inside the klipper user's home
(`klipper/klippy/extras`, `printer_data/config`), so no sudo is needed — and
the script **refuses to run as root**, because root-owned files there break
klipper's `SAVE_CONFIG` permissions later.

If MaskMesh was ever installed with sudo on this machine, repair ownership
first, then install/uninstall as the printer user:

```bash
sudo chown -R klipper /home/klipper/klipper/klippy/extras/mask_* \
                    /home/klipper/printer_data/config
```

## Commands

```bash
./install.sh                      # install / upgrade
./install.sh uninstall            # remove the installed files
./install.sh --klipper-dir DIR --config-dir DIR    # non-default layout
./install.sh --force-config       # replace an edited settings file
```

Directory detection order for each: explicit flag → `$KLIPPER_DIR` /
`$CONFIG_DIR` → `~/klipper` and `~/printer_data/config`. If the layout is
unusual, pass the flags — the installer aborts with a clear message when
`klippy/extras` is not under the resolved klipper dir.

## What the installer touches

| target | what |
|---|---|
| `<klipper>/klippy/extras/mask_mesh.py` | the `[mask_mesh]` extra |
| `<klipper>/klippy/extras/mask_geometry.py` | the pure-geometry module it imports |
| `<klipper>/klippy/extras/first_layer.py` | the layer-1 parser the derived object sources use |
| `<config>/maskmesh/mask_mesh_settings.cfg` | `[mask_mesh]` settings + `BED_MESH_CALIBRATE` wrapper macro |
| `<config>/maskmesh-update.cfg` | Moonraker update-manager registration, when `moonraker.conf` exists (plus exactly one include line in `moonraker.conf`) |

The three extras are **symlinks into your clone** (what makes update-manager
pulls a complete deploy — see Updating below); the settings file is a copy,
and it stays yours.

`printer.cfg` is **never edited**. After installing, add the include
yourself:

```ini
[include maskmesh/mask_mesh_settings.cfg]
```

The installer prints that line, and says so when the include is already
present in your load tree. It must sit **above** the `#*# ...` SAVE_CONFIG
autosave header — an include below that header makes klipper treat it as a
modification after the block and **silently discard every saved value**
(probe `z_offset`, profiles, PID tuning). When the include is present but
below the header, install warns and leaves the file alone.

* Re-running upgrades in place (symlinks re-point, the settings file is
  recopied or kept) and keeps exactly one of each.
* A `maskmesh/mask_mesh_settings.cfg` you have edited is **kept** (a backup is
  taken; use `--force-config` to replace it). Unedited files are overwritten on
  upgrade.

## Updating via Moonraker's update manager

The extras are symlinks into the clone, and that is what makes Moonraker's
update manager a complete deploy path here: it pulls the clone and restarts
Klipper, and the restart loads the code the pull just wrote. No installer
step is involved — Moonraker never executes install scripts from update
repos, which is exactly why the install uses symlinks. `install.sh`
registers this automatically when `moonraker.conf` exists: it writes
`maskmesh-update.cfg` (its `path:`/`origin:` point at the actual checkout
and its real git remote, so a fork registers the fork) and adds exactly one
`[include maskmesh-update.cfg]` line to `moonraker.conf` — the file it
otherwise never touches, and an inline `[update_manager maskmesh]` you wrote
yourself is left alone. The registered section has this shape (the installer
writes your actual absolute checkout path plus the clone's real remote and
branch):

```ini
[update_manager maskmesh]
type: git_repo
path: ~/maskmesh
origin: https://github.com/SartorialGrunt0/maskmesh.git
primary_branch: main
managed_services: klipper
```

Field notes:

* `path` is the clone. A leading `~` expands to the home of the user Moonraker
  itself runs as, so on a multi-user (kiauh) layout give the absolute path
  where you cloned — that user needs write access there (the `git pull`), and
  the klipper user needs read access (the symlinks).
* `primary_branch: main` must be stated; Moonraker's default is `master`.
* `managed_services: klipper` is the hook that turns the update into the
  deploy: Moonraker restarts the Klipper service after pulling this repo,
  and the restart lands on the symlinks. (Moonraker's git update also syncs
  declared dependencies — venv requirements, apt packages, npm — but those
  are app-shaped hooks, and MaskMesh has nothing to declare.)

What that covers, and what it deliberately does not:

* The extras: automatic for files already installed. A release that **adds** a
  shipped file needs one `install.sh` re-run — the update manager pulls the
  clone and restarts Klipper, but it cannot create a new symlink (this release
  adds `first_layer.py`, so existing installs re-run `install.sh` once).
* `maskmesh/mask_mesh_settings.cfg`: never touched by an update — your
  tuning is yours. New shipped defaults land in the clone's `cfg/` for
  comparison, or re-run `install.sh --force-config` to replace (backup is
  taken first).
* Manual alternative: `git pull` in the clone, then restart the Klipper
  **service** (`sudo systemctl restart klipper`). `FIRMWARE_RESTART` re-runs
  startup in the same process and does NOT re-import changed Python modules —
  it will keep running the old code. Re-running `install.sh` is also needed
  after MOVING the clone, or when a release adds a shipped file.

Two known side effects, neither a fault:

* `install.sh` places three symlinks into your Klipper checkout, so
  Moonraker's **Klipper** entry may report
  `Repo has untracked source files: ['klippy/extras/mask_mesh.py', ...]` on
  the update page. Moonraker flags every untracked `.py` inside a tracked
  repo — expected noise for any plugin installed outside its own repo, not
  corruption.
* The clone is load-bearing: move or delete it and Klipper fails loudly at
  startup (missing module). Re-point from the new location:
  `sudo -u klipper ./install.sh`.

Removing MaskMesh from Moonraker: `install.sh uninstall` deletes
`maskmesh-update.cfg` and its include line (your `moonraker.conf` is left
equivalent to before the install — the one include line removed; a file that
lacked a trailing newline gets one added on install and keeps it); a manually
added section and the clone are yours to remove. Restart Moonraker afterward —
a live section pointed at a deleted repo keeps a flagged update entry.

## It aborts before writing anything when

* another `BED_MESH_CALIBRATE` renamer is active in the resolved include tree;
* a required `bed_mesh` seam signature is missing (checked against your
  klipper checkout);
* you are running as root.

It **warns** (and continues) when `[exclude_object]` is absent from the
config tree — that scan is conservative and checks `printer.cfg` plus
flat `*.cfg` siblings in the config dir, not nested includes, and not
`mask_enable` — and when an include line sits below the SAVE_CONFIG
header (every such line is reported, not just the first).

Uninstall removes the installed files and keeps the `.maskmesh-bak.*` backups
it made (if older installs or upgrades left `.maskmesh-bak.*` files inside
`maskmesh/` — the pre-fix upgrade path wrote them there — they are moved
out to the config root before uninstall tries to remove the directory). It never touches `printer.cfg`. A literal
`[include maskmesh/mask_mesh_settings.cfg]` line is named file by file —
remove it yourself, or klipper refuses to start once the included file is
gone. A glob include (`[include maskmesh/*.cfg]`) has no such line, and
klipper TOLERATES an unmatched glob: after uninstall nothing errors, but
maskmesh silently never loads — comment or remove the glob that pulls
`maskmesh/` in if you want it fully out. Klipper startup
re-verifies the seams for real, so a version drift that appears after install
is a startup error, not a mysteriously worse mesh.

## Verifying a fresh install

First command after (re)start:

```
MASKMESH_STATUS
```

Expect `hooks armed=True ... klipper=<hash> known_good=True ... last calibrate:
masked=False kept=0/0` with no reason suffix (nothing has calibrated yet);
after setting `mask_enable: False` and restarting (no calibrate needed — the
reason derives immediately) the same line ends `— mask_enable is False
(stock meshing)`. After your first real calibrate the
same line reports `masked=True kept=<n>/<total>` with the margin used. A masked line with an
unexpected reason suffix (or `masked=False` after a print with objects defined)
means masking chose an unmasked fallback (native adaptive bbox) — the reason
tells you which, and `grep mask_mesh klippy.log` gives the detail.

## Opting out without uninstalling

Set `mask_enable: False` in `maskmesh/mask_mesh_settings.cfg` and
`FIRMWARE_RESTART`. With masking disabled, `BED_MESH_CALIBRATE ADAPTIVE=1` runs
stock adaptive meshing and a bare `BED_MESH_CALIBRATE` runs stock full-bed
meshing — the opt-out is pinned by a test, not by prose.

## Troubleshooting chain

1. `MASKMESH_STATUS` — hooks armed, version warranty, margin policy and the
   last derived value, last calibrate `masked/kept/total source=… — reason`
   (derived object sources add `islands=N`, or a `(fallback: …)` note when a
   derived source fell back to polygons — see configuration.md).
2. `grep mask_mesh klippy.log` — fallback reasons plus the file-only
   `run detail:` line (polygons, bbox, margin, exact probed-cell list).
3. `BED_MESH_PROFILE LIST` — confirms what bed_mesh actually stored.

### Two traps that are not MaskMesh's fault

Before blaming the mask for a bad first layer, rule these out:

* **A `BED_MESH_PROFILE LOAD=<name>` after the calibrate call.** A stock
  calibrate saves into `default`, so a later stale `LOAD` is a harmless no-op;
  an adaptive or masked calibrate saves under an `adaptive-*` name, so the same
  stale `LOAD` silently replaces the fresh mesh with an old on-disk one and the
  print runs on garbage Z. Comment the `LOAD` in place.
* **A crash-restart since the last calibrate.** The autosave block is only
  written on a clean shutdown, and adaptive profiles never persist at all.
  Check REST `bed_mesh.profile_name` plus the `#*#` sections of `printer.cfg`
  before asserting what is on the bed.
