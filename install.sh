#!/usr/bin/env bash
# MaskMesh installer — drops the extra into a Klipper install and wires
# the config include. Idempotent: re-run to upgrade.
#
#   ./install.sh [uninstall] [--klipper-dir DIR] [--config-dir DIR]
#                [--force-config]
#
# Detection order for each dir: flag > $KLIPPER_DIR/$CONFIG_DIR >
# ~/klipper and ~/printer_data/config. printer.cfg is only ever edited
# between the BEGIN/END MASKMESH marker lines; every run that edits it
# first writes a timestamped .maskmesh-bak.* copy. The managed block is
# always placed ABOVE the #*# SAVE_CONFIG autosave header — an include
# below that header makes klipper silently discard every saved value.

set -euo pipefail

REPO="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
KLIPPER_DIR="${KLIPPER_DIR:-$HOME/klipper}"
CONFIG_DIR="${CONFIG_DIR:-$HOME/printer_data/config}"
ACTION=install
FORCE_CONFIG=0

while [[ $# -gt 0 ]]; do
    case "$1" in
        uninstall) ACTION=uninstall; shift ;;
        --klipper-dir) KLIPPER_DIR="$2"; shift 2 ;;
        --config-dir) CONFIG_DIR="$2"; shift 2 ;;
        --force-config) FORCE_CONFIG=1; shift ;;
        -h|--help) sed -n '2,12p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

B="$KLIPPER_DIR/klippy/extras"
CFG="$CONFIG_DIR/maskmesh"
MARK_BEGIN_RE='^# BEGIN-MASKMESH-INSTALL$'
MARK_END_RE='^# END-MASKMESH-INSTALL'
SAVE_RE='^#\*# *<*-* *SAVE_CONFIG'

die() { echo "maskmesh install: $*" >&2; exit 1; }

# The install writes only inside the Klipper user's home (klippy/extras,
# config/). Running it via sudo drops ROOT-owned files there, which then
# break klipper's SAVE_CONFIG permissions — and the script needs no sudo
# at all when run as the printer's user.
if [[ "$(id -u)" -eq 0 ]]; then
    die "refusing to run as root: files would land ROOT-owned inside the
klipper user's install dirs and break SAVE_CONFIG permissions. Run as the
printer's klipper user instead, e.g.: sudo -u klipper ./install.sh"
fi

[[ -d "$B" ]] || die "no klippy/extras under '$KLIPPER_DIR' — pass --klipper-dir"
[[ -f "$KLIPPER_DIR/klippy/extras/bed_mesh.py" ]] \
    || die "bed_mesh.py not found under '$KLIPPER_DIR' — wrong klipper dir?"

# ------------------------------------------------------------------
# printer.cfg surgery. Every edit is guarded: a marker block that is
# not provably well-formed aborts with a clear error INSTEAD of being
# sed'd (an unterminated range silently deletes to EOF).

preflight_cfg() {
    local f="$1"
    if grep -q $'\r' "$f"; then
        die "printer.cfg has CRLF line endings — convert it first ('sed -i \"s/\\r\$//\"' or dos2unix); installing on it would corrupt the marker block"
    fi
    local nb ne bline eline
    nb=$(grep -c "$MARK_BEGIN_RE" "$f" || true)
    ne=$(grep -c "$MARK_END_RE" "$f" || true)
    if [[ "$nb" -gt 1 ]]; then
        die "printer.cfg carries $nb BEGIN-MASKMESH-INSTALL markers — remove the stray blocks manually, then re-run"
    fi
    if [[ "$nb" -gt 0 && "$ne" -eq 0 ]]; then
        die "the BEGIN-MASKMESH-INSTALL block has no END marker (hand-edit?) — restore it, or delete the BEGIN / '#*#' include / END lines manually, then re-run"
    fi
    if [[ "$nb" -eq 0 && "$ne" -gt 0 ]]; then
        die "an END-MASKMESH-INSTALL marker exists with no BEGIN — fix the block manually, then re-run"
    fi
    if [[ "$nb" -gt 0 ]]; then
        bline=$(grep -n "$MARK_BEGIN_RE" "$f" | head -1 | cut -d: -f1)
        eline=$(grep -n "$MARK_END_RE" "$f" | head -1 | cut -d: -f1)
        [[ "$eline" -gt "$bline" ]] \
            || die "the END-MASKMESH-INSTALL marker appears BEFORE the BEGIN one — fix the block manually, then re-run"
    fi
}

