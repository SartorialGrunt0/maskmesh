#!/usr/bin/env bash
# Deploy/remove MaskMesh into the local virtual-printer container.
#   ./scripts/vp_deploy.sh      install extras + rig include, restart klippy
#   ./scripts/vp_deploy.sh --remove   full revert (files + include), restart
set -u
REPO="$(cd "$(dirname "$0")/.." && pwd)"
# empty HOME would make every destructive path below absolute /virtual-printer
VP="${HOME:?HOME must be set}/virtual-printer"
VPCTL="$VP/vpctl.py"
CFG_DIR="$VP/printer_data/config"
sh_docker() { sg docker -c "$1"; }

remove() {
    # delete exactly the delimited block deploy added — never every
    # line that merely contains the token (that orphaned section
    # headers of unrelated macros)
    sed -i '/^### MASKMESH ###$/,/^### \/MASKMESH ###$/d' "$CFG_DIR/printer.cfg"
    rm -rf "$CFG_DIR/maskmesh"
    sh_docker "docker exec virtual-printer rm -f /home/printer/klipper/klippy/extras/mask_mesh.py /home/printer/klipper/klippy/extras/mask_geometry.py /home/printer/klipper/klippy/extras/first_layer.py"
    echo "removed; restarting klippy"
    "$VPCTL" restart || true
}

deploy() {
    python3 "$REPO/scripts/vp_enable_probe_switch.py" || exit 1
    sh_docker "docker cp '$REPO/klippy/mask_mesh.py' virtual-printer:/home/printer/klipper/klippy/extras/mask_mesh.py && docker cp '$REPO/mask_geometry.py' virtual-printer:/home/printer/klipper/klippy/extras/mask_geometry.py && docker cp '$REPO/first_layer.py' virtual-printer:/home/printer/klipper/klippy/extras/first_layer.py"
    mkdir -p "$CFG_DIR/maskmesh"
    cp "$REPO/tests/klippy/vp/maskmesh_rig.cfg" "$CFG_DIR/maskmesh/"
    cp "$REPO/cfg/mask_mesh_settings.cfg" "$CFG_DIR/maskmesh/"
    grep -q 'MASKMESH' "$CFG_DIR/printer.cfg" || \
        printf '### MASKMESH ###\n[include maskmesh/maskmesh_rig.cfg]\n### /MASKMESH ###\n' >> "$CFG_DIR/printer.cfg"
    echo "deployed; hard-resetting container (simulator changed too)"
    "$VPCTL" hard-reset 180
}

case "${1:-}" in
    --remove) remove ;;
    *) deploy ;;
esac
