#!/usr/bin/env bash
# MaskMesh installer — symlinks the extras and copies the settings into
# a Klipper install. It NEVER edits printer.cfg: add the include line yourself.
#
#   ./install.sh [uninstall] [--klipper-dir DIR] [--config-dir DIR]
#                [--force-config]
#
# Dir detection: flag > $KLIPPER_DIR/$CONFIG_DIR > ~/klipper and
# ~/printer_data/config. Install prints the exact [include] line to add
# to printer.cfg; uninstall removes only what install wrote.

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
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
done

B="$KLIPPER_DIR/klippy/extras"
CFG="$CONFIG_DIR/maskmesh"
SAVE_RE='^#\*# *<*-* *SAVE_CONFIG'
# a line that pulls our settings file into the load tree; any prefix or
# trailing attrs are allowed, so relative, absolute and ./ forms all hit
INCLUDE_RE='^[[:space:]]*\[include[[:space:]]+[^]]*maskmesh/mask_mesh_settings\.cfg[^]]*\]'
# Moonraker update-manager registration: the section lives in a file WE
# own; moonraker.conf gets exactly this one include line and nothing else
MOONRAKER_CONF="$CONFIG_DIR/moonraker.conf"
UM_FILE="$CONFIG_DIR/maskmesh-update.cfg"
UM_INC='[include maskmesh-update.cfg]'
# ACTIVE include line only: a commented '# [include ...]' must not count as
# present (install would silently skip the line and still claim registration)
UM_INC_RE='^[[:space:]]*\[include[[:space:]]+maskmesh-update\.cfg\]'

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

