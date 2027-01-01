"""Autostart `.desktop` file management for StratOS Maneki Neko (XDG Autostart spec)."""

from __future__ import annotations

import os
from pathlib import Path
import sys

from src.core.paths import (
    AUTOSTART_DESKTOP_FILE,
    AUTOSTART_DIR,
    LEGACY_AUTOSTART_DESKTOP_FILE,
    ROOT_DIR,
    SYSTEM_AUTOSTART_DESKTOP_FILE,
    resolve_asset,
)


def _desktop_file_is_hidden(desktop_file: Path) -> bool:
    """Return True if a `.desktop` file explicitly sets `Hidden=true` or `X-GNOME-Autostart-enabled=false`."""
    try:
        for line in desktop_file.read_text(encoding="utf-8", errors="replace").splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith("#"):
                continue
            if stripped.lower() == "hidden=true":
                return True
            if stripped.lower() == "x-gnome-autostart-enabled=false":
                return True
    except OSError:
        return False
    return False


def _resolve_launcher_exec_and_icon() -> tuple[str, str]:
    """Return `(exec_cmd, icon_value)` appropriate for `/opt/maneki-neko` or local dev runs."""
    installed_bin = Path("/usr/bin/maneki-neko")
    if installed_bin.is_file() and ROOT_DIR.resolve() == Path("/opt/maneki-neko"):
        return ("/usr/bin/maneki-neko", "maneki-neko")
    main_script = ROOT_DIR / "src" / "main.py"
    icon_path = resolve_asset("maneki_neko.png")
    return (f"{sys.executable} {main_script}", str(icon_path))


def is_autostart_enabled(
    *,
    user_file: Path = AUTOSTART_DESKTOP_FILE,
    legacy_file: Path = LEGACY_AUTOSTART_DESKTOP_FILE,
    system_file: Path = SYSTEM_AUTOSTART_DESKTOP_FILE,
) -> bool:
    """Return True if Maneki Neko is configured to launch at desktop login."""
    if user_file.is_file():
        return not _desktop_file_is_hidden(user_file)
    if legacy_file.is_file():
        return not _desktop_file_is_hidden(legacy_file)
    if system_file.is_file():
        return not _desktop_file_is_hidden(system_file)
    return False


def set_autostart_enabled(
    enabled: bool,
    *,
    user_file: Path = AUTOSTART_DESKTOP_FILE,
    legacy_file: Path = LEGACY_AUTOSTART_DESKTOP_FILE,
    system_file: Path = SYSTEM_AUTOSTART_DESKTOP_FILE,
) -> tuple[bool, str]:
    """Enable or disable autostart on login per the FreeDesktop Autostart spec.

    If a system-wide `/etc/xdg/autostart/maneki-neko.desktop` is installed by the
    package, disabling writes `Hidden=true` in `~/.config/autostart/maneki-neko.desktop`
    so the user override cleanly suppresses the system autostart entry.
    """
    autostart_dir = user_file.parent
    try:
        # Clean up legacy underscore filename if present
        if legacy_file.is_file() and legacy_file != user_file:
            legacy_file.unlink()

        if enabled:
            if system_file.is_file():
                # System-wide autostart exists: simply remove any user Hidden=true override
                if user_file.is_file():
                    user_file.unlink()
                return (True, "")

            autostart_dir.mkdir(parents=True, exist_ok=True)
            exec_cmd, icon_val = _resolve_launcher_exec_and_icon()
            content = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Version=1.0\n"
                "Name=StratOS Welcome\n"
                "GenericName=StratOS Companion & Software Installer\n"
                "Comment=Welcome, System Setup & Curated Software Companion for StratOS Linux\n"
                f"Exec={exec_cmd}\n"
                f"Icon={icon_val}\n"
                "X-GNOME-Autostart-enabled=true\n"
                "Terminal=false\n"
                "StartupNotify=false\n"
                "StartupWMClass=maneki-neko\n"
            )
            user_file.write_text(content, encoding="utf-8")
            os.chmod(user_file, 0o644)
            return (True, "")

        # Disabling autostart
        if system_file.is_file():
            autostart_dir.mkdir(parents=True, exist_ok=True)
            override = (
                "[Desktop Entry]\n"
                "Type=Application\n"
                "Name=StratOS Welcome\n"
                "Hidden=true\n"
                "X-GNOME-Autostart-enabled=false\n"
            )
            user_file.write_text(override, encoding="utf-8")
            os.chmod(user_file, 0o644)
            return (True, "")

        if user_file.is_file():
            user_file.unlink()
        return (True, "")
    except OSError as exc:
        return (False, str(exc))
