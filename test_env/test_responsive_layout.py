#!/usr/bin/env python3
"""Automated tests for responsive UI primitives and resolution-aware launch geometry."""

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
from src.core.window_geometry import (
    MAX_ASPECT_RATIO,
    MIN_ASPECT_RATIO,
    apply_initial_window_geometry,
    center_window_on_screen,
    compute_initial_window_geometry,
    parse_screen_spec,
    resolve_target_available_geometry,
)
from src.main import parse_args
from src.ui.components import FlowLayout, HeaderStepButton
from src.ui.main_window import MainWindow
from src.ui.responsive import (
    ContentClamp,
    ElidingLabel,
    ResponsivePixmapLabel,
    ResponsiveState,
)


def test_window_geometry_matrix() -> None:
    """Verify Proportional Clamped Viewport sizing across VM, laptop, desktop & ultrawide screens."""
    cases = [
        # (name, avail_rect, is_gnome, expected_w_range, expected_h_range)
        ("1024x768 GNOME", QtCore.QRect(0, 0, 1024, 736), True, (680, 680), (500, 530)),
        ("1024x768 WM", QtCore.QRect(0, 0, 1024, 736), False, (640, 660), (480, 530)),
        ("1280x800 VM GNOME", QtCore.QRect(0, 0, 1280, 768), True, (815, 825), (548, 560)),
        ("1280x800 VM WM", QtCore.QRect(0, 0, 1280, 768), False, (815, 825), (548, 560)),
        ("1366x768 GNOME", QtCore.QRect(0, 0, 1366, 736), True, (815, 830), (525, 535)),
        ("1920x1080 GNOME", QtCore.QRect(0, 0, 1920, 1048), True, (980, 980), (660, 660)),
        ("1920x1080 WM", QtCore.QRect(0, 0, 1920, 1048), False, (1040, 1040), (700, 700)),
        ("2560x1440 GNOME", QtCore.QRect(0, 0, 2560, 1408), True, (980, 980), (660, 660)),
        ("3440x1440 WM", QtCore.QRect(0, 0, 3440, 1408), False, (1040, 1040), (700, 700)),
        ("Secondary Monitor Offset", QtCore.QRect(1920, 32, 1280, 768), True, (815, 825), (548, 560)),
    ]

    for label, avail, is_gnome, (min_w, max_w), (min_h, max_h) in cases:
        rect = compute_initial_window_geometry(avail, is_gnome=is_gnome)
        assert min_w <= rect.width() <= max_w, f"{label}: width {rect.width()} not in [{min_w}, {max_w}]"
        assert min_h <= rect.height() <= max_h, f"{label}: height {rect.height()} not in [{min_h}, {max_h}]"
        aspect = rect.width() / rect.height()
        assert MIN_ASPECT_RATIO - 0.01 <= aspect <= MAX_ASPECT_RATIO + 0.01, (
            f"{label}: aspect {aspect:.3f} outside [{MIN_ASPECT_RATIO}, {MAX_ASPECT_RATIO}]"
        )
        # Centered inside available_geometry
        assert abs(rect.center().x() - avail.center().x()) <= 1, f"{label}: not centered X"
        assert abs(rect.center().y() - avail.center().y()) <= 1, f"{label}: not centered Y"

    # Specific 1280x800 VM breathing-room check: area < 52% of 1280x800, height < 75% of 768
    vm_rect = compute_initial_window_geometry(QtCore.QRect(0, 0, 1280, 768), is_gnome=True)
    area_ratio = (vm_rect.width() * vm_rect.height()) / (1280 * 800)
    assert area_ratio < 0.52, f"1280x800 VM launch area ratio too large: {area_ratio:.2%}"
    assert vm_rect.height() / 768 < 0.75

    # Screen spec parsing
    assert parse_screen_spec("1280x800") == QtCore.QSize(1280, 800)
    assert parse_screen_spec(" 1920X1080 ") == QtCore.QSize(1920, 1080)
    assert parse_screen_spec("1366×768") == QtCore.QSize(1366, 768)
    try:
        parse_screen_spec("not-a-size")
        raise AssertionError("Expected ValueError for invalid screen spec")
    except ValueError:
        pass

    # Simulated screen helper deducts panel height
    sim_avail = resolve_target_available_geometry(QtCore.QSize(1280, 800))
    assert sim_avail == QtCore.QRect(0, 0, 1280, 768)

    # Apply + center on an offscreen QWidget
    dummy = QtWidgets.QWidget()
    applied = apply_initial_window_geometry(
        dummy, is_gnome=True, simulated_screen=QtCore.QSize(1280, 800)
    )
    assert dummy.size() == applied.size()
    dummy.show()
    QTest.qWait(10)
    center_window_on_screen(dummy, available_geometry=sim_avail)
    dummy.close()
    dummy.deleteLater()
    print("[PASS] Resolution-aware launch geometry matrix & centering verified.")


