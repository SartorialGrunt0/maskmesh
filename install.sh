#!/usr/bin/env bash
# MaskMesh installer — drops the extra into a Klipper install and wires
# the config include. Idempotent: re-run to upgrade.
#
#   ./install.sh [uninstall] [--klipper-dir DIR] [--config-dir DIR]
#
# Detection order for each dir: flag > $KLIPPER_DIR/$CONFIG_DIR >
# ~/klipper and ~/printer_data/config. printer.cfg is only ever touched
# between the BEGIN/END MASKMESH marker lines (a .maskmesh-bak copy is
# taken before the first edit).

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KLIPPER_DIR="${KLIPPER_DIR:-$HOME/klipper}"
CONFIG_DIR="${CONFIG_DIR:-$HOME/printer_data/config}"
ACTION=install

while [[ $# -gt 0 ]]; do
    case "$1" in
        uninstall) ACTION=uninstall; shift ;;
        --klipper-dir) KLIPPER_DIR="$2"; shift 2 ;;
        --config-dir) CONFIG_DIR="$2"; shift 2 ;;
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

B="$KLIPPER_DIR/klippy/extras"
CFG="$CONFIG_DIR/maskmesh"
MARK_BEGIN="# BEGIN-MASKMESH-INSTALL"
MARK_END="# END-MASKMESH-INSTALL (managed by install.sh)"

die() { echo "maskmesh install: $*" >&2; exit 1; }

if [[ ! -d "$B" ]]; then
    die "no klippy/extras under '$KLIPPER_DIR' — pass --klipper-dir"
fi
if [[ ! -f "$KLIPPER_DIR/klippy/extras/bed_mesh.py" ]]; then
    die "bed_mesh.py not found under '$KLIPPER_DIR' — wrong klipper dir?"
fi

if [[ "$ACTION" == uninstall ]]; then
    [[ -d "$CONFIG_DIR" ]] || die "config dir '$CONFIG_DIR' not found"
    PRINTER_CFG="$CONFIG_DIR/printer.cfg"
    if [[ -f "$PRINTER_CFG" ]] && grep -q "$MARK_BEGIN" "$PRINTER_CFG"; then
        sed -i "/^# BEGIN-MASKMESH-INSTALL$/,/^# END-MASKMESH-INSTALL/d" "$PRINTER_CFG"
        echo "removed include block from printer.cfg"
    fi
    rm -f "$CFG/mask_mesh_settings.cfg" && echo "removed $CFG"
    rmdir "$CFG" 2>/dev/null || true
    rm -f "$B/mask_mesh.py" "$B/mask_geometry.py"
    echo "uninstalled. files kept: any .maskmesh-bak backups"
    exit 0
fi

# ---- install ----------------------------------------------------------
[[ -d "$CONFIG_DIR" ]] || die "config dir '$CONFIG_DIR' not found"
PRINTER_CFG="$CONFIG_DIR/printer.cfg"
[[ -f "$PRINTER_CFG" ]] || die "no printer.cfg in '$CONFIG_DIR'"

# sanity: the seams we wrap must exist in this bed_mesh
for sym in generate_points probe_finalize update_probe_points; do
    grep -q "def $sym\\|self\\.$sym" "$B/bed_mesh.py" \
        || die "bed_mesh.py lacks '$sym' — unsupported klipper revision
          (deeper check runs at klippy startup; --force not offered yet)"
done

# syntax-check what we ship before it lands in klipper's import path
python3 -m py_compile "$REPO/klippy/mask_mesh.py" "$REPO/mask_geometry.py" \
    || die "syntax check failed — repo copy is broken"

grep -q "^\[exclude_object\]" "$PRINTER_CFG" \
    || echo "WARNING: printer.cfg has no [exclude_object] section —" \
           "masked mode needs slicer EXCLUDE_OBJECT lines to see objects."

# back up once
cp -n "$PRINTER_CFG" "$PRINTER_CFG.maskmesh-bak"

install -D -m 0644 "$REPO/klippy/mask_mesh.py" "$B/mask_mesh.py"
install -D -m 0644 "$REPO/mask_geometry.py" "$B/mask_geometry.py"
install -D -m 0644 "$REPO/cfg/mask_mesh_settings.cfg" \
    "$CFG/mask_mesh_settings.cfg"

# upgrade-safe include: replace the managed block, never duplicate
TMP="$(mktemp)"
sed "/^# BEGIN-MASKMESH-INSTALL$/,/^# END-MASKMESH-INSTALL/d" "$PRINTER_CFG" > "$TMP"
{
    echo "$MARK_BEGIN"
    echo "[include maskmesh/mask_mesh_settings.cfg]"
    echo "$MARK_END"
} >> "$TMP"
mv "$TMP" "$PRINTER_CFG"

echo "installed:"
echo "  $B/mask_mesh.py"
echo "  $B/mask_geometry.py"
echo "  $CFG/mask_mesh_settings.cfg"
echo "  include block in $PRINTER_CFG"
echo "restart klipper (FIRMWARE_RESTART or the klipper service) to load."
