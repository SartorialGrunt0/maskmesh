#!/usr/bin/env bash
# install.sh scenario battery — synthetic roots only, never real configs
set -u
set +e  # scenarios capture expected nonzero rcs; an inherited -e would
        # abort mid-run (caught: `bash -e` died at S4 before the tail)
R="${MM_TEST_SCRATCH:-$HOME/.maskmesh-install-test}"
REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." >/dev/null 2>&1 && pwd)"
[ -n "$REPO" ] || { echo "battery: cannot locate repo root" >&2; exit 2; }
rm -rf "$R"; mkdir -p "$R"

mkroot() {  # $1 = root name
    local root="$R/$1"
    mkdir -p "$root/klipper/klippy/extras" "$root/printer_data/config"
    cp ~/klipper/klippy/extras/bed_mesh.py ~/klipper/klippy/extras/probe.py \
       "$root/klipper/klippy/extras/"
    cat > "$root/klipper/klippy/extras/README_ignore" <<'EOF'
# def generate_points exists here as a comment only — preflight must
# still pass on the real bed_mesh.py we copied
EOF
}

PASS=0; FAIL=0
ck() { if eval "$2"; then echo "PASS $1"; PASS=$((PASS+1)); else echo "FAIL $1"; FAIL=$((FAIL+1)); fi; }

# ---- S1: fresh install NEVER edits printer.cfg; prints the NEXT STEP
# include line; the saved autosave value stays put.
mkroot s1
printf '[printer]\n[bed_mesh]\n[exclude_object]\n#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n#*#\n#*# [probe]\n#*# z_offset = 2.450\n' > "$R/s1/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s1/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >"$R/s1.log" 2>&1; rc=$?
ck S1-exit "[[ $rc -eq 0 ]]"
ck "S1 printer.cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s1/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"
ck "S1 prints NEXT STEP" "grep -q 'NEXT STEP' '$R/s1.log'"
ck "S1 names the include line" "grep -qF '[include maskmesh/mask_mesh_settings.cfg]' '$R/s1.log'"
ck "S1 no backup file" "! ls '$R/s1/printer_data/config/'*.maskmesh-bak* >/dev/null 2>&1"
ck "S1 first_layer extra installed" "[[ -f '$R/s1/klipper/klippy/extras/first_layer.py' ]]"
# object_source must ship INACTIVE: a commented line keeps default
# 'polygon' = byte-identical behavior (dark-ship law, plan Phase 1)
ck "S1 shipped object_source line commented" "grep -qE '^#[[:space:]]*object_source' '$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg'"

# ---- S2: idempotent upgrade, still zero printer.cfg writes
"$REPO/install.sh" --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >>"$R/s1.log" 2>&1; rc=$?
ck S2-rerun "[[ $rc -eq 0 ]]"
ck "S2 printer.cfg still untouched" "[[ '$md5a' == \$(md5sum '$R/s1/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"

# ---- S3: uninstall byte-identity (fresh root, install, uninstall)
mkroot s3
printf '[printer]\n[bed_mesh]\n[exclude_object]\nmcu: foo\n#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n#*#\n#*# [probe]\n#*# z_offset = 2.450\n' > "$R/s3/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s3/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s3/klipper" --config-dir "$R/s3/printer_data/config" >/dev/null 2>&1; rc=$?
ck "S3 install ok" "[[ $rc -eq 0 ]]"
"$REPO/install.sh" uninstall --klipper-dir "$R/s3/klipper" --config-dir "$R/s3/printer_data/config" >"$R/s3.log" 2>&1; rc=$?
ck "S3 uninstall ok" "[[ $rc -eq 0 ]]"
md5b=$(md5sum "$R/s3/printer_data/config/printer.cfg" | cut -d' ' -f1)
ck "S3 byte-identical uninstall" "[[ '$md5a' == '$md5b' ]]"
ck "S3 both extras removed" "[[ ! -f '$R/s3/klipper/klippy/extras/mask_mesh.py' && ! -f '$R/s3/klipper/klippy/extras/mask_geometry.py' && ! -f '$R/s3/klipper/klippy/extras/first_layer.py' ]]"
ck "S3 mode preserved" "[[ \$(stat -c %a '$R/s3/printer_data/config/printer.cfg') == 644 ]]"
ck "S3 no include note when include absent" "! grep -q 'still included' '$R/s3.log'"

