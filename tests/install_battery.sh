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

# ---- S1: fresh install, SAVE_CONFIG present: block must be ABOVE it
mkroot s1
printf '[printer]\n[bed_mesh]\n[exclude_object]\n#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n#*#\n#*# [probe]\n#*# z_offset = 2.450\n' > "$R/s1/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >"$R/s1.log" 2>&1; rc=$?
ck S1-exit "[[ $rc -eq 0 ]]"
b=$(grep -n 'BEGIN-MASKMESH' "$R/s1/printer_data/config/printer.cfg" | cut -d: -f1)
s=$(grep -n 'SAVE_CONFIG' "$R/s1/printer_data/config/printer.cfg" | cut -d: -f1)
ck "S1 block above SAVE header" "[[ $b -lt $s ]]"
ck "S1 saved value still after header" "grep -q 'z_offset = 2.450' <(tail -n +\$s '$R/s1/printer_data/config/printer.cfg')"

# ---- S2: idempotent upgrade
"$REPO/install.sh" --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >>"$R/s1.log" 2>&1; rc=$?
ck S2-rerun "[[ $rc -eq 0 ]]"
ck "S2 single block" "[[ \$(grep -c 'BEGIN-MASKMESH' '$R/s1/printer_data/config/printer.cfg') -eq 1 ]]"
ck "S2 single include" "[[ \$(grep -c 'include maskmesh' '$R/s1/printer_data/config/printer.cfg') -eq 1 ]]"

# ---- S3: uninstall byte-identity (fresh root, install, uninstall)
mkroot s3
printf '[printer]\n[bed_mesh]\n[exclude_object]\nmcu: foo\n#*# <---------------------- SAVE_CONFIG ---------------------->\n#*# DO NOT EDIT THIS BLOCK OR BELOW. The contents are auto-generated.\n#*#\n#*# [probe]\n#*# z_offset = 2.450\n' > "$R/s3/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s3/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s3/klipper" --config-dir "$R/s3/printer_data/config" >/dev/null 2>&1
"$REPO/install.sh" uninstall --klipper-dir "$R/s3/klipper" --config-dir "$R/s3/printer_data/config" >/dev/null 2>&1
md5b=$(md5sum "$R/s3/printer_data/config/printer.cfg" | cut -d' ' -f1)
ck "S3 byte-identical uninstall" "[[ '$md5a' == '$md5b' ]]"
ck "S3 extras removed" "[[ ! -f '$R/s3/klipper/klippy/extras/mask_mesh.py' ]]"
ck "S3 mode preserved" "[[ \$(stat -c %a '$R/s3/printer_data/config/printer.cfg') == 644 ]]"

# ---- S4: hand-edited END removed -> abort, file untouched
mkroot s4
printf '[printer]\n[bed_mesh]\n[exclude_object]\n# BEGIN-MASKMESH-INSTALL\n[include maskmesh/mask_mesh_settings.cfg]\n[probe]\npin: PA1\n[heater_bed]\nname: bed\n' > "$R/s4/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s4/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s4/klipper" --config-dir "$R/s4/printer_data/config" >"$R/s4.log" 2>&1; rc=$?
ck "S4 aborts nonzero" "[[ $rc -ne 0 ]]"
ck "S4 file untouched" "[[ '$md5a' == \$(md5sum '$R/s4/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"
ck "S4 explains END" "grep -qi 'END' '$R/s4.log'"

# ---- S5: CRLF -> abort
mkroot s5
printf '[printer]\r\n[bed_mesh]\r\n[exclude_object]\r\n' > "$R/s5/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s5/klipper" --config-dir "$R/s5/printer_data/config" >"$R/s5.log" 2>&1; rc=$?
ck "S5 aborts on CRLF" "[[ $rc -ne 0 ]] && grep -qi 'crlf' '$R/s5.log'"

# ---- S6: no trailing newline, no SAVE block -> not glued, one block
mkroot s6
printf '[printer]\n[bed_mesh]\n[exclude_object]\n[include macros.cfg]' > "$R/s6/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s6/klipper" --config-dir "$R/s6/printer_data/config" >/dev/null 2>&1
ck "S6 no glue line" "! grep -q 'macros.cfg]# BEGIN' '$R/s6/printer_data/config/printer.cfg'"
ck "S6 one block" "[[ \$(grep -c 'BEGIN-MASKMESH' '$R/s6/printer_data/config/printer.cfg') -eq 1 ]]"
# and the uninstall round-trip on it
"$REPO/install.sh" uninstall --klipper-dir "$R/s6/klipper" --config-dir "$R/s6/printer_data/config" >/dev/null 2>&1
ck "S6 include gone" "! grep -q 'maskmesh' '$R/s6/printer_data/config/printer.cfg'"

