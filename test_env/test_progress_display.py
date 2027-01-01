#!/usr/bin/env python3
"""Automated test suite for Per-App Progress Tracking, @@PROGRESS Telemetry & AnimatedProgressBar."""

from __future__ import annotations

import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from PyQt6 import QtCore, QtWidgets
from PyQt6.QtTest import QTest

from src.core.environment import detect_edition
from src.core.paths import register_qt_search_paths
from src.core.runner import TaskItemSpec, TaskRunner
from src.core.theme_manager import ThemeManager
from src.ui.components import AnimatedProgressBar, TaskProgressList
from src.ui.main_window import MainWindow


def test_chunked_progress_marker_parsing() -> None:
    """Verify @@PROGRESS markers split across chunks are parsed cleanly and stripped from raw logs."""
    env = detect_edition("gnome", persist_cache=False)
    runner = TaskRunner(env_info=env, dry_run=True)

    logs: list[str] = []
    events: list[dict] = []
    runner.outputReceived.connect(logs.append)
    runner.appProgressUpdated.connect(events.append)

    # Feed a chunked stream with a marker split across two chunks + real error lines
    runner._process_stream_chunk("==> Building package...\n@@PROGR")
    runner._process_stream_chunk(
        'ESS {"target":"gsconnect","source":"aur","phase":"building","state":"running","percent":null,"detail":"Compiling..."}\n'
    )
    runner._process_stream_chunk("==> ERROR: Missing dependency foo\n", flush=True)

    joined_log = "".join(logs)
    assert "@@PROGRESS" not in joined_log, "Raw @@PROGRESS JSON must never appear in TerminalLogView"
    assert "==> Building package..." in joined_log
    assert "==> ERROR: Missing dependency foo" in joined_log, "Real error output must be preserved verbatim"
    assert len(events) == 1
    assert events[0]["target"] == "gsconnect"
    assert events[0]["phase"] == "building"
    assert events[0]["detail"] == "Compiling..."
    print("[PASS] Chunked @@PROGRESS line-buffered parsing & verbatim error preservation verified.")


def test_animated_progress_bar_and_task_list() -> None:
    """Verify indeterminate loop timer, determinate progression, spinner lifecycle, and zero idle CPU."""
    bar = AnimatedProgressBar()
    bar.resize(300, 10)
    bar.show()
    QTest.qWait(20)
    assert not bar.is_animating(), "Idle progress bar must not run a timer"

    # Indeterminate loop activates timer
    bar.set_indeterminate(True)
    bar.set_active(True)
    QTest.qWait(50)
    assert bar.is_indeterminate() and bar.is_animating()

    # Hiding stops timer immediately
    bar.hide()
    QTest.qWait(20)
    assert not bar.is_animating(), "Hidden progress bar must pause its timer"
    bar.show()
    QTest.qWait(20)
    assert bar.is_animating()

    # Completing stops timer cleanly
    bar.setRange(0, 300)
    bar.setValue(300)
    bar.set_active(False)
    QTest.qWait(20)
    assert not bar.is_animating(), "Completed progress bar must stop animating"
    bar.close()
    bar.deleteLater()

    # TaskProgressList shared spinner timer & per-app states
    tlist = TaskProgressList()
    tlist.resize(340, 140)
    tlist.show()
    items = [
        TaskItemSpec(target="firefox", display_name="Mozilla Firefox", source="pacman"),
        TaskItemSpec(target="gsconnect", display_name="GSConnect", source="aur"),
        TaskItemSpec(target="org.onlyoffice.desktopeditors", display_name="ONLYOFFICE", source="flatpak"),
    ]
    tlist.set_items(items)
    QTest.qWait(20)
    assert tlist.counts() == (0, 0, 0, 3)
    assert not tlist.is_animating(), "Queued-only list should not spin"

    tlist.update_item({"target": "firefox", "state": "done", "phase": "done", "detail": "Installed", "percent": 100})
    tlist.update_item({"target": "gsconnect", "state": "running", "phase": "building", "detail": "Compiling..."})
    QTest.qWait(40)
    assert tlist.counts() == (1, 0, 1, 3)
    assert tlist.is_animating(), "Active running row must drive shared spinner timer"
    assert tlist.row_for_target("gsconnect").detail_label.text() == "Compiling..."

    tlist.update_item({"target": "gsconnect", "state": "failed", "phase": "failed", "detail": "Build failed"})
    tlist.update_item({"target": "org.onlyoffice.desktopeditors", "state": "done", "phase": "done", "detail": "Installed"})
    QTest.qWait(20)
    assert tlist.counts() == (2, 1, 0, 3)
    assert not tlist.is_animating(), "Completed list must stop shared spinner timer"

    tlist.close()
    tlist.deleteLater()
    print("[PASS] AnimatedProgressBar loop/shimmer lifecycle & TaskProgressList spinner tracking verified.")