# $1=file  $2=reinsert (1) or remove (0). Rewrites atomically via a
# temp copy and a cat-redirect, preserving mode and symlinks (a bare
# mv of a mktemp file would leave printer.cfg mode 0600).
manage_block() {
    local f="$1" reinsert="$2" tmp
    tmp="$(mktemp)"
    cp -p "$f" "$tmp"
    sed -i "/^# BEGIN-MASKMESH-INSTALL\$/,/$MARK_END_RE/d" "$tmp"
    if [[ "$reinsert" == 1 ]]; then
        local block out
        block="$(mktemp)"; out="$(mktemp)"
        printf '%s\n[include maskmesh/mask_mesh_settings.cfg]\n%s\n' \
            "# BEGIN-MASKMESH-INSTALL" \
            "# END-MASKMESH-INSTALL (managed by install.sh)" > "$block"
        if grep -q "$SAVE_RE" "$tmp"; then
            awk -v bl="$block" '
                !done && /^#\*# *<*-* *SAVE_CONFIG/ {
                    while ((getline l < bl) > 0) print l
                    close(bl); done=1
                }
                { print }
            ' "$tmp" > "$out"
        else
            # EOF append: glue-free (a missing trailing newline would
            # otherwise weld the marker onto the user's last line)
            [[ -s "$tmp" && -n "$(tail -c1 "$tmp")" ]] && echo >> "$tmp"
            cat "$tmp" "$block" > "$out"
        fi
        cat "$out" > "$f"
        rm -f "$block" "$out"
    else
        cat "$tmp" > "$f"
    fi
    rm -f "$tmp"
}

backup_cfg() {
    cp -p "$1" "$1.maskmesh-bak.$(date +%Y%m%d-%H%M%S)" 2>/dev/null || true
}