# ---- S3b: user added the include themselves -> install detects it, and
# uninstall warns about the dangling include (never edits it)
mkroot s3b
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include maskmesh/mask_mesh_settings.cfg]\n' > "$R/s3b/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s3b/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s3b/klipper" --config-dir "$R/s3b/printer_data/config" >"$R/s3b.log" 2>&1; rc=$?
ck "S3b install ok" "[[ $rc -eq 0 ]]"
ck "S3b detects existing include" "grep -q 'already present' '$R/s3b.log'"
ck "S3b no NEXT STEP" "! grep -q 'NEXT STEP' '$R/s3b.log'"
"$REPO/install.sh" uninstall --klipper-dir "$R/s3b/klipper" --config-dir "$R/s3b/printer_data/config" >"$R/s3b-un.log" 2>&1; rc=$?
ck "S3b uninstall exits 0" "[[ $rc -eq 0 ]]"
ck "S3b uninstall warns dangling include" "grep -q 'still included' '$R/s3b-un.log'"
ck "S3b uninstall leaves printer.cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s3b/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"
ck "S3b settings file gone" "[[ ! -f '$R/s3b/printer_data/config/maskmesh/mask_mesh_settings.cfg' ]]"

# ---- S3c: include below the SAVE_CONFIG header -> warn, never edit
mkroot s3c
printf '[printer]\n[bed_mesh]\n[exclude_object]\n#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n#*#\n#*# [probe]\n#*# z_offset = 2.450\n[include maskmesh/mask_mesh_settings.cfg]\n' > "$R/s3c/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s3c/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s3c/klipper" --config-dir "$R/s3c/printer_data/config" >"$R/s3c.log" 2>&1; rc=$?
ck "S3c install ok" "[[ $rc -eq 0 ]]"
ck "S3c warns placement" "grep -q 'BELOW' '$R/s3c.log'"
ck "S3c cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s3c/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"

# ---- S3d: include ABOVE the header AND a DUPLICATE BELOW it -> must still
# warn: the user followed the placement advice, forgot the old copy, and
# values below the header would still be discarded (head -1 silenced this)
mkroot s3d
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include maskmesh/mask_mesh_settings.cfg]\n#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n#*#\n[include maskmesh/mask_mesh_settings.cfg]\n' > "$R/s3d/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s3d/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s3d/klipper" --config-dir "$R/s3d/printer_data/config" >"$R/s3d.log" 2>&1; rc=$?
ck "S3d install ok" "[[ $rc -eq 0 ]]"
ck "S3d warns duplicate below header" "grep -q 'BELOW' '$R/s3d.log'"
ck "S3d cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s3d/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"

# ---- S4: CRLF printer.cfg is now harmless (nothing is edited)
mkroot s4
printf '[printer]\r\n[bed_mesh]\r\n[exclude_object]\r\n' > "$R/s4/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s4/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s4/klipper" --config-dir "$R/s4/printer_data/config" >"$R/s4.log" 2>&1; rc=$?
ck "S4 CRLF install ok" "[[ $rc -eq 0 ]]"
ck "S4 CRLF cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s4/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"

# ---- S5: symlinked printer.cfg stays a symlink and is not rewritten
mkroot s5
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s5/printer_data/config/real.cfg"
ln -s real.cfg "$R/s5/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s5/klipper" --config-dir "$R/s5/printer_data/config" >/dev/null 2>&1; rc=$?
ck "S5 install ok" "[[ $rc -eq 0 ]]"
ck "S5 still a symlink" "[[ -L '$R/s5/printer_data/config/printer.cfg' ]]"
ck "S5 target untouched" "! grep -q 'maskmesh' '$R/s5/printer_data/config/real.cfg'"