def test_live_dry_run_per_app_console_and_reparenting(app: QtWidgets.QApplication) -> None:
    """Verify multi-app dry-run updates per-app rows, survives detach/re-dock, and toggles logs."""
    register_qt_search_paths()
    env = detect_edition("gnome", persist_cache=False)
    tm = ThemeManager(app, env, initial_theme_override="tokyonight-dark")
    win = MainWindow(theme_manager=tm, dry_run=True)
    win.resize(1040, 660)
    win.show()
    QTest.qWait(30)

    win.carousel.scroll_to(6, animated=False)
    win.packages_page.clear_all_selections()
    win.packages_page._rows_by_id["firefox"].set_checked(True, immediate=True)
    win.packages_page._rows_by_id["librewolf"].set_checked(True, immediate=True)
    win.packages_page._rows_by_id["onlyoffice"].set_checked(True, immediate=True)

    done = {"finished": False, "ok": False}

    def on_done(all_ok: bool, _failed: int) -> None:
        done["finished"] = True
        done["ok"] = all_ok

    win.runner.queueCompleted.connect(on_done)
    win._trigger_package_install()
    QTest.qWait(80)

    cp = win.console_panel
    assert cp.task_list.isVisible()
    assert len(cp.task_list.rows()) == 3
    assert cp.progress_bar.is_animating()

    # Toggle collapsible output logs off & back on
    cp.logs_toggle_btn.click()
    assert not cp.log_view.isVisible()
    assert cp.logs_toggle_btn.text().startswith("▸")
    cp.logs_toggle_btn.click()
    assert cp.log_view.isVisible()
    assert cp.logs_toggle_btn.text().startswith("▾")

    # Detach mid-run -> TaskProgressList rows & animation stay intact
    win.detach_console(user_initiated=True)
    QTest.qWait(60)
    assert win.console_mode == "detached"
    assert len(cp.task_list.rows()) == 3

    # Wait for dry-run completion
    elapsed = 0
    while not done["finished"] and elapsed < 4000:
        QTest.qWait(50)
        elapsed += 50

    assert done["finished"] and done["ok"]
    assert cp.task_list.counts() == (3, 0, 0, 3)
    assert not cp.progress_bar.is_animating()
    assert not cp.task_list.is_animating()
    assert cp.progress_count_label.text() == "3 / 3"
    assert "@@PROGRESS" not in cp.log_view.toPlainText()

    win.close()
    win.deleteLater()
    QTest.qWait(15)
    print("[PASS] Multi-app dry-run per-app progress, collapsible logs, and detach survival verified.")


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    print("=== StratOS Maneki Neko — Per-App Progress & Animated Loop Test Suite ===")
    test_chunked_progress_marker_parsing()
    test_animated_progress_bar_and_task_list()
    test_live_dry_run_per_app_console_and_reparenting(app)
    print("=== ALL PROGRESS DISPLAY TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
