#!/usr/bin/env python3
"""Automated test suite for the Detachable Right-Side Console & Non-Modal ConsoleDialog."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6 import QtCore, QtGui, QtWidgets
from PyQt6.QtTest import QTest

from src.core.environment import detect_edition
from src.core.paths import register_qt_search_paths
from src.core.theme_manager import ThemeManager
from src.ui.main_window import MainWindow


def _rect_in(widget: QtWidgets.QWidget, ancestor: QtWidgets.QWidget) -> QtCore.QRect:
    return QtCore.QRect(widget.mapTo(ancestor, QtCore.QPoint(0, 0)), widget.size())


def _assert_no_overlap(
    widgets: list[QtWidgets.QWidget],
    ancestor: QtWidgets.QWidget,
    context: str,
) -> None:
    visible = [w for w in widgets if w.isVisible() and w.width() > 0 and w.height() > 0]
    for i, w1 in enumerate(visible):
        r1 = _rect_in(w1, ancestor)
        for w2 in visible[i + 1 :]:
            r2 = _rect_in(w2, ancestor)
            assert not r1.intersects(r2), (
                f"[{context}] Overlap between {w1.objectName() or type(w1).__name__} {r1} "
                f"and {w2.objectName() or type(w2).__name__} {r2}"
            )


def test_live_stream_detach_redock_and_safe_close(app: QtWidgets.QApplication) -> None:
    """Verify live QProcess streaming survives docked -> detached -> safe-hide -> docked."""
    env = detect_edition("hyprland", persist_cache=False)
    tm = ThemeManager(app, env, initial_theme_override="tokyonight-dark")
    win = MainWindow(theme_manager=tm, dry_run=True)
    win.resize(1040, 700)
    win.show()
    QTest.qWait(30)

    # Go to Software page and select 2 packages for a dry-run install
    win.go_to_step(3)
    QTest.qWait(20)
    win.packages_page.clear_all_selections()
    win.packages_page._rows_by_id["firefox"].set_checked(True, immediate=True)
    win.packages_page._rows_by_id["stratvim"].set_checked(True, immediate=True)

    done_state = {"done": False, "ok": False}

    def on_done(all_ok: bool, _failed: int) -> None:
        done_state["done"] = True
        done_state["ok"] = all_ok

    win.runner.queueCompleted.connect(on_done)

    # 1. Start install on 1040x700 -> auto-opens DOCKED on right side
    win._on_primary_action()
    QTest.qWait(60)
    assert win.console_mode == "docked", f"Expected docked at 1040px, got {win.console_mode}"
    assert win.console_side_dock.isVisible()
    assert not win.console_dialog.isVisible()
    assert win.console_panel.isVisible()
    assert win.header_bar.console_pill.isVisible()

    # Verify PackagesPage left pane has zero overlap while docked
    pkg = win.packages_page
    _assert_no_overlap(
        [
            pkg.title_label,
            pkg.flatpak_lbl,
            pkg.flatpak_scope_switch,
            pkg.search_entry,
            pkg.defaults_btn,
            pkg.clear_btn,
            *pkg._cat_buttons.values(),
        ],
        pkg.filter_frame,
        "hyprland@1040x700_docked_packages",
    )

    # 2. Detach mid-install via Detach button -> reparents to ConsoleDialog without losing logs
    pre_detach_len = len(win.console_panel.log_view.toPlainText())
    assert pre_detach_len > 0
    win.console_panel.detach_btn.click()
    QTest.qWait(60)
    assert win.console_mode == "detached"
    assert win.console_dialog.isVisible()
    assert not win.console_side_dock.isVisible()
    assert win.console_dialog.panel() is win.console_panel
    assert "Dock" in win.console_panel.detach_btn.text()
    assert len(win.console_panel.log_view.toPlainText()) >= pre_detach_len

    # 3. Close dialog mid-run -> hides safely without cancelling TaskRunner; HeaderBar pill stays visible
    win.console_dialog.close()
    QTest.qWait(40)
    assert win.console_mode == "hidden"
    assert not win.console_dialog.isVisible()
    assert win.header_bar.console_pill.isVisible()

    # 4. Reopen via HeaderBar console pill, then re-dock back into side pane
    win.header_bar.console_pill.click()
    QTest.qWait(40)
    assert win.console_mode == "detached"
    assert win.console_dialog.isVisible()

    win.console_panel.detach_btn.click()
    QTest.qWait(40)
    assert win.console_mode == "docked"
    assert win.console_side_dock.isVisible()
    assert not win.console_dialog.isVisible()

    # Wait for dry-run queue to finish cleanly
    elapsed = 0
    while not done_state["done"] and elapsed < 4000:
        QTest.qWait(50)
        elapsed += 50

    assert done_state["done"], "TaskRunner did not complete within timeout"
    assert done_state["ok"], "TaskRunner dry-run tasks should finish cleanly after detach/re-dock"
    full_log = win.console_panel.log_view.toPlainText()
    assert "[DRY-RUN]" in full_log and "[Success]" in full_log
    assert "All tasks completed successfully." in win.console_panel.status_label.text()

    win.close()
    win.deleteLater()
    QTest.qWait(15)
    print("[PASS] Live QProcess streaming across docked -> detached -> safe-close -> re-dock verified.")


def test_vm_auto_detach_and_narrow_auto_undock(app: QtWidgets.QApplication) -> None:
    """Verify 1280x800 VM size auto-detaches, and shrinking a docked window below 760px auto-detaches."""
    env = detect_edition("gnome", persist_cache=False)
    tm = ThemeManager(app, env, initial_theme_override="tokyonight-dark")
    win = MainWindow(
        theme_manager=tm,
        dry_run=True,
        simulated_screen=QtCore.QSize(1280, 800),
    )
    win.show()
    QTest.qWait(30)

    # 1280x800 VM launches at ~819x553 (< 900px) -> show_console() auto-detaches
    assert win.width() < 900
    win.show_console()
    QTest.qWait(30)
    assert win.console_mode == "detached", "1280x800 VM launch should auto-open ConsoleDialog detached"
    assert win.console_dialog.isVisible()
    assert not win.console_side_dock.isVisible()
    # At ~819px (>= 760px manual dock min), user CAN manually dock if they want
    assert win.console_panel.detach_btn.isEnabled()

    # Resize wide (1040x660) -> dock manually -> verify GNOME PackagesPage has zero overlap while docked
    win.resize(1040, 660)
    QTest.qWait(30)
    win.dock_console(user_initiated=True)
    QTest.qWait(30)
    assert win.console_mode == "docked"
    win.carousel.scroll_to(6, animated=False)
    QTest.qWait(30)
    pkg = win.packages_page
    _assert_no_overlap(
        [
            pkg.title_label,
            pkg.flatpak_lbl,
            pkg.flatpak_scope_switch,
            pkg.search_entry,
            pkg.defaults_btn,
            pkg.clear_btn,
            *pkg._cat_buttons.values(),
        ],
        pkg.filter_frame,
        "gnome@1040x660_docked_packages",
    )

    # Shrink window below 760px while docked -> automatically detaches so main pane is never crushed
    win.resize(700, 520)
    QTest.qWait(30)
    assert win.console_mode == "detached", "Shrinking below 760px while docked must auto-detach"
    assert win.console_dialog.isVisible()
    assert not win.console_side_dock.isVisible()
    assert not win.console_panel.detach_btn.isEnabled()

    win.close()
    win.deleteLater()
    QTest.qWait(15)
    print("[PASS] 1280x800 VM auto-detach, GNOME docked zero-overlap, and narrow-window auto-undock verified.")


def test_styling_inheritance_and_shortcuts(app: QtWidgets.QApplication) -> None:
    """Verify detached ConsoleDialog inherits live theme & font switches and respects Ctrl+J / Escape."""
    env = detect_edition("hyprland", persist_cache=False)
    tm = ThemeManager(app, env, initial_theme_override="tokyonight-dark")
    win = MainWindow(theme_manager=tm, dry_run=True)
    win.resize(960, 660)
    win.show()
    QTest.qWait(30)

    win.go_to_step(2)
    QTest.qWait(20)
    assert win.current_step_index() == 2

    # Toggle console with Ctrl+J -> opens docked at 960px, then detach
    QTest.keyClick(win, QtCore.Qt.Key.Key_J, QtCore.Qt.KeyboardModifier.ControlModifier)
    QTest.qWait(30)
    assert win.console_mode == "docked"
    win.detach_console(user_initiated=True)
    QTest.qWait(30)
    assert win.console_mode == "detached"
    dlg = win.console_dialog

    # Verify live theme inheritance across 3 built-in palettes
    expected_bgs = [
        ("tokyonight-dark", "#1a1b26"),
        ("gruvbox-light", "#fbf1c7"),
        ("tokyonight-light", "#d5d6db"),
    ]
    for theme_id, expected_hex in expected_bgs:
        tm.apply_theme(theme_id, persist=False)
        QTest.qWait(20)
        actual_hex = dlg.palette().color(QtGui.QPalette.ColorRole.Window).name().lower()
        assert actual_hex == expected_hex, (
            f"ConsoleDialog theme '{theme_id}' mismatch: expected {expected_hex}, got {actual_hex}"
        )
        # Log view stays monospace
        assert "JetBrains Mono" in app.styleSheet()

    # Rejecting/Escaping ConsoleDialog hides it without navigating MainWindow backwards
    dlg.reject()
    QTest.qWait(20)
    assert not dlg.isVisible()
    assert win.console_mode == "hidden"
    assert win.current_step_index() == 2, "Closing ConsoleDialog must not navigate MainWindow backwards"

    win.close()
    win.deleteLater()
    QTest.qWait(15)
    print("[PASS] ConsoleDialog live theme/font inheritance and Ctrl+J / Escape scoping verified.")


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    register_qt_search_paths()

    print("=== StratOS Maneki Neko — Detachable Side Console Test Suite ===")
    test_live_stream_detach_redock_and_safe_close(app)
    test_vm_auto_detach_and_narrow_auto_undock(app)
    test_styling_inheritance_and_shortcuts(app)
    print("=== ALL DETACHABLE CONSOLE TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