def test_flow_layout() -> None:
    """Verify FlowLayout wraps children cleanly without overlap and supports centered alignment."""
    host = QtWidgets.QWidget()
    flow = FlowLayout(host, margin=0, h_spacing=6, v_spacing=6)
    buttons: list[QtWidgets.QPushButton] = []
    for text in (
        "All",
        "Web Browsers",
        "Media Players",
        "Office Suites",
        "Text & Code Editors",
        "Utilities & Extras",
    ):
        btn = QtWidgets.QPushButton(text, host)
        btn.setFixedSize(btn.sizeHint())
        flow.addWidget(btn)
        buttons.append(btn)

    # Narrow width forces 2+ rows
    host.resize(420, flow.heightForWidth(420))
    host.show()
    QTest.qWait(20)

    ys = {btn.y() for btn in buttons}
    assert len(ys) >= 2, f"Expected FlowLayout to wrap onto >=2 rows at 420px, got y={ys}"
    # Verify zero sibling overlap and every button fits inside 420px width
    for i, b1 in enumerate(buttons):
        assert b1.geometry().right() <= 420, f"Button {b1.text()} overflowed right edge"
        for b2 in buttons[i + 1 :]:
            assert not b1.geometry().intersects(b2.geometry()), (
                f"Overlap between {b1.text()} and {b2.text()}"
            )

    # Wide width collapses to 1 row
    host.resize(1100, flow.heightForWidth(1100))
    QTest.qWait(20)
    assert len({btn.y() for btn in buttons}) == 1, "Expected 1 row at 1100px width"

    # Centered alignment check
    flow.setRowAlignment(QtCore.Qt.AlignmentFlag.AlignHCenter)
    host.resize(1100, flow.heightForWidth(1100))
    QTest.qWait(20)
    left_edge = min(b.geometry().left() for b in buttons)
    right_margin = 1100 - max(b.geometry().right() for b in buttons) - 1
    assert abs(left_edge - right_margin) <= 2, (
        f"Centered FlowLayout not balanced: left={left_edge}, right={right_margin}"
    )

    host.close()
    host.deleteLater()
    print("[PASS] FlowLayout wrapping, zero-overlap, and centered row alignment verified.")