glob_would_load_um() {
    # A printer.cfg include GLOB that would pick up maskmesh-update.cfg
    # makes Klipper parse [update_manager] on startup — not a Klipper
    # section, so klipper aborts. Detect it from the RAW patterns (the
    # file does not exist yet, so glob expansion cannot see it).
    local f dir line inc re
    while IFS= read -r f; do
        dir="$(dirname "$f")"
        re='^[[:space:]]*\[include[[:space:]]+([^]]+)\]'
        while IFS= read -r line; do
            [[ "$line" =~ $re ]] || continue
            inc="${BASH_REMATCH[1]}"
            [[ "$inc" == *[\*\?\[]* ]] || continue
            # shellcheck disable=SC2053  # RHS is intentionally a glob
            [[ "$UM_FILE" == "$dir"/$inc ]] && return 0
        done < "$f"
    done < <(resolve_includes "$PRINTER_CFG")
    return 1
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

# True when the settings cfg is part of the load tree (any include form,
# including globs). Resolved paths, not line text — a commented-out line
# is inert and must not count.
include_present() {
    local f want
    want="$(readlink -f "$CFG/mask_mesh_settings.cfg" 2>/dev/null || echo "$CFG/mask_mesh_settings.cfg")"
    while IFS= read -r f; do
        [[ "$(readlink -f "$f")" == "$want" ]] && return 0
    done < <(resolve_includes "$PRINTER_CFG")
    return 1
}

# Every loaded file whose text carries the include line (for the
# placement warning on files the user edited).
include_sources() {
    local f
    while IFS= read -r f; do
        grep -Eq "$INCLUDE_RE" "$f" && echo "$f"
    done < <(resolve_includes "$PRINTER_CFG")
    return 0   # last grep may not match; pipefail must not kill callers
}

# An include below the "#*# ... SAVE_CONFIG" header makes klipper treat
# it as a modification after the autosave block and DISCARD every saved
# value (probe z_offset, profiles, PID). Warn, never edit.
placement_warn() {
    local f ln sl
    while IFS= read -r f; do
        sl="$(grep -nE "$SAVE_RE" "$f" | head -1 | cut -d: -f1)" || true
        # EVERY include line, not just the first: the likeliest real
        # offender is a DUPLICATE — the user follows this very warning,
        # adds the include on top, forgets the below-header copy, and
        # `head -1` then silences the warning while values still vanish.
        while IFS= read -r ln; do
            [[ -z "$ln" ]] && continue
            if [[ -n "$sl" && "$ln" -gt "$sl" ]]; then
                echo "WARNING: a maskmesh include line ($ln) in ${f#"$CONFIG_DIR"/} sits BELOW the" >&2
                echo "WARNING: SAVE_CONFIG header — klipper silently discards saved values" >&2
                echo "WARNING: in that position. Move or remove that include line." >&2
            fi
        done < <(grep -nE "$INCLUDE_RE" "$f" | cut -d: -f1)
    done < <(include_sources)
}

# ------------------------------------------------------------------
if [[ "$ACTION" == uninstall ]]; then
    [[ -d "$CONFIG_DIR" ]] || die "config dir '$CONFIG_DIR' not found"
    PRINTER_CFG="$CONFIG_DIR/printer.cfg"
    if [[ -f "$PRINTER_CFG" ]] && include_present; then
        echo "note: maskmesh is still included from your config tree:"
        srcs="$(include_sources)"
        if [[ -n "$srcs" ]]; then
            while IFS= read -r f; do
                echo "  ${f#"$CONFIG_DIR"/}"
            done <<< "$srcs"
            echo "note: remove the [include maskmesh/mask_mesh_settings.cfg] line —"
            echo "note: klipper refuses to start once the included file is gone."
        else
            # a glob include (e.g. [include maskmesh/*.cfg]) RESOLVES to our
            # file but prints no line matching the settings name — naming a
            # literal line the user does not have was useless advice
            echo "  (pulled in by a glob or indirect include, e.g. [include"
            echo "   maskmesh/*.cfg] — not one literal settings line)"
            # klipper TOLERATES an unmatched wildcard include (configfile) —
            # 'refuses to start' was true only for the literal case above;
            # overstated warning erodes trust in the accurate ones
            echo "note: an unmatched glob include is tolerated by klipper —"
            echo "note: but maskmesh then never loads: remove/comment the include"
            echo "note: that pulls maskmesh/ in (or reinstall)."
        fi
    fi
    if [[ -e "$CFG" ]]; then
        # backup OUTSIDE $CFG, remove only installed files, and NEVER
        # delete tuning we could not copy: the first-round fix backed
        # up best-effort then rm -f'd regardless, so an unwritable
        # config dir silently destroyed the user's tuned settings file
        # (round-2: fail closed — leave the file in place with a WARNING).
        if [[ -f "$CFG/mask_mesh_settings.cfg" ]]; then
            if cmp -s "$CFG/mask_mesh_settings.cfg" "$REPO/cfg/mask_mesh_settings.cfg"; then
                rm -f "$CFG/mask_mesh_settings.cfg"   # shipped default: nothing to keep
            elif cp -p "$CFG/mask_mesh_settings.cfg" \
                     "$CONFIG_DIR/maskmesh-settings.cfg.maskmesh-bak.$(date +%Y%m%d-%H%M%S)" \
                     2>/dev/null; then
                rm -f "$CFG/mask_mesh_settings.cfg"
                echo "note: kept your tuned settings file as" \
                     "maskmesh-settings.cfg.maskmesh-bak.<timestamp> in $CONFIG_DIR"
            else
                echo "WARNING: could not back up mask_mesh_settings.cfg to $CONFIG_DIR —"
                echo "note: leaving your tuned settings file in place instead of deleting it"
            fi
        fi
        # backups land INSIDE $CFG on the OLD upgrade path (backup_cfg wrote
        # mask_mesh_settings.cfg.maskmesh-bak.<ts> there; later uninstall
        # versions write the hyphen name to $CONFIG_DIR): move EVERY
        # *.maskmesh-bak.* file out so the dir can be removed and
        # 'left in place' never blames files install itself wrote
        # (round-2 A-F1; final-check NEW-1: hyphen-only glob missed the
        # real upgrade-path name — nothing historical wrote it inside)
        for bakf in "$CFG"/*.maskmesh-bak.*; do
            [[ -e "$bakf" ]] || continue
            mv "$bakf" "$CONFIG_DIR/$(basename "$bakf")" 2>/dev/null || true
        done
        if rmdir "$CFG" 2>/dev/null; then
            echo "removed $CFG"
        else
            echo "note: left $CFG in place (uninstall never removes files it did not install)"
        fi
    fi
    rm -f "$B/mask_mesh.py" "$B/mask_geometry.py" "$B/first_layer.py"
    # a literal include left dangling by a PARTIAL earlier uninstall never
    # tripped the include_present note (it resolves via the file, which is
    # gone) — klipper refuses to start with it; say so (round-2 A-F6).
    # flat printer.cfg scan only: the nested case was already caught above
    # while the file existed.
    if [[ ! -e "$CFG/mask_mesh_settings.cfg" ]] \
       && grep -qE "$INCLUDE_RE" "$PRINTER_CFG" 2>/dev/null; then
        echo "note: [include maskmesh/mask_mesh_settings.cfg] is in printer.cfg but the file is gone — klipper refuses to start; remove or comment that line"
    fi
    # Moonraker update manager: remove OUR file and OUR line; everything
    # else in moonraker.conf is not ours to touch.
    if [[ -f "$UM_FILE" ]]; then
        rm -f "$UM_FILE"
        echo "removed $UM_FILE"
        um_dirty=1
    fi
    if [[ -f "$MOONRAKER_CONF" ]] && grep -qE "$UM_INC_RE" "$MOONRAKER_CONF" 2>/dev/null; then
        if grep -vE "$UM_INC_RE" "$MOONRAKER_CONF" > "$UM_FILE.tmp-$$" 2>/dev/null \
           && mv "$UM_FILE.tmp-$$" "$MOONRAKER_CONF" 2>/dev/null; then
            echo "removed the '$UM_INC' line from moonraker.conf"
            um_dirty=1
        else
            rm -f "$UM_FILE.tmp-$$" 2>/dev/null || true
            echo "WARNING: remove '$UM_INC' from $MOONRAKER_CONF manually" >&2
        fi
    fi
    if [[ "${um_dirty:-0}" -eq 1 ]]; then
        echo "note: restart moonraker so the update manager drops the entry"
    fi
    echo "uninstalled: installed files removed; printer.cfg was never edited by this script"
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
    "$REPO/first_layer.py" \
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
    echo "WARNING: masking needs slicer EXCLUDE_OBJECT lines; an adaptive"
    echo "WARNING: BED_MESH_CALIBRATE will RAISE until you add"
    echo "WARNING: '[exclude_object]' or set mask_enable: False."
fi

renamer_check

# Extras install as SYMLINKS into this checkout (KAMP-style): Moonraker's
# update manager ends a git pull with a klipper restart, and with the
# symlinks that restart loads the pulled code — the pull IS the deploy,
# which matters because Moonraker never executes repo install scripts.
# Consequence: the clone is load-bearing — move/delete it and klipper
# fails loudly at startup (missing module); re-run this script from the
# new location to re-point. -f converts legacy plain copies in place.
ln -sfn "$REPO/klippy/mask_mesh.py" "$B/mask_mesh.py"
ln -sfn "$REPO/mask_geometry.py" "$B/mask_geometry.py"
ln -sfn "$REPO/first_layer.py" "$B/first_layer.py"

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

echo "installed:"
echo "  $B/mask_mesh.py"
echo "  $B/mask_geometry.py"
echo "  $B/first_layer.py"
echo "  $CFG/mask_mesh_settings.cfg"
echo "note: the extras are symlinks into $REPO — keep the clone; re-run this" \
     "script there if you move it"

# Moonraker update-manager registration (the KWC pattern): the section is
# a FILE WE OWN; moonraker.conf is otherwise read-only input and receives
# exactly one include line. No elevation anywhere — a moonraker.conf we
# cannot write gets the exact line printed, not a privilege grab.
# path/origin track THIS checkout and its real git origin, so a fork
# install registers its fork.
if [[ -e "$MOONRAKER_CONF" ]]; then
    if grep -qE '^[[:space:]]*\[update_manager[[:space:]]+maskmesh\]' "$MOONRAKER_CONF" 2>/dev/null; then
        echo "note: [update_manager maskmesh] already in moonraker.conf —" \
             "leaving your registration alone"
    elif glob_would_load_um; then
        echo "WARNING: a printer.cfg include GLOB would load $UM_FILE into" >&2
        echo "WARNING: Klipper; it holds [update_manager], not a Klipper section," >&2
        echo "WARNING: so Klipper would abort at startup. Not registering — add the" >&2
        echo "WARNING: section to moonraker.conf manually (docs/installation.md)." >&2
    else
        um_origin="https://github.com/SartorialGrunt0/maskmesh.git"
        um_branch="main"
        if git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1; then
            _u="$(git -C "$REPO" config --get remote.origin.url 2>/dev/null || true)"
            # never persist credentials embedded in an https remote
            if [[ "$_u" =~ ^(https?://)[^/@]+@(.+)$ ]]; then
                _u="${BASH_REMATCH[1]}${BASH_REMATCH[2]}"
            fi
            [[ -n "$_u" ]] && um_origin="$_u"
            _b="$(git -C "$REPO" symbolic-ref refs/remotes/origin/HEAD 2>/dev/null || true)"
            [[ -n "$_b" ]] && um_branch="${_b#refs/remotes/origin/}"
        fi
        um_content="[update_manager maskmesh]
type: git_repo
path: $REPO
origin: $um_origin
primary_branch: $um_branch
managed_services: klipper"
        um_changed=0
        if [[ ! -f "$UM_FILE" ]] || ! cmp -s <(printf '%s\n' "$um_content") "$UM_FILE"; then
            if printf '%s\n' "$um_content" > "$UM_FILE" 2>/dev/null; then
                um_changed=1
            else
                echo "WARNING: cannot write $UM_FILE — add this section to your moonraker.conf:" >&2
                printf '%s\n' "$um_content" | sed 's/^/  | /' >&2
            fi
        fi
        if [[ -f "$UM_FILE" ]] && ! grep -qE "$UM_INC_RE" "$MOONRAKER_CONF" 2>/dev/null; then
            # never append onto a newline-less last line — that merges the
            # directive into it and corrupts a file we do not own
            [[ -n "$(tail -c1 "$MOONRAKER_CONF" 2>/dev/null)" ]] \
                && echo >> "$MOONRAKER_CONF" 2>/dev/null || true
            if echo "$UM_INC" >> "$MOONRAKER_CONF" 2>/dev/null; then
                um_changed=1
            else
                echo "WARNING: cannot append to moonraker.conf — add this line manually:" >&2
                echo "  $UM_INC" >&2
            fi
        fi
        if [[ -f "$UM_FILE" ]]; then
            echo "  $UM_FILE"
            if [[ "$um_changed" -eq 1 ]]; then
                echo "note: restart moonraker to register the update manager"
            fi
        fi
    fi
else
    echo "note: no moonraker.conf in $CONFIG_DIR — not registering with the" \
         "Moonraker update manager (manual section: docs/installation.md)"
fi

if include_present; then
    echo "  include: already present in your config tree"
    placement_warn
    echo ""
    echo "restart the Klipper service (sudo systemctl restart klipper) to load."
    echo "FIRMWARE_RESTART re-runs startup in the same process and does NOT"
    echo "re-import changed Python modules."
else
    cat <<EOF

NEXT STEP — add this line to printer.cfg, ABOVE the '#*#' SAVE_CONFIG block:

    [include maskmesh/mask_mesh_settings.cfg]

  $PRINTER_CFG
  (an include below that header makes klipper silently discard every
   saved value — probe z_offset, profiles, PID tuning)

Then restart the Klipper service (sudo systemctl restart klipper) to load.
FIRMWARE_RESTART re-runs startup in the same process and does NOT re-import
changed Python modules.
EOF
fi
