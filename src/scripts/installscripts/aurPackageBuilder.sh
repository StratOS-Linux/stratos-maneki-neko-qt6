#!/bin/bash
# aurPackageBuilder.sh
# Usage: aurPackageBuilder.sh <pkg1> <pkg2> ...
# Standalone non-root AUR build helper (fetches PKGBUILD via yay -G and builds
# with makepkg in a temporary folder). Note: Maneki Neko's primary AUR workflow
# uses aurPackageInstaller.sh (yay --builddir ... --batchinstall --sudo pkexec).

set -o pipefail

if [ "$EUID" -eq 0 ]; then
    echo "[ERROR] aurPackageBuilder.sh must be run as a non-root user." >&2
    exit 1
fi

if ! command -v yay &> /dev/null; then
    echo "[ERROR] yay AUR helper is not installed. Aborting." >&2
    exit 1
fi

if [ "$#" -eq 0 ]; then
    echo "No packages specified. Usage: $0 <pkg1> <pkg2> ..." >&2
    exit 2
fi

TMP_AVAIL_KB=$(df -Pk /tmp 2>/dev/null | awk 'NR==2 {print $4}')
MIN_TMP_KB=3145728
if [[ "$TMP_AVAIL_KB" =~ ^[0-9]+$ ]] && [ "$TMP_AVAIL_KB" -ge "$MIN_TMP_KB" ]; then
    BUILD_DIR="/tmp/maneki-neko-aur"
else
    BUILD_DIR="${XDG_CACHE_HOME:-$HOME/.cache}/maneki-neko-aur"
fi
mkdir -p "$BUILD_DIR"

ERROR_COUNT=0
declare -a FAILED_PACKAGES=()
declare -a SUCCESS_PACKAGES=()

for pkg in "$@"; do
    echo -e "\n==> Fetching and building $pkg from AUR in $BUILD_DIR..."
    if [ -n "$pkg" ] && [ -d "$BUILD_DIR/$pkg" ]; then
        rm -rf "$BUILD_DIR/$pkg"
    fi

    if ! (cd "$BUILD_DIR" && yay -G "$pkg" < /dev/null); then
        echo "[ERROR] Failed to fetch PKGBUILD for $pkg" >&2
        FAILED_PACKAGES+=("$pkg")
        ERROR_COUNT=$((ERROR_COUNT + 1))
        continue
    fi

    if [ ! -f "$BUILD_DIR/$pkg/PKGBUILD" ]; then
        echo "[ERROR] PKGBUILD not found after yay -G for $pkg" >&2
        FAILED_PACKAGES+=("$pkg")
        ERROR_COUNT=$((ERROR_COUNT + 1))
        continue
    fi

    if ! (cd "$BUILD_DIR/$pkg" && PACMAN_AUTH=(pkexec) makepkg -s --noconfirm --needed --skippgpcheck < /dev/null); then
        echo "[ERROR] Failed to build $pkg" >&2
        FAILED_PACKAGES+=("$pkg")
        ERROR_COUNT=$((ERROR_COUNT + 1))
        continue
    fi

    PKGFILE=$(ls "$BUILD_DIR/$pkg"/*.pkg.tar.* "$BUILD_DIR"/*.pkg.tar.* 2>/dev/null | head -n1)
    if [ ! -f "$PKGFILE" ]; then
        echo "[ERROR] No built package archive found for $pkg" >&2
        FAILED_PACKAGES+=("$pkg")
        ERROR_COUNT=$((ERROR_COUNT + 1))
        continue
    fi

    echo "[OK] $pkg built successfully: $PKGFILE"
    SUCCESS_PACKAGES+=("$pkg")
done

echo -e "\nBuild completed with $ERROR_COUNT error(s) (${#SUCCESS_PACKAGES[@]} succeeded, ${#FAILED_PACKAGES[@]} failed)."
if [ "$ERROR_COUNT" -gt 0 ]; then
    exit 1
fi
exit 0
