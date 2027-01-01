#!/bin/bash
# pacmanPackageInstaller.sh
# Usage: pkexec bash pacmanPackageInstaller.sh [-y|--yankrepos] <pkg1> <pkg2> ...

set -o pipefail

SYNC_REPOS=false
PACKAGES=()

while [[ $# -gt 0 ]]; do
    case $1 in
        -y|--yankrepos)
            SYNC_REPOS=true
            shift
            ;;
        *)
            PACKAGES+=("$1")
            shift
            ;;
    esac
done

if [ "$EUID" -ne 0 ]; then
    echo "[ERROR] This script must be run as root. Use: pkexec bash $0 <packages>" >&2
    exit 1
fi

if ! command -v pacman &> /dev/null; then
    echo "[ERROR] pacman is not available. This script requires Arch Linux or a pacman-based system." >&2
    exit 1
fi

if [ "${#PACKAGES[@]}" -eq 0 ]; then
    echo "No packages specified. Usage: pkexec bash $0 [-y|--yankrepos] <pkg1> <pkg2> ..." >&2
    exit 1
fi

TOTAL_PACKAGES=${#PACKAGES[@]}
FAILED_PACKAGES=()
SUCCESS_COUNT=0

echo "==> Starting pacman package installation for $TOTAL_PACKAGES package(s)..."

if [ "$SYNC_REPOS" = true ]; then
    echo "==> Syncing package databases..."
    if ! pacman -Sy; then
        echo "[ERROR] Failed to sync package databases. Check pacman status." >&2
        exit 1
    fi
fi

emit_progress() {
    local target="$1" phase="$2" state="$3" detail="$4" percent="$5"
    printf '@@PROGRESS {"target":"%s","source":"pacman","phase":"%s","state":"%s","percent":%s,"detail":"%s"}\n' \
        "$target" "$phase" "$state" "$percent" "$detail"
}

package_index=1
for pkg in "${PACKAGES[@]}"; do
    echo -e "\n==> Installing package $package_index/$TOTAL_PACKAGES: $pkg"
    emit_progress "$pkg" "installing" "running" "Installing via Pacman..." "null"
    if pacman -S --noconfirm --needed "$pkg"; then
        echo "[OK] $pkg installed successfully."
        emit_progress "$pkg" "done" "done" "Installed" "100"
        SUCCESS_COUNT=$((SUCCESS_COUNT + 1))
    else
        echo "[ERROR] Failed to install $pkg" >&2
        emit_progress "$pkg" "failed" "failed" "Install failed" "null"
        FAILED_PACKAGES+=("$pkg")
    fi
    package_index=$((package_index + 1))
done

if [ "${#FAILED_PACKAGES[@]}" -eq 0 ]; then
    echo -e "\n==> All $TOTAL_PACKAGES pacman package(s) installed successfully!"
    exit 0
else
    echo -e "\n==> Partial or complete failure ($SUCCESS_COUNT/$TOTAL_PACKAGES installed; failed: ${FAILED_PACKAGES[*]})." >&2
    exit 1
fi