resolve_includes() {
    # every .cfg klipper will actually LOAD: printer.cfg plus its
    # transitive [include] tree (relative to each including file's
    # dir, globs expanded). Dated config backups (printer-*.cfg) sit
    # in the same directory but are not part of any tree — scanning
    # the raw directory flagged their stale renamers.
    local -a queue=("$1")
    local -A seen=()
    while ((${#queue[@]})); do
        local f="${queue[0]}"; queue=("${queue[@]:1}")
        [[ -f "$f" ]] || continue
        local key; key="$(readlink -f "$f")"
        [[ -n "${seen[$key]:-}" ]] && continue
        seen["$key"]=1
        echo "$key"
        local dir line inc re
        dir="$(dirname "$f")"
        re='^[[:space:]]*\[include[[:space:]]+([^]]+)\]'
        while IFS= read -r line; do
            [[ "$line" =~ $re ]] || continue
            inc="${BASH_REMATCH[1]}"
            for m in "$dir"/$inc; do queue+=("$m"); done
        done < "$f"
    done
}

renamer_check() {
    # klipper MERGES duplicate [gcode_macro BED_MESH_CALIBRATE]
    # sections (last definition wins silently). Any other active
    # BED_MESH_CALIBRATE renamer in the load tree therefore means
    # someone's macro is about to vanish without a klippy error —
    # exactly the silent class this project refuses.
    local f hit=()
    while IFS= read -r f; do
        [[ "$f" == "$CFG"/* ]] && continue
        if grep -Eq '^[[:space:]]*rename_existing:[[:space:]]*_BED_MESH_CALIBRATE[[:space:]]*$' "$f"; then
            die "active KAMP-style renamer of BED_MESH_CALIBRATE in ${f#$CONFIG_DIR/} — Klipper silently merges duplicate macros (last definition wins). Comment it out before installing (a commented-out copy in a config backup is harmless)."
        fi
        if grep -Eq '^[[:space:]]*rename_existing:[[:space:]]*[A-Z0-9_]*BED_MESH_CALIBRATE[[:space:]]*$' "$f"; then
            hit+=("${f#$CONFIG_DIR/}")
        fi
    done < <(resolve_includes "$PRINTER_CFG")
    if ((${#hit[@]})); then
        echo "WARNING: BED_MESH_CALIBRATE macros also defined in: ${hit[*]}" >&2
        echo "WARNING: klipper merges duplicate macro sections — the maskmesh copy (loaded last) wins; the others go inert silently. Comment them out if that is not intended." >&2
    fi
}

# ------------------------------------------------------------------
if [[ "$ACTION" == uninstall ]]; then
    [[ -d "$CONFIG_DIR" ]] || die "config dir '$CONFIG_DIR' not found"
    PRINTER_CFG="$CONFIG_DIR/printer.cfg"
    if [[ -f "$PRINTER_CFG" ]]; then
        if grep -Eq "$MARK_BEGIN_RE|$MARK_END_RE" "$PRINTER_CFG"; then
            preflight_cfg "$PRINTER_CFG"
            backup_cfg "$PRINTER_CFG"
            manage_block "$PRINTER_CFG" 0
            echo "removed include block from printer.cfg"
        fi
    fi
    if [[ -e "$CFG" ]]; then
        backup_cfg "$CFG/mask_mesh_settings.cfg"
        rm -rf "$CFG" && echo "removed $CFG"
    fi
    rm -f "$B/mask_mesh.py" "$B/mask_geometry.py"
    echo "uninstalled. printer.cfg edited only between the markers; .maskmesh-bak.* backups kept"
    exit 0
fi

# ---- install ----------------------------------------------------------
[[ -d "$CONFIG_DIR" ]] || die "config dir '$CONFIG_DIR' not found"
PRINTER_CFG="$CONFIG_DIR/printer.cfg"
[[ -f "$PRINTER_CFG" ]] || die "no printer.cfg in '$CONFIG_DIR'"

# seam preflight. update_probe_points moved to probe.py upstream;
# grepping bed_mesh.py for it fails on every modern klipper.
grep -Eq 'def generate_points|self\.generate_points' "$B/bed_mesh.py" \
    || die "bed_mesh.py lacks generate_points — unsupported klipper revision (deeper check runs at klippy startup)"
grep -Eq 'def probe_finalize|self\.probe_finalize' "$B/bed_mesh.py" \
    || die "bed_mesh.py lacks probe_finalize — unsupported klipper revision (deeper check runs at klippy startup)"
grep -Eq 'def update_probe_points' "$B/probe.py" \
    || die "probe.py lacks update_probe_points — unsupported klipper revision (deeper check runs at klippy startup)"

# syntax-check what we ship, without writing bytecode into the checkout
python3 -c 'import ast, sys
for f in sys.argv[1:]:
    ast.parse(open(f).read(), filename=f)' \
    "$REPO/klippy/mask_mesh.py" "$REPO/mask_geometry.py" \
    || die "syntax check failed — repo copy is broken"

# exclude_object must exist somewhere in the (flat) config includes:
# the wrapper macro and live-polygon parity both need it
have_excl=0
for f in "$PRINTER_CFG" "$CONFIG_DIR"/*.cfg; do
    [[ -f "$f" ]] || continue
    [[ "$f" == "$CFG"* ]] && continue
    if grep -q '^\[exclude_object\]' "$f"; then
        have_excl=1
        break
    fi
done
if [[ "$have_excl" -eq 0 ]]; then
    echo "WARNING: no [exclude_object] section found in the config tree."
    echo "WARNING: masking needs slicer EXCLUDE_OBJECT lines; the wrapper"
    echo "WARNING: macro will RAISE on BED_MESH_CALIBRATE until you add"
    echo "WARNING: '[exclude_object]' or set mask_enable: False."
fi

renamer_check
preflight_cfg "$PRINTER_CFG"

# per-run backup of the file we are about to edit
backup_cfg "$PRINTER_CFG"

install -D -m 0644 "$REPO/klippy/mask_mesh.py" "$B/mask_mesh.py"
install -D -m 0644 "$REPO/mask_geometry.py" "$B/mask_geometry.py"

# never clobber user tuning: keep a differing settings file unless asked
if [[ -f "$CFG/mask_mesh_settings.cfg" ]] \
   && ! cmp -s "$REPO/cfg/mask_mesh_settings.cfg" \
              "$CFG/mask_mesh_settings.cfg"; then
    backup_cfg "$CFG/mask_mesh_settings.cfg"
    if [[ "$FORCE_CONFIG" -eq 0 ]]; then
        echo "kept your edited $CFG/mask_mesh_settings.cfg"
        echo "  (new defaults live in $REPO/cfg/mask_mesh_settings.cfg;"
        echo "   re-run with --force-config to replace — backup taken)"
    else
        install -D -m 0644 "$REPO/cfg/mask_mesh_settings.cfg" \
            "$CFG/mask_mesh_settings.cfg"
    fi
else
    install -D -m 0644 "$REPO/cfg/mask_mesh_settings.cfg" \
        "$CFG/mask_mesh_settings.cfg"
fi

# upgrade-safe include: exactly one managed block, above SAVE_CONFIG
manage_block "$PRINTER_CFG" 1

echo "installed:"
echo "  $B/mask_mesh.py"
echo "  $B/mask_geometry.py"
echo "  $CFG/mask_mesh_settings.cfg"
echo "  include block in $PRINTER_CFG (above the SAVE_CONFIG block)"
echo "restart klipper (FIRMWARE_RESTART or the klipper service) to load."