# ---- S6: no trailing newline, no SAVE block -> untouched
mkroot s6
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include macros.cfg]' > "$R/s6/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s6/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s6/klipper" --config-dir "$R/s6/printer_data/config" >/dev/null 2>&1; rc=$?
ck "S6 install ok" "[[ $rc -eq 0 ]]"
ck "S6 no-newline cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s6/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"

# ---- S8: KAMP-style renamer IN THE LOAD TREE (included) -> abort
mkroot s8
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include kamp.cfg]\n' > "$R/s8/printer_data/config/printer.cfg"
printf '[gcode_macro BED_MESH_CALIBRATE]\nrename_existing: _BED_MESH_CALIBRATE\ngcode:\n  _BED_MESH_CALIBRATE\n' > "$R/s8/printer_data/config/kamp.cfg"
"$REPO/install.sh" --klipper-dir "$R/s8/klipper" --config-dir "$R/s8/printer_data/config" >"$R/s8.log" 2>&1; rc=$?
ck "S8 aborts on renamer" "[[ $rc -ne 0 ]] && grep -qi 'renamer' '$R/s8.log'"
ck "S8 cfg untouched" "! grep -q 'maskmesh' '$R/s8/printer_data/config/printer.cfg'"

# ---- S8b: dated config backup holding a KAMP renamer is NOT in the
# include tree -> must NOT abort (false positive seen on real printer)
mkroot s8b
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s8b/printer_data/config/printer.cfg"
printf '[gcode_macro BED_MESH_CALIBRATE]\nrename_existing: _BED_MESH_CALIBRATE\ngcode:\n  _BED_MESH_CALIBRATE\n' > "$R/s8b/printer_data/config/printer-20250530_143936.cfg"
"$REPO/install.sh" --klipper-dir "$R/s8b/klipper" --config-dir "$R/s8b/printer_data/config" >"$R/s8b.log" 2>&1
ck "S8b backup-only renamer installs" "grep -q 'installed:' '$R/s8b.log'"

# ---- S8c: commented-out renamer (user disabled their KAMP) -> clean
mkroot s8c
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include KAMP_Settings.cfg]\n' > "$R/s8c/printer_data/config/printer.cfg"
printf '#[MaskMesh A/B: disabled] [include ./KAMP/Adaptive_Meshing.cfg]\n' > "$R/s8c/printer_data/config/KAMP_Settings.cfg"
mkdir -p "$R/s8c/printer_data/config/KAMP"
printf '[gcode_macro BED_MESH_CALIBRATE]\n#rename_existing: _BED_MESH_CALIBRATE\ngcode:\n  M117 dead\n' > "$R/s8c/printer_data/config/KAMP/Adaptive_Meshing.cfg"
"$REPO/install.sh" --klipper-dir "$R/s8c/klipper" --config-dir "$R/s8c/printer_data/config" >"$R/s8c.log" 2>&1
ck "S8c commented renamer installs" "grep -q 'installed:' '$R/s8c.log'"

# ---- S9: modern-real bed_mesh.py passes the seam preflight (S1 used it)
ck "S9 real-klipper preflight" "grep -q 'installed:' '$R/s1.log'"

# ---- S10: user tuning in settings cfg survives upgrade
printf 'mask_margin: 7.0\n' >> "$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg"
"$REPO/install.sh" --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >"$R/s10.log" 2>&1
ck "S10 tuning kept" "grep -q 'mask_margin: 7.0' '$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
ck "S10 says kept" "grep -q 'kept your edited' '$R/s10.log'"
"$REPO/install.sh" --force-config --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >"$R/s10b.log" 2>&1
ck "S10 force replaces" "! grep -q 'mask_margin: 7.0' '$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg'"

