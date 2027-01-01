#!/bin/bash
# aurPackageInstaller.sh
# Usage: aurPackageInstaller.sh <pkg1> <pkg2> ...
# Runs as a non-root user: uses yay to build AUR packages in a temporary build
# directory (/tmp when >=3 GiB is free, else ~/.cache) and batch-installs the
# built packages via Polkit (pkexec) with real-time console output.

set -o pipefail

if [ "$EUID" -eq 0 ]; then
    echo "[ERROR] aurPackageInstaller.sh must be run as a non-root user (yay invokes pkexec when root is needed)." >&2
    exit 1
fi

if [ "$#" -eq 0 ]; then
    echo "No packages specified. Usage: $0 <pkg1> <pkg2> ..." >&2
    exit 2
fi

if ! command -v yay &> /dev/null; then
    echo "[ERROR] 'yay' AUR helper is not installed. Please install yay first." >&2
    exit 1
fi

if ! command -v pkexec &> /dev/null; then
    echo "[ERROR] 'pkexec' (polkit) is not installed; cannot elevate privileges for package installation." >&2
    exit 1
fi

# Prefer RAM-backed /tmp when >= 3 GiB is free; fall back to ~/.cache on low-RAM VMs
TMP_AVAIL_KB=$(df -Pk /tmp 2>/dev/null | awk 'NR==2 {print $4}')
MIN_TMP_KB=3145728  # 3 GiB in KiB

if [[ "$TMP_AVAIL_KB" =~ ^[0-9]+$ ]] && [ "$TMP_AVAIL_KB" -ge "$MIN_TMP_KB" ]; then
    BUILD_DIR="/tmp/maneki-neko-aur"
    echo "==> Using temporary build directory: $BUILD_DIR ($((TMP_AVAIL_KB / 1024)) MiB free in /tmp)"
else
    CACHE_ROOT="${XDG_CACHE_HOME:-$HOME/.cache}"
    BUILD_DIR="$CACHE_ROOT/maneki-neko-aur"
    echo "==> Less than 3 GiB free in /tmp; falling back to disk build directory: $BUILD_DIR"
fi

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR"

cleanup() {
    rm -rf "$BUILD_DIR"
}
trap cleanup EXIT

echo "==> Building and batch-installing $# AUR package(s) with yay: $*"

yay -S \
    --builddir "$BUILD_DIR" \
    --batchinstall \
    --cleanafter \
    --noconfirm \
    --needed \
    --sudo pkexec \
    --sudoflags "" \
    --sudoloop=false \
    --answerclean None \
    --answerdiff None \
    --answeredit None \
    --noremovemake \
    --mflags "--skippgpcheck" \
    "$@" < /dev/null

status=$?
if [ "$status" -eq 0 ]; then
    echo "==> All requested AUR packages built and installed successfully!"
else
    echo "[ERROR] yay exited with status $status." >&2
fi
exit "$status"
