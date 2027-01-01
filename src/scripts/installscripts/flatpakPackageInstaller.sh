#!/bin/bash
# flatpakPackageInstaller.sh
# Usage:
#   System-wide: pkexec bash flatpakPackageInstaller.sh <app_id1> <app_id2> ...
#   Per-user:    bash flatpakPackageInstaller.sh <app_id1> <app_id2> ...

set -o pipefail

if [ "$#" -eq 0 ]; then
    echo "No packages specified. Usage: $0 <pkg1> <pkg2> ..." >&2
    exit 1
fi

if ! command -v flatpak &> /dev/null; then
    echo "[ERROR] flatpak is not available. Please install flatpak first." >&2
    exit 1
fi

TOTAL_PACKAGES=$#
FAILED_PACKAGES=()
SUCCESS_COUNT=0
PACKAGES=("$@")

if [ "$EUID" -eq 0 ]; then
    INSTALL_SCOPE="--system"
    SCOPE_DESC="system-wide"
    echo "==> Running with root privileges — installing Flatpaks system-wide (--system)..."
else
    INSTALL_SCOPE="--user"
    SCOPE_DESC="user-only"
    echo "==> Running as user — installing Flatpaks for current user only (--user)..."
fi

echo "==> Starting Flatpak installation for $TOTAL_PACKAGES package(s) ($SCOPE_DESC)..."

emit_progress() {
    local target="$1" phase="$2" state="$3" detail="$4" percent="$5"
    printf '@@PROGRESS {"target":"%s","source":"flatpak","phase":"%s","state":"%s","percent":%s,"detail":"%s"}\n' \
        "$target" "$phase" "$state" "$percent" "$detail"
}

package_index=1
for pkg in "${PACKAGES[@]}"; do
    echo -e "\n==> Installing package $package_index/$TOTAL_PACKAGES: $pkg ($SCOPE_DESC)"
    emit_progress "$pkg" "installing" "running" "Installing ($SCOPE_DESC)..." "null"
    if flatpak install flathub "$INSTALL_SCOPE" --noninteractive --assumeyes "$pkg"; then
        echo "[OK] $pkg installed successfully ($SCOPE_DESC)."
        emit_progress "$pkg" "done" "done" "Installed" "100"
        SUCCESS_COUNT=$((SUCCESS_COUNT + 1))
    else
        echo "[ERROR] Failed to install $pkg ($SCOPE_DESC)" >&2
        emit_progress "$pkg" "failed" "failed" "Install failed" "null"
        FAILED_PACKAGES+=("$pkg")
    fi
    package_index=$((package_index + 1))
done

if [ "${#FAILED_PACKAGES[@]}" -eq 0 ]; then
    echo -e "\n==> All $TOTAL_PACKAGES Flatpak package(s) installed successfully ($SCOPE_DESC)!"
    exit 0
else
    echo -e "\n==> Partial or complete failure ($SUCCESS_COUNT/$TOTAL_PACKAGES installed; failed: ${FAILED_PACKAGES[*]})." >&2
    exit 1
fi