# ---- S11: missing-seam bed_mesh aborts BEFORE writing anything
mkroot s11
grep -v 'def generate_points' ~/klipper/klippy/extras/bed_mesh.py > "$R/s11/klipper/klippy/extras/bed_mesh.py"
cp ~/klipper/klippy/extras/probe.py "$R/s11/klipper/klippy/extras/"
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s11/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s11/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s11/klipper" --config-dir "$R/s11/printer_data/config" >"$R/s11.log" 2>&1; rc=$?
ck "S11 aborts" "[[ $rc -ne 0 ]]"
ck "S11 cfg untouched, no backup" "[[ '$md5a' == \$(md5sum '$R/s11/printer_data/config/printer.cfg' | cut -d' ' -f1) ]] && ! ls '$R/s11/printer_data/config/'*.maskmesh-bak* >/dev/null 2>&1"
ck "S11 no extras written" "[[ ! -f '$R/s11/klipper/klippy/extras/mask_mesh.py' ]]"

# ---- S12: installer writes no bytecode. The old check used `git status`
# for pycache, but __pycache__/*.pyc are gitignored — it could not fail.
# Check the FILESYSTEM after a real install instead.
mkroot s12
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s12/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s12/klipper" --config-dir "$R/s12/printer_data/config" >"$R/s12.log" 2>&1; rc=$?
ck "S12 install ok" "[[ $rc -eq 0 ]]"
ck "S12 no bytecode written by installer" "! find '$R/s12/klipper' '$R/s12/printer_data' \( -name '*.pyc' -o -name '__pycache__' \) | grep -q ."

# ---- S13: root guard refuses uid 0 BEFORE ANY write (id shim, not real sudo)
mkdir -p "$R/shim"
printf '#!/bin/sh\nif [ "$1" = "-u" ]; then echo 0; else /usr/bin/id "$@"; fi\n' > "$R/shim/id"
chmod +x "$R/shim/id"
mkroot s13
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s13/printer_data/config/printer.cfg"
md5c=$(md5sum "$R/s13/printer_data/config/printer.cfg" | cut -d' ' -f1)
PATH="$R/shim:$PATH" "$REPO/install.sh" --klipper-dir "$R/s13/klipper" --config-dir "$R/s13/printer_data/config" >"$R/s13.log" 2>&1; rc=$?
ck "S13 refuses uid 0 with guidance" "[[ $rc -eq 1 ]] && grep -q 'refusing to run as root' '$R/s13.log'"
ck "S13 cfg untouched" "[[ '$md5c' == \$(md5sum '$R/s13/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"
ck "S13 no extras written" "! ls '$R/s13/klipper/klippy/extras/'mask_* >/dev/null 2>&1"
ck "S13 no config dir" "! ls '$R/s13/printer_data/config/maskmesh' >/dev/null 2>&1"

