"""Resolution-aware initial window sizing and centering ("Proportional Clamped Viewport").

Designed so StratOS Maneki Neko launches at an ergonomic, non-intrusive size across
low-resolution VM defaults (e.g. 1280x800), budget laptops (1366x768), standard 1080p/1440p
desktops, and HiDPI displays — while keeping the window freely resizable by the user.

Wayland vs. X11 notes:
- Initial `resize(w, h)` is applied *before* `window.show()` so Wayland compositors
  (Mutter, Hyprland, SwayFX, Niri) receive the exact initial `xdg_toplevel` size on
  first configure.
- Client-side `move(x, y)` works on X11/XWayland and is a harmless no-op on Wayland
  (where placement is governed by the compositor and `desktopFileName` / `app_id`).
"""

from __future__ import annotations

import re

from PyQt6 import QtCore, QtGui, QtWidgets

# Proportional occupancy targets relative to QScreen.availableGeometry() (logical DIPs)
WIDTH_RATIO: float = 0.64
HEIGHT_RATIO: float = 0.72

# Launch size bounds (logical pixels)
GNOME_MIN_LAUNCH_SIZE: tuple[int, int] = (680, 500)
GNOME_MAX_LAUNCH_SIZE: tuple[int, int] = (980, 660)

WM_MIN_LAUNCH_SIZE: tuple[int, int] = (640, 480)
WM_MAX_LAUNCH_SIZE: tuple[int, int] = (1040, 700)

# Frame & breathing-room ceiling margins subtracted from availableGeometry
FRAME_MARGIN_W: int = 48
FRAME_MARGIN_H: int = 72  # Accounts for ~36px titlebar + top/bottom desktop air

# Aspect-ratio guardrail prevents thin ribbons on ultrawides or tall boxes on narrow screens
MIN_ASPECT_RATIO: float = 1.30
MAX_ASPECT_RATIO: float = 1.55

# Synthetic top-panel deduction used with `--simulate-screen WxH`
SIMULATED_PANEL_HEIGHT: int = 32

_SCREEN_SPEC_RE = re.compile(r"^\s*(\d+)\s*[xX×]\s*(\d+)\s*$")


def parse_screen_spec(spec: str) -> QtCore.QSize:
    """Parse a `WxH` string (e.g. `'1280x800'`) into a validated `QSize`."""
    match = _SCREEN_SPEC_RE.match(spec)
    if not match:
        raise ValueError(
            f"Invalid screen size '{spec}'. Expected format 'WxH' (e.g. '1280x800')."
        )
    width = int(match.group(1))
    height = int(match.group(2))
    if not (320 <= width <= 15360 and 240 <= height <= 8640):
        raise ValueError(
            f"Screen dimensions {width}x{height} out of reasonable range (320x240..15360x8640)."
        )
    return QtCore.QSize(width, height)


def resolve_target_available_geometry(
    simulated_screen: QtCore.QSize | None = None,
) -> QtCore.QRect:
    """Return usable logical desktop geometry (`availableGeometry`) for launch sizing.

    If `simulated_screen` is provided (via `--simulate-screen WxH`), returns a synthetic
    work-area rectangle subtracting a standard 32px desktop panel height.
    """
    if simulated_screen is not None and simulated_screen.isValid():
        usable_h = max(240, simulated_screen.height() - SIMULATED_PANEL_HEIGHT)
        return QtCore.QRect(0, 0, simulated_screen.width(), usable_h)

    screen = QtGui.QGuiApplication.screenAt(QtGui.QCursor.pos())
    if screen is None:
        screen = QtGui.QGuiApplication.primaryScreen()
    if screen is not None:
        avail = screen.availableGeometry()
        if avail.isValid() and avail.width() > 0 and avail.height() > 0:
            return avail

    # Safe fallback (typical 1280x800 VM work area)
    return QtCore.QRect(0, 0, 1280, 768)


def compute_initial_window_geometry(
    available_geometry: QtCore.QRect,
    *,
    is_gnome: bool,
) -> QtCore.QRect:
    """Compute a centered, clamped launch `QRect` inside `available_geometry`.

    Uses proportional viewport sizing (`64%` width × `72%` height) clamped to
    edition-specific min/max bounds and an aspect-ratio guardrail `[1.30, 1.55]`.
    """
    min_w, min_h = GNOME_MIN_LAUNCH_SIZE if is_gnome else WM_MIN_LAUNCH_SIZE
    max_w, max_h = GNOME_MAX_LAUNCH_SIZE if is_gnome else WM_MAX_LAUNCH_SIZE

    avail_w = max(1, available_geometry.width())
    avail_h = max(1, available_geometry.height())

    # Effective minimums never exceed the available display itself
    eff_min_w = min(min_w, avail_w)
    eff_min_h = min(min_h, avail_h)

    # Safety ceiling preserves room for window decorations and desktop margin
    max_safe_w = min(avail_w, max(eff_min_w, avail_w - FRAME_MARGIN_W))
    max_safe_h = min(avail_h, max(eff_min_h, avail_h - FRAME_MARGIN_H))

    raw_w = round(avail_w * WIDTH_RATIO)
    raw_h = round(avail_h * HEIGHT_RATIO)

    w = max(eff_min_w, min(raw_w, max_w, max_safe_w))
    h = max(eff_min_h, min(raw_h, max_h, max_safe_h))

    # Enforce aspect-ratio guardrail [1.30, 1.55] without violating hard bounds
    if h > 0:
        aspect = w / h
        if aspect > MAX_ASPECT_RATIO:
            w = max(eff_min_w, min(max_safe_w, int(h * MAX_ASPECT_RATIO)))
        elif aspect < MIN_ASPECT_RATIO:
            h = max(eff_min_h, min(max_safe_h, int(w / MIN_ASPECT_RATIO)))

    x = available_geometry.x() + max(0, (avail_w - w) // 2)
    y = available_geometry.y() + max(0, (avail_h - h) // 2)
    return QtCore.QRect(x, y, w, h)


def apply_initial_window_geometry(
    window: QtWidgets.QWidget,
    *,
    is_gnome: bool,
    simulated_screen: QtCore.QSize | None = None,
) -> QtCore.QRect:
    """Resize and pre-center `window` before `show()` based on screen geometry."""
    avail = resolve_target_available_geometry(simulated_screen=simulated_screen)
    target = compute_initial_window_geometry(avail, is_gnome=is_gnome)
    window.resize(target.size())

    # On X11/XWayland this pre-centers the window; on Wayland it is a harmless no-op.
    platform = (QtGui.QGuiApplication.platformName() or "").lower()
    if "wayland" not in platform:
        window.move(target.topLeft())
    return target


def center_window_on_screen(
    window: QtWidgets.QWidget,
    available_geometry: QtCore.QRect | None = None,
) -> None:
    """One-shot post-show centering accounting for exact window-manager frame geometry.

    No-op on Wayland where top-level placement is owned by the compositor.
    """
    platform = (QtGui.QGuiApplication.platformName() or "").lower()
    if "wayland" in platform:
        return

    avail = available_geometry
    if avail is None:
        win_screen = window.screen()
        if win_screen is not None:
            avail = win_screen.availableGeometry()
        else:
            avail = resolve_target_available_geometry()

    frame = window.frameGeometry()
    frame.moveCenter(avail.center())

    # Clamp top-left inside usable area so titlebars never clip above a top panel
    clamped_x = max(avail.x(), min(frame.x(), avail.right() - frame.width() + 1))
    clamped_y = max(avail.y(), min(frame.y(), avail.bottom() - frame.height() + 1))
    window.move(clamped_x, clamped_y)