# ---- S7: symlinked printer.cfg survives surgery
mkroot s7
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s7/printer_data/config/real.cfg"
ln -s real.cfg "$R/s7/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s7/klipper" --config-dir "$R/s7/printer_data/config" >/dev/null 2>&1
ck "S7 still a symlink" "[[ -L '$R/s7/printer_data/config/printer.cfg' ]]"
ck "S7 target has block" "grep -q 'BEGIN-MASKMESH' '$R/s7/printer_data/config/real.cfg'"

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
ck "S10 setup" "true"
printf 'mask_margin: 7.0\n' >> "$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg"
"$REPO/install.sh" --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >"$R/s10.log" 2>&1
ck "S10 tuning kept" "grep -q 'mask_margin: 7.0' '$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg'"
ck "S10 says kept" "grep -q 'kept your edited' '$R/s10.log'"
"$REPO/install.sh" --force-config --klipper-dir "$R/s1/klipper" --config-dir "$R/s1/printer_data/config" >"$R/s10b.log" 2>&1
ck "S10 force replaces" "! grep -q 'mask_margin: 7.0' '$R/s1/printer_data/config/maskmesh/mask_mesh_settings.cfg'"

# ---- S11: missing-seam bed_mesh aborts BEFORE touching printer.cfg
mkroot s11
grep -v 'def generate_points' ~/klipper/klippy/extras/bed_mesh.py > "$R/s11/klipper/klippy/extras/bed_mesh.py"
cp ~/klipper/klippy/extras/probe.py "$R/s11/klipper/klippy/extras/"
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s11/printer_data/config/printer.cfg"
md5a=$(md5sum "$R/s11/printer_data/config/printer.cfg" | cut -d' ' -f1)
"$REPO/install.sh" --klipper-dir "$R/s11/klipper" --config-dir "$R/s11/printer_data/config" >"$R/s11.log" 2>&1; rc=$?
ck "S11 aborts" "[[ $rc -ne 0 ]]"
ck "S11 cfg untouched, no backup" "[[ '$md5a' == \$(md5sum '$R/s11/printer_data/config/printer.cfg' | cut -d' ' -f1) ]] && ! ls '$R/s11/printer_data/config/'*.maskmesh-bak* >/dev/null 2>&1"

# ---- S12: git tree untouched by installer syntax check
cd "$REPO" && ck "S12 no dirty pyc" "! git status --porcelain | grep -q pycache"

# ---- S13: root guard refuses uid 0 BEFORE ANY write (id shim, not real sudo)
# fresh root so placement is pinned: with the guard, NOTHING may appear
# (extras files, config/maskmesh dir, backups); a guard moved past the
# extras-copy would fail this.
mkdir -p "$R/shim"
printf '#!/bin/sh\nif [ "$1" = "-u" ]; then echo 0; else /usr/bin/id "$@"; fi\n' > "$R/shim/id"
chmod +x "$R/shim/id"
mkroot s13
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s13/printer_data/config/printer.cfg"
md5c=$(md5sum "$R/s13/printer_data/config/printer.cfg" | cut -d' ' -f1)
PATH="$R/shim:$PATH" "$REPO/install.sh" --klipper-dir "$R/s13/klipper" --config-dir "$R/s13/printer_data/config" >"$R/s13.log" 2>&1; rc=$?
ck "S13 refuses uid 0 with guidance" "[[ \$rc -eq 1 ]] && grep -q 'refusing to run as root' '$R/s13.log'"
ck "S13 cfg untouched" "[[ '$md5c' == \$(md5sum '$R/s13/printer_data/config/printer.cfg' | cut -d' ' -f1) ]]"
ck "S13 no extras written" "! ls '$R/s13/klipper/klippy/extras/'mask_* >/dev/null 2>&1"
ck "S13 no config dir, no backups" "! ls '$R/s13/printer_data/config/maskmesh' >/dev/null 2>&1 && ! ls '$R/s13/printer_data/config/'*.maskmesh-bak* >/dev/null 2>&1"

# ---- S15: macro gates the ADAPTIVE default on mask_mesh.enable —
# opt-out must restore STOCK meshing, not silently stay adaptive.
mkroot s15
printf '[printer]\n[bed_mesh]\n[exclude_object]\n' > "$R/s15/printer_data/config/printer.cfg"
"$REPO/install.sh" --klipper-dir "$R/s15/klipper" --config-dir "$R/s15/printer_data/config" >"$R/s15.log" 2>&1; rc=$?
ck "S15 install ok" "[[ $rc -eq 0 ]]"
ck "S15 ADAPTIVE gated on enable" "grep -Eq 'ADAPTIVE. not in params and printer.mask_mesh.enable' '$R/s15/printer_data/config/maskmesh/mask_mesh_settings.cfg'"

echo "-----"
echo "PASS=$PASS FAIL=$FAIL"
# Fail-closed: CI must go RED when any scenario fails (an echo-only tail
# would exit 0 and the step could never fail — caught on the first CI run:
# 16 failing scenarios reported as a passing check).
[[ "$FAIL" -eq 0 ]] || exit 1