# ---- S16: uninstall keeps a settings backup OUTSIDE maskmesh/, removes
# only installed files (a user file in the dir survives), and the dangling
# -include note renders usefully for a GLOB include
mkroot s16
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include maskmesh/*.cfg]\n' > "$R/s16/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s16/klipper" --config-dir "$R/s16/printer_data/config" >"$R/s16.log" 2>&1; rc=$?
ck "S16 glob include accepted at install" "[[ $rc -eq 0 ]] && grep -q 'already present' '$R/s16.log'"
printf 'mask_margin: 7.0\n' >> "$R/s16/printer_data/config/maskmesh/mask_mesh_settings.cfg"
echo 'echo not-installed' > "$R/s16/printer_data/config/maskmesh/my_custom.cfg"
md5a=$(md5sum "$R/s16/printer_data/config/printer.cfg" | cut -d' ' -f1)
# old uninstalls left backups INSIDE $CFG: plant one, pin it moves out
# (round-2 A-F1: otherwise 'left in place (files install never wrote)'
# blames files install itself wrote and the dir lingers forever)
printf 'planted-legacy-backup-marker\n' > "$R/s16/printer_data/config/maskmesh/mask_mesh_settings.cfg.maskmesh-bak.20200101-000000"
# both historical in-dir backup NAMES must move: underscore (upgrade
# path, backup_cfg) AND hyphen (later uninstall naming) — without the
# second plant an underscore-only mv glob passes
printf 'planted-legacy-backup-hyphen\n' > "$R/s16/printer_data/config/maskmesh/maskmesh-settings.cfg.maskmesh-bak.20200101-000001"
"$REPO/install.sh" uninstall --klipper-dir "$R/s16/klipper" --config-dir "$R/s16/printer_data/config" >"$R/s16-un.log" 2>&1; rc=$?
ck "S16 uninstall ok" "[[ $rc -eq 0 ]]"
ck "S16 settings backup survives outside the removed dir" "grep -q 'mask_margin: 7.0' '$R/s16/printer_data/config/'maskmesh-settings.cfg.maskmesh-bak.*"
ck "S16 settings file itself removed" "[[ ! -f '$R/s16/printer_data/config/maskmesh/mask_mesh_settings.cfg' ]]"
ck "S16 user file in maskmesh/ preserved" "[[ -f '$R/s16/printer_data/config/maskmesh/my_custom.cfg' ]]"
ck "S16 says it left the dir" "grep -q 'left .* in place' '$R/s16-un.log'"
ck "S16 old in-dir backup moved out to config root" "[[ -f '$R/s16/printer_data/config/mask_mesh_settings.cfg.maskmesh-bak.20200101-000000' ]] && ! grep -q 'mask_margin: 7.0' '$R/s16/printer_data/config/mask_mesh_settings.cfg.maskmesh-bak.20200101-000000'"
ck "S16 hyphen-named in-dir backup moved out too" "[[ -f '$R/s16/printer_data/config/maskmesh-settings.cfg.maskmesh-bak.20200101-000001' ]] && ! grep -q 'mask_margin: 7.0' '$R/s16/printer_data/config/maskmesh-settings.cfg.maskmesh-bak.20200101-000001'"
ck "S16 glob include note renders" "grep -q 'glob or indirect' '$R/s16-un.log'"
ck "S16 cfg untouched" "[[ '$md5a' == \$(md5sum '$R/s16/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"

# ---- S15: masking is opt-in per call — the shipped macro must NOT inject
# ADAPTIVE=1, and the exclude_object raise must fire only for adaptive calls.
mkroot s15
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s15/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s15/klipper" --config-dir "$R/s15/printer_data/config" >"$R/s15.log" 2>&1; rc=$?
ck "S15 install ok" "[[ $rc -eq 0 ]]"
ck "S15 no ADAPTIVE injection" "! grep -q \"'ADAPTIVE' not in params\" '$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
ck "S15 raise gated on ADAPTIVE" "grep -qF \"'ADAPTIVE' in params and params['ADAPTIVE']|int != 0\" '$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
ck "S15 still captures polygons" "grep -q 'MASKMESH_SET POLYGONS' '$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
# Position, not indentation alone: MASKMESH_SET must sit BETWEEN the
# outer ADAPTIVE if and its endif (the old indent-only grep passed for
# the ungated form too).
S15CFG="$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg"
s15_if=$(grep -nF "  {% if 'ADAPTIVE' in params" "$S15CFG" | head -1 | cut -d: -f1 || true)
s15_ms=$(grep -nF "    MASKMESH_SET" "$S15CFG" | head -1 | cut -d: -f1 || true)
s15_end=$(awk '/^  \{% endif %\}$/{print NR; exit}' "$S15CFG")
ck "S15 staging gated on ADAPTIVE" "[[ -n '$s15_if' && -n '$s15_ms' && -n '$s15_end' && '$s15_if' -lt '$s15_ms' && '$s15_ms' -lt '$s15_end' ]]"
ck "S15 forward line exists" "grep -q '^[[:space:]]*_BED_MESH_CALIBRATE' '$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
ck "S15 forward line injects nothing" "! grep '^[[:space:]]*_BED_MESH_CALIBRATE' '$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg' | grep -q ADAPTIVE"

# ---- S17: backup fail-closed: an unwritable config dir must NOT cost the
# user their tuned settings (round-2 A-F2: cp || true then rm -f lost
# them silently). chmod restored at scenario end so reruns stay clean.
mkroot s17
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s17/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s17/klipper" --config-dir "$R/s17/printer_data/config" >"$R/s17.log" 2>&1; rc=$?
ck "S17 install ok" "[[ $rc -eq 0 ]]"
printf 'mask_margin: 7.0\n' >> "$R/s17/printer_data/config/maskmesh/mask_mesh_settings.cfg"
chmod 555 "$R/s17/printer_data/config"
"$REPO/install.sh" uninstall --klipper-dir "$R/s17/klipper" --config-dir "$R/s17/printer_data/config" >"$R/s17-un.log" 2>&1; rc=$?
chmod 755 "$R/s17/printer_data/config"
ck "S17 uninstall exits 0 despite read-only dir" "[[ $rc -eq 0 ]]"
ck "S17 warns backup failed" "grep -q 'could not back up' '$R/s17-un.log'"
ck "S17 tuned settings file kept (fail closed)" "grep -q 'mask_margin: 7.0' '$R/s17/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
ck "S17 extras still removed" "[[ ! -f '$R/s17/klipper/klippy/extras/mask_mesh.py' ]] && [[ ! -f '$R/s17/klipper/klippy/extras/mask_geometry.py' ]] && [[ ! -f '$R/s17/klipper/klippy/extras/first_layer.py' ]]"

# ---- S18: extras are symlinks into the checkout — that symlink is what
# makes a Moonraker update-manager pull + klipper restart the whole
# deploy (Moonraker never executes repo install scripts). Pins: install
# over legacy copies converts them, links resolve into THIS checkout,
# re-install stays idempotent, uninstall removes the links, and the
# settings file is NOT linked (it stays user-owned and copy-managed).
mkroot s18
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s18/printer_data/config/printer.cfg"
cp "$REPO/klippy/mask_mesh.py" "$R/s18/klipper/klippy/extras/mask_mesh.py"
cp "$REPO/mask_geometry.py" "$R/s18/klipper/klippy/extras/mask_geometry.py"
cp "$REPO/first_layer.py" "$R/s18/klipper/klippy/extras/first_layer.py"
"$REPO/install.sh" --klipper-dir "$R/s18/klipper" --config-dir "$R/s18/printer_data/config" >"$R/s18.log" 2>&1; rc=$?
ck "S18 install over legacy copies ok" "[[ $rc -eq 0 ]]"
ck "S18 legacy copies became symlinks" "[[ -L '$R/s18/klipper/klippy/extras/mask_mesh.py' && -L '$R/s18/klipper/klippy/extras/mask_geometry.py' && -L '$R/s18/klipper/klippy/extras/first_layer.py' ]]"
ck "S18 link resolves into this checkout" "[[ \$(readlink -f '$R/s18/klipper/klippy/extras/mask_mesh.py') == \$(readlink -f '$REPO/klippy/mask_mesh.py') ]]"
ck "S18 settings cfg stays a real file" "[[ -f '$R/s18/printer_data/config/maskmesh/mask_mesh_settings.cfg' && ! -L '$R/s18/printer_data/config/maskmesh/mask_mesh_settings.cfg' ]]"
"$REPO/install.sh" --klipper-dir "$R/s18/klipper" --config-dir "$R/s18/printer_data/config" >>"$R/s18.log" 2>&1; rc=$?
ck "S18 re-install idempotent (still a link)" "[[ $rc -eq 0 ]] && [[ -L '$R/s18/klipper/klippy/extras/mask_mesh.py' ]]"
"$REPO/install.sh" uninstall --klipper-dir "$R/s18/klipper" --config-dir "$R/s18/printer_data/config" >"$R/s18-un.log" 2>&1; rc=$?
ck "S18 uninstall removes the links" "[[ $rc -eq 0 ]] && [[ ! -e '$R/s18/klipper/klippy/extras/mask_mesh.py' && ! -e '$R/s18/klipper/klippy/extras/mask_geometry.py' && ! -e '$R/s18/klipper/klippy/extras/first_layer.py' ]]"

# ---- S19: with moonraker.conf present, install registers the update
# manager the KWC way — our own maskmesh-update.cfg plus exactly ONE
# include line (moonraker.conf otherwise read-only input); re-run is
# idempotent; uninstall leaves moonraker.conf byte-identical to before;
# and a section the user manages inline is left alone, not duplicated.
mkroot s19
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s19/printer_data/config/printer.cfg"
printf '[server]\n[update_manager]\nchannel: dev\n' > "$R/s19/printer_data/config/moonraker.conf"
md5m=$(md5sum "$R/s19/printer_data/config/moonraker.conf" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s19/klipper" --config-dir "$R/s19/printer_data/config" >"$R/s19.log" 2>&1; rc=$?
ck "S19 install ok" "[[ $rc -eq 0 ]]"
ck "S19 registration file written" "[[ -f '$R/s19/printer_data/config/maskmesh-update.cfg' ]] && grep -q '^\[update_manager maskmesh\]' '$R/s19/printer_data/config/maskmesh-update.cfg'"
ck "S19 section points at this checkout" "grep -qF 'path: $REPO' '$R/s19/printer_data/config/maskmesh-update.cfg' && grep -q 'origin: http' '$R/s19/printer_data/config/maskmesh-update.cfg' && grep -q 'managed_services: klipper' '$R/s19/printer_data/config/maskmesh-update.cfg' && grep -q '^primary_branch: ' '$R/s19/printer_data/config/maskmesh-update.cfg'"
ck "S19 exactly one include line" "[[ \$(grep -c 'maskmesh-update.cfg' '$R/s19/printer_data/config/moonraker.conf') == 1 ]]"
"$REPO/install.sh" --klipper-dir "$R/s19/klipper" --config-dir "$R/s19/printer_data/config" >>"$R/s19.log" 2>&1; rc=$?
ck "S19 re-run idempotent (still one line, rc 0)" "[[ $rc -eq 0 ]] && [[ \$(grep -c 'maskmesh-update.cfg' '$R/s19/printer_data/config/moonraker.conf') == 1 ]]"
"$REPO/install.sh" uninstall --klipper-dir "$R/s19/klipper" --config-dir "$R/s19/printer_data/config" >"$R/s19-un.log" 2>&1; rc=$?
ck "S19 uninstall ok" "[[ $rc -eq 0 ]]"
ck "S19 registration file removed" "[[ ! -e '$R/s19/printer_data/config/maskmesh-update.cfg' ]]"
ck "S19 moonraker.conf byte-identical after uninstall" "[[ '$md5m' == \$(md5sum '$R/s19/printer_data/config/moonraker.conf' | cut -d' ' -f1) ]]"
mkroot s19b
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s19b/printer_data/config/printer.cfg"
printf '[server]\n[update_manager maskmesh]\ntype: git_repo\npath: /home/x/maskmesh\norigin: https://example.invalid/maskmesh.git\n' > "$R/s19b/printer_data/config/moonraker.conf"
md5mb=$(md5sum "$R/s19b/printer_data/config/moonraker.conf" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s19b/klipper" --config-dir "$R/s19b/printer_data/config" >"$R/s19b.log" 2>&1; rc=$?
ck "S19b self-managed install ok, left alone" "[[ $rc -eq 0 ]] && grep -q 'leaving your registration alone' '$R/s19b.log'"
ck "S19b no duplicate file or include line" "[[ ! -e '$R/s19b/printer_data/config/maskmesh-update.cfg' ]] && ! grep -q 'maskmesh-update.cfg' '$R/s19b/printer_data/config/moonraker.conf'"
ck "S19b moonraker.conf untouched" "[[ '$md5mb' == \$(md5sum '$R/s19b/printer_data/config/moonraker.conf' | cut -d' ' -f1) ]]"

echo "-----"
echo "PASS=$PASS FAIL=$FAIL"
# Fail-closed: CI must go RED when any scenario fails (an echo-only tail
# would exit 0 and the step could never fail — caught on the first CI run:
# 16 failing scenarios reported as a passing check).
[[ "$FAIL" -eq 0 ]] || exit 1