def test_responsive_primitives() -> None:
    """Verify ResponsiveState, ElidingLabel, ResponsivePixmapLabel, and ContentClamp."""
    s_compact = ResponsiveState.from_size(680, 500)
    assert s_compact.is_compact and s_compact.is_short
    assert s_compact.gutter(is_gnome=True) == 54
    assert s_compact.gutter(is_gnome=False) == 16

    s_medium = ResponsiveState.from_size(820, 554)
    assert s_medium.is_medium and s_medium.is_short
    assert s_medium.gutter(is_gnome=True) == 64

    s_expanded = ResponsiveState.from_size(1040, 700)
    assert s_expanded.is_expanded and not s_expanded.is_short
    assert s_expanded.gutter(is_gnome=True) == 78
    assert s_expanded.content_max_width(is_gnome=True) == 980
    assert s_expanded.content_max_width(is_gnome=False) == 1040

    # ElidingLabel never demands horizontal minimum width
    elide_lbl = ElidingLabel("A very long keyboard shortcut hint that should elide gracefully")
    assert elide_lbl.minimumSizeHint().width() == 0
    assert elide_lbl.text().startswith("A very long")

    # ResponsivePixmapLabel scales down proportionally inside narrow container
    pix = QtGui.QPixmap(400, 200)
    pix.fill(QtGui.QColor("#7aa2f7"))
    img_lbl = ResponsivePixmapLabel(max_size=(400, 200))
    img_lbl.set_source_pixmap(pix)
    img_lbl.resize(200, 200)
    img_lbl.show()
    QTest.qWait(20)
    rendered = img_lbl.pixmap()
    assert rendered is not None and not rendered.isNull()
    assert rendered.width() / rendered.devicePixelRatio() <= 200
    assert img_lbl.heightForWidth(200) == 100
    img_lbl.close()

    # ContentClamp: fills 100% when narrower than max_width, centers at max_width when wider
    inner = QtWidgets.QWidget()
    clamp = ContentClamp(child=inner, max_width=980)
    clamp.resize(700, 400)
    clamp.show()
    QTest.qWait(20)
    assert inner.width() == 700 and inner.x() == 0

    clamp.resize(1920, 400)
    QTest.qWait(20)
    assert inner.width() == 980
    assert abs(inner.x() - (1920 - 980) // 2) <= 1

    clamp.close()
    clamp.deleteLater()
    img_lbl.deleteLater()
    elide_lbl.deleteLater()
    print("[PASS] ResponsiveState, ElidingLabel, ResponsivePixmapLabel, and ContentClamp verified.")


def test_cli_args() -> None:
    """Verify `--simulate-screen` parsing in src/main.py."""
    args = parse_args(["--edition", "gnome", "--dry-run", "--simulate-screen", "1280x800"])
    assert args.edition == "gnome"
    assert args.dry_run is True
    assert args.simulate_screen == "1280x800"
    print("[PASS] CLI `--simulate-screen` argument verified.")


def _widget_rect_in(widget: QtWidgets.QWidget, ancestor: QtWidgets.QWidget) -> QtCore.QRect:
    top_left = widget.mapTo(ancestor, QtCore.QPoint(0, 0))
    return QtCore.QRect(top_left, widget.size())


def _assert_no_overlap(
    widgets: list[QtWidgets.QWidget],
    ancestor: QtWidgets.QWidget,
    context: str,
) -> None:
    visible = [w for w in widgets if w.isVisible() and w.width() > 0 and w.height() > 0]
    for i, w1 in enumerate(visible):
        r1 = _widget_rect_in(w1, ancestor)
        for w2 in visible[i + 1 :]:
            r2 = _widget_rect_in(w2, ancestor)
            assert not r1.intersects(r2), (
                f"[{context}] Overlap detected between {w1.objectName() or type(w1).__name__} {r1} "
                f"and {w2.objectName() or type(w2).__name__} {r2}"
            )


def _assert_no_pill_crush(root: QtWidgets.QWidget, context: str) -> None:
    for pill in root.findChildren(HeaderStepButton):
        if not pill.isVisible():
            continue
        min_w = pill.minimumSizeHint().width()
        assert pill.width() >= min_w, (
            f"[{context}] HeaderStepButton '{pill.text()}' crushed: width={pill.width()} < min={min_w}"
        )


def _assert_no_horizontal_overflow(scroll: QtWidgets.QScrollArea, context: str) -> None:
    inner = scroll.widget()
    vp = scroll.viewport()
    if inner is None or vp is None or not scroll.isVisible():
        return
    assert inner.width() <= vp.width() + 2, (
        f"[{context}] Horizontal scroll overflow: content={inner.width()} > viewport={vp.width()}"
    )


def test_mainwindow_responsive_audit(app: QtWidgets.QApplication) -> None:
    """Audit GNOME and WM editions across compact, medium, expanded, and maximized sizes."""
    register_qt_search_paths()

    # 1. Verify simulated 1280x800 VM launch sizing on MainWindow
    env_vm = detect_edition("gnome", persist_cache=False)
    tm = ThemeManager(app, env_vm, initial_theme_override="tokyonight-dark")
    vm_win = MainWindow(
        theme_manager=tm, dry_run=True, simulated_screen=QtCore.QSize(1280, 800)
    )
    vm_win.show()
    QTest.qWait(30)
    assert 810 <= vm_win.width() <= 830, f"Unexpected VM launch width: {vm_win.width()}"
    assert 545 <= vm_win.height() <= 565, f"Unexpected VM launch height: {vm_win.height()}"
    vm_win.close()
    vm_win.deleteLater()
    QTest.qWait(10)

    # 2. Full-edition matrix audit (WM + GNOME)
    edition_matrix = [
        ("hyprland", [(640, 480), (760, 540), (820, 554), (960, 660), (1920, 1080)]),
        ("gnome", [(680, 500), (760, 540), (820, 554), (960, 660), (1920, 1080)]),
    ]

    for edition_name, sizes in edition_matrix:
        is_gnome = edition_name == "gnome"
        env = detect_edition(edition_name, persist_cache=False)
        tm.set_environment(env)
        win = MainWindow(theme_manager=tm, dry_run=True)
        win.show()
        QTest.qWait(30)

        for w, h in sizes:
            win.resize(w, h)
            QTest.qWait(25)
            ctx_base = f"{edition_name}@{w}x{h}"

            # Check HeaderBar pills (WM) and FooterBar controls
            _assert_no_pill_crush(win.header_bar, f"{ctx_base}/header")
            if not is_gnome:
                _assert_no_overlap(
                    [win.keybind_label, win.back_btn, win.primary_btn],
                    win.footer_bar,
                    f"{ctx_base}/footer",
                )

            # Visit every step / slide
            for step in range(win.step_count()):
                if win.carousel is not None:
                    win.carousel.scroll_to(step, animated=False)
                else:
                    win.go_to_step(step)
                QTest.qWait(20)
                ctx = f"{ctx_base}/step{step}"

                # PackagesPage: zero overlap in top bar, search bar, category pills, and rows
                if step == win.step_count() - 1:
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
                        f"{ctx}/packages_filter",
                    )
                    _assert_no_pill_crush(pkg, f"{ctx}/packages_pills")
                    _assert_no_horizontal_overflow(pkg.scroll, f"{ctx}/packages_scroll")

                    # Check VLC 3-pill row doesn't overlap its own text & controls
                    vlc_row = pkg._rows_by_id["vlc"]
                    _assert_no_overlap(
                        [vlc_row._text_container, vlc_row._controls_container],
                        vlc_row,
                        f"{ctx}/vlc_row",
                    )

                    # Verify ContentClamp at 1920x1080 wide window
                    if w >= 1920:
                        expected_max = ResponsiveState.content_max_width(is_gnome)
                        assert pkg.scroll_content.width() <= expected_max + 1, (
                            f"[{ctx}] scroll_content exceeded clamp: {pkg.scroll_content.width()}"
                        )
                        assert pkg.filter_frame.width() <= expected_max + 1, (
                            f"[{ctx}] filter_frame exceeded clamp: {pkg.filter_frame.width()}"
                        )
                        left_gap = pkg.filter_frame.x()
                        right_gap = pkg.filter_clamp.width() - (pkg.filter_frame.x() + pkg.filter_frame.width())
                        assert abs(left_gap - right_gap) <= 2, (
                            f"[{ctx}] filter_frame not centered in ContentClamp: left={left_gap}, right={right_gap}"
                        )

                # SetupPage: check DefaultAppRow overlap & scroll overflow
                if (is_gnome and step == 5) or (not is_gnome and step == 2):
                    setup = win.setup_page
                    _assert_no_horizontal_overflow(setup.scroll, f"{ctx}/setup_scroll")
                    for row_id, drow in setup.default_app_rows.items():
                        _assert_no_overlap(
                            [drow._text_container, drow._controls_container],
                            drow,
                            f"{ctx}/default_app_{row_id}",
                        )

                # OverviewPage (WM step 1): check reflow direction & zero horizontal overflow
                if not is_gnome and step == 1 and win.overview_page is not None:
                    ov = win.overview_page
                    expected_dir = (
                        QtWidgets.QBoxLayout.Direction.TopToBottom
                        if w < 860
                        else QtWidgets.QBoxLayout.Direction.LeftToRight
                    )
                    assert ov.split_layout.direction() == expected_dir, (
                        f"[{ctx}] OverviewPage split direction mismatch at width={w}"
                    )
                    _assert_no_horizontal_overflow(ov.scroll, f"{ctx}/overview_scroll")

                # GNOME Tour Slide 0: verify action pills don't overlap or clip
                if is_gnome and step == 0 and win.tour_slides:
                    s0 = win.tour_slides[0]
                    _assert_no_pill_crush(s0, f"{ctx}/slide0_pills")
                    assert s0.body_label.width() <= 560

            # Verify Console opens detached on compact sizes (<=680px) and docked on wide sizes (>=960px)
            if w <= 680:
                win.show_console()
                QTest.qWait(25)
                assert win.console_mode == "detached", f"[{ctx_base}] Expected detached console on narrow window"
                assert win.console_dialog.isVisible()
                cp = win.console_panel
                _assert_no_overlap(
                    [cp.title_label, cp.detach_btn, cp.close_btn, cp.status_label, cp.progress_bar, cp.clear_btn, cp.cancel_btn],
                    cp,
                    f"{ctx_base}/console_detached",
                )
                win.hide_console()
            elif w >= 960:
                win.show_console(prefer_mode="docked")
                QTest.qWait(25)
                assert win.console_mode == "docked", f"[{ctx_base}] Expected docked side console on wide window"
                assert win.console_side_dock.isVisible()
                cp = win.console_panel
                _assert_no_overlap(
                    [cp.title_label, cp.detach_btn, cp.close_btn, cp.status_label, cp.progress_bar, cp.clear_btn, cp.cancel_btn],
                    cp,
                    f"{ctx_base}/console_docked",
                )
                win.hide_console()

        win.close()
        win.deleteLater()
        QTest.qWait(15)

    print("[PASS] Full GNOME & WM responsive audit (640x480..1920x1080): zero overlaps, zero pill crush, centered ContentClamp verified.")


def main() -> int:
    app = QtWidgets.QApplication(sys.argv)
    app.setDesktopFileName("maneki-neko")
    assert app.desktopFileName() == "maneki-neko"

    print("=== StratOS Maneki Neko — Responsive UI & Geometry Full Test Suite ===")
    test_window_geometry_matrix()
    test_flow_layout()
    test_responsive_primitives()
    test_cli_args()
    test_mainwindow_responsive_audit(app)
    print("=== ALL RESPONSIVE & GEOMETRY TESTS PASSED ===")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
