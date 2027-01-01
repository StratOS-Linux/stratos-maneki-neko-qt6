"""Single-window QMainWindow shell supporting GNOME Tour Carousel UX & Tiling WM Stacked UX."""

from __future__ import annotations

from typing import Literal

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.paths import resolve_asset
from src.core.runner import TaskRunner, cleanup_orphaned_aur_caches
from src.core.theme_manager import ThemeManager
from src.core.window_geometry import (
    GNOME_MIN_LAUNCH_SIZE,
    WM_MIN_LAUNCH_SIZE,
    apply_initial_window_geometry,
    center_window_on_screen,
    resolve_target_available_geometry,
)
from src.ui.components import (
    AdwCarouselWidget,
    ConsolePanel,
    HeaderBar,
    KnobSplitter,
    RescueBanner,
)
from src.ui.dialogs import ConsoleDialog, CreditsDialog
from src.ui.navigation_filter import NavigationFilter
from src.ui.pages import (
    GnomeTourSlide,
    OverviewPage,
    PackagesPage,
    SetupPage,
    WelcomePage,
    build_gnome_tour_slides,
)
from src.ui.responsive import ElidingLabel, ResponsiveState

ConsoleMode = Literal["hidden", "docked", "detached"]

AUTO_DOCK_MIN_WINDOW_WIDTH: int = 900
MANUAL_DOCK_MIN_WINDOW_WIDTH: int = 760

GNOME_TOUR_STEPS: tuple[str, ...] = (
    "Welcome",
    "Multi-Strata",
    "Package Tooling",
    "Desktop",
    "Development",
    "System Setup",
    "Software",
)


class MainWindow(QtWidgets.QMainWindow):
    """Main window for StratOS Maneki Neko (PyQt6).

    - In GNOME mode (`ui_mode == "gnome"`): Renders a 7-slide animated `AdwCarouselWidget`
      with `CarouselIndicatorDots` in the `HeaderBar`, floating circular `<` and `>` buttons,
      and no bottom `FooterBar` (replicating GNOME Tour).
    - In Window Manager mode (`ui_mode == "wm"`): Renders the 4-step `QStackedWidget`
      with `HeaderStepButton` pills and keyboard-hint `FooterBar`.
    """

    def __init__(
        self,
        theme_manager: ThemeManager,
        dry_run: bool = False,
        simulated_screen: QtCore.QSize | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.theme_manager = theme_manager
        self.dry_run = dry_run
        self._simulated_screen = simulated_screen
        self._is_gnome_carousel = self.theme_manager.env_info.ui_mode == "gnome"

        self.runner = TaskRunner(
            env_info=self.theme_manager.env_info,
            dry_run=self.dry_run,
            parent=self,
        )
        self.runner.queueCompleted.connect(self._on_runner_queue_completed)

        self._update_window_title()
        min_w, min_h = (
            GNOME_MIN_LAUNCH_SIZE if self._is_gnome_carousel else WM_MIN_LAUNCH_SIZE
        )
        self.setMinimumSize(min_w, min_h)
        self._initial_center_done: bool = False
        self._last_window_state: ResponsiveState | None = None
        self._last_content_state: ResponsiveState | None = None
        self._console_mode: ConsoleMode = "hidden"
        self._user_prefers_detached: bool = False
        self._last_dock_width: int = 340
        self._console_status_text: str = ""
        self._console_is_running: bool = False
        apply_initial_window_geometry(
            self,
            is_gnome=self._is_gnome_carousel,
            simulated_screen=self._simulated_screen,
        )

        icon_path = resolve_asset("images:maneki_neko.png")
        if icon_path.is_file():
            self.setWindowIcon(QtGui.QIcon(str(icon_path)))

        central = QtWidgets.QWidget(self)
        self.setCentralWidget(central)
        root_layout = QtWidgets.QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)

        # 1. Persistent HeaderBar (7 indicator dots in GNOME mode, 4 step pills in WM mode)
        header_steps = (
            GNOME_TOUR_STEPS
            if self._is_gnome_carousel
            else ("1. Welcome", "2. Overview", "3. Setup", "4. Software")
        )
        self.header_bar = HeaderBar(
            self.theme_manager, steps=header_steps, parent=central
        )
        self.header_bar.stepClicked.connect(self.go_to_step)
        self.header_bar.creditsRequested.connect(self.show_credits_dialog)
        self.header_bar.consoleToggleRequested.connect(self.toggle_console)
        root_layout.addWidget(self.header_bar)

        # 2. Optional RescueBanner if qt6ct contrast fallback triggered
        self.rescue_banner = RescueBanner(
            self.theme_manager.rescue_reason, parent=central
        )
        self.rescue_banner.setVisible(self.theme_manager.rescued_from_broken_qt6ct)
        self.theme_manager.qt6ctRescueTriggered.connect(self._on_rescue_triggered)
        root_layout.addWidget(self.rescue_banner)

        # 3. Horizontal Splitter with Grab Knob: Left = Main Content, Right = Dockable Console
        self.content_splitter = KnobSplitter(
            QtCore.Qt.Orientation.Horizontal, central
        )
        self.content_splitter.setObjectName("MainContentSplitter")
        self.content_splitter.setChildrenCollapsible(False)
        self.content_splitter.setHandleWidth(18)
        self.content_splitter.splitterMoved.connect(self._on_splitter_moved)

        self.carousel: AdwCarouselWidget | None = None
        self.stack: QtWidgets.QStackedWidget | None = None
        self.tour_slides: list[GnomeTourSlide] = []
        self.welcome_page: WelcomePage | None = None
        self.overview_page: OverviewPage | None = None

        self.setup_page = SetupPage(self.theme_manager, self.runner, parent=central)
        self.packages_page = PackagesPage(
            self.runner,
            parent=central,
            carousel_mode=self._is_gnome_carousel,
            on_install_requested=self._trigger_package_install,
        )
        self.packages_page.selectionCountChanged.connect(self._update_footer_buttons)
        self.packages_page.flatpak_scope_switch.toggled.connect(
            lambda checked: self.setup_page.refresh_flatpak_repo_status(
                system_wide=checked
            )
        )

        if self._is_gnome_carousel:
            self.carousel = AdwCarouselWidget(parent=self.content_splitter)
            self.carousel.setMinimumWidth(460)
            self.tour_slides = build_gnome_tour_slides(
                open_credits_callback=self.show_credits_dialog,
                parent=self.carousel,
            )
            for slide in self.tour_slides:
                self.carousel.add_slide(slide)
            self.carousel.add_slide(self.setup_page)
            self.carousel.add_slide(self.packages_page)

            self.carousel.scrollPositionChanged.connect(
                self.header_bar.set_scroll_position
            )
            self.carousel.currentIndexChanged.connect(
                lambda _idx: self._update_footer_buttons()
            )
            self.content_splitter.addWidget(self.carousel)
        else:
            self.stack = QtWidgets.QStackedWidget(self.content_splitter)
            self.stack.setMinimumWidth(460)
            self.welcome_page = WelcomePage(self.theme_manager, parent=self.stack)
            self.welcome_page.openCreditsRequested.connect(self.show_credits_dialog)
            self.overview_page = OverviewPage(parent=self.stack)

            self.stack.addWidget(self.welcome_page)   # index 0
            self.stack.addWidget(self.overview_page)  # index 1
            self.stack.addWidget(self.setup_page)     # index 2
            self.stack.addWidget(self.packages_page)  # index 3
            self.content_splitter.addWidget(self.stack)

        # 4. Right-Side Console Dock + Non-Modal Detachable ConsoleDialog
        self.console_side_dock = QtWidgets.QFrame(self.content_splitter)
        self.console_side_dock.setObjectName("ConsoleSideDock")
        self.console_side_dock.setMinimumWidth(260)
        self.console_side_dock.setMaximumWidth(520)
        self._side_dock_layout = QtWidgets.QVBoxLayout(self.console_side_dock)
        self._side_dock_layout.setContentsMargins(0, 0, 0, 0)
        self._side_dock_layout.setSpacing(0)

        self.console_panel = ConsolePanel(self.runner, parent=self.console_side_dock)
        self.console_panel.set_detached_mode(False)
        self.console_panel.set_vertical_fill_mode(True)
        self._side_dock_layout.addWidget(self.console_panel)
        # Backward-compatible alias for existing callers/tests
        self.terminal_drawer = self.console_panel

        self.console_side_dock.hide()
        self.content_splitter.addWidget(self.console_side_dock)
        self.content_splitter.setStretchFactor(0, 1)
        self.content_splitter.setStretchFactor(1, 0)
        root_layout.addWidget(self.content_splitter, stretch=1)

        self.console_dialog = ConsoleDialog(
            theme_manager=self.theme_manager,
            simulated_screen=self._simulated_screen,
            parent=self,
        )

        self.console_panel.detachRequested.connect(
            lambda: self.detach_console(user_initiated=True)
        )
        self.console_panel.dockRequested.connect(
            lambda: self.dock_console(user_initiated=True)
        )
        self.console_panel.closeRequested.connect(self.hide_console)
        self.console_panel.statusSummaryChanged.connect(self._on_console_status_changed)
        self.console_dialog.closedByUser.connect(self._on_console_dialog_closed)
        self.runner.queueStarted.connect(lambda _n: self.show_console())

        # 5. Bottom FooterBar (Visible in WM mode; hidden in GNOME Tour Carousel mode)
        self.footer_bar = QtWidgets.QFrame(central)
        self.footer_bar.setObjectName("FooterBar")
        self._footer_layout = QtWidgets.QHBoxLayout(self.footer_bar)
        self._footer_layout.setContentsMargins(20, 10, 20, 10)
        self._footer_layout.setSpacing(12)

        self.keybind_label = ElidingLabel("", self.footer_bar)
        self.keybind_label.setObjectName("KeybindHint")
        self._footer_layout.addWidget(self.keybind_label, stretch=1)

        self.back_btn = QtWidgets.QPushButton("Back", self.footer_bar)
        self.back_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.back_btn.clicked.connect(self.go_previous_step)
        self._footer_layout.addWidget(self.back_btn)

        self.primary_btn = QtWidgets.QPushButton("Next Step", self.footer_bar)
        self.primary_btn.setObjectName("PrimaryButton")
        self.primary_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.primary_btn.clicked.connect(self._on_primary_action)
        self._footer_layout.addWidget(self.primary_btn)

        self.footer_bar.setVisible(not self._is_gnome_carousel)
        root_layout.addWidget(self.footer_bar)

        # 6. Install global WASD + Arrow key NavigationFilter
        self.nav_filter = NavigationFilter(self, theme_manager=self.theme_manager)
        self.nav_filter.navigateLeft.connect(self.go_previous_step)
        self.nav_filter.navigateRight.connect(self.go_next_step)
        self.nav_filter.primaryActionRequested.connect(self._on_primary_action)
        self.nav_filter.backActionRequested.connect(self.go_previous_step)
        self.nav_filter.consoleToggleRequested.connect(self.toggle_console)

        app = QtWidgets.QApplication.instance()
        if app is not None:
            app.installEventFilter(self.nav_filter)

        self._update_footer_buttons()
        self._dispatch_responsive_states(force=True)
        # Sweep any orphaned AUR build directories left behind by a prior crash or power cut
        QtCore.QTimer.singleShot(250, cleanup_orphaned_aur_caches)

    def _update_window_title(self) -> None:
        env = self.theme_manager.env_info
        suffix = " [Dry Run]" if self.dry_run else ""
        self.setWindowTitle(
            f"StratOS Welcome — Maneki Neko ({env.edition_label}){suffix}"
        )

    def _on_rescue_triggered(self, reason: str) -> None:
        self.rescue_banner.label.setText(
            f"Theme safety fallback activated ({reason}) — switched to TokyoNight Dark."
        )
        self.rescue_banner.show()

    def step_count(self) -> int:
        if self.carousel is not None:
            return self.carousel.count()
        if self.stack is not None:
            return self.stack.count()
        return 0

    def current_step_index(self) -> int:
        if self.carousel is not None:
            return self.carousel.currentIndex()
        if self.stack is not None:
            return self.stack.currentIndex()
        return 0

    def go_to_step(self, index: int) -> None:
        total = self.step_count()
        if not (0 <= index < total):
            return
        if self.carousel is not None:
            self.carousel.scroll_to(index, animated=True)
        elif self.stack is not None:
            self.stack.setCurrentIndex(index)
            self.header_bar.set_active_step(index)
        self._update_footer_buttons()

    def go_next_step(self) -> None:
        idx = self.current_step_index()
        if idx < self.step_count() - 1:
            self.go_to_step(idx + 1)

    def go_previous_step(self) -> None:
        idx = self.current_step_index()
        if idx > 0:
            self.go_to_step(idx - 1)

    def _trigger_package_install(self) -> None:
        self.packages_page.install_selected(
            system_wide_flatpak=self.packages_page.install_flatpaks_system_wide
        )

    def _on_runner_queue_completed(self, _all_succeeded: bool) -> None:
        self.setup_page.refresh_default_apps()
        self.packages_page.refresh_flatpak_repo_status()
        self.setup_page.refresh_flatpak_repo_status(
            system_wide=self.packages_page.install_flatpaks_system_wide
        )

    def _on_primary_action(self) -> None:
        idx = self.current_step_index()
        if idx < self.step_count() - 1:
            self.go_next_step()
        else:
            self._trigger_package_install()

    def _update_footer_buttons(self, *_args: object) -> None:
        idx = self.current_step_index()
        total = self.step_count()
        self.back_btn.setEnabled(idx > 0)

        if idx < total - 1:
            self.primary_btn.setText("Next Step →")
            self.primary_btn.setEnabled(True)
        else:
            count = self.packages_page.selected_count()
            if count > 0:
                self.primary_btn.setText(f"Install Selected ({count})")
                self.primary_btn.setEnabled(True)
            else:
                self.primary_btn.setText("No Packages Selected")
                self.primary_btn.setEnabled(False)

    def show_credits_dialog(self) -> None:
        dlg = CreditsDialog(self)
        dlg.exec()

    # ------------------------------------------------------------------
    # Detachable Side Console Controller (Hidden <-> Docked <-> Detached)
    # ------------------------------------------------------------------
    @property
    def console_mode(self) -> ConsoleMode:
        return self._console_mode

    def _primary_content_widget(self) -> QtWidgets.QWidget | None:
        return self.carousel if self.carousel is not None else self.stack

    def _sync_console_header_pill(self) -> None:
        show_pill = (
            self._console_is_running
            or self.console_panel.has_output
            or self._console_mode != "hidden"
        )
        label = self._console_status_text or (
            "Console" if self._console_mode == "hidden" else "Console"
        )
        self.header_bar.set_console_status(
            label,
            running=self._console_is_running,
            visible=show_pill,
        )

    def _sync_console_dock_availability(self) -> None:
        can_dock = self.width() >= MANUAL_DOCK_MIN_WINDOW_WIDTH
        self.console_panel.set_dock_enabled(
            can_dock,
            reason=f"Widen window to at least {MANUAL_DOCK_MIN_WINDOW_WIDTH}px to dock the console on the side",
        )

    def _on_console_status_changed(self, summary: str, is_running: bool) -> None:
        self._console_status_text = summary
        self._console_is_running = is_running
        self._sync_console_header_pill()

    def _on_console_dialog_closed(self) -> None:
        if self._console_mode == "detached":
            self._console_mode = "hidden"
            self._sync_console_header_pill()

    def show_console(
        self, prefer_mode: Literal["docked", "detached"] | None = None
    ) -> None:
        """Open the Installation Console in docked side mode or detached dialog mode."""
        if self._console_mode == "detached" and self.console_dialog.isVisible():
            self.console_dialog.raise_()
            self.console_dialog.activateWindow()
            return
        if self._console_mode == "docked" and self.console_side_dock.isVisible():
            return

        if prefer_mode == "detached":
            target: Literal["docked", "detached"] = "detached"
        elif prefer_mode == "docked" and self.width() >= MANUAL_DOCK_MIN_WINDOW_WIDTH:
            target = "docked"
        elif self._user_prefers_detached or self.width() < AUTO_DOCK_MIN_WINDOW_WIDTH:
            target = "detached"
        else:
            target = "docked"

        if target == "detached":
            self.detach_console(user_initiated=False)
        else:
            self.dock_console(user_initiated=False)

    def detach_console(self, *, user_initiated: bool = False) -> None:
        """Reparent ConsolePanel into the non-modal floating ConsoleDialog."""
        if user_initiated:
            self._user_prefers_detached = True
        if self.console_side_dock.isVisible() and self.console_side_dock.width() >= 260:
            self._last_dock_width = self.console_side_dock.width()

        self._side_dock_layout.removeWidget(self.console_panel)
        self.console_side_dock.hide()

        self.console_dialog.attach_panel(self.console_panel)
        self.console_dialog.position_relative_to_parent(self)
        self.console_dialog.show()
        self.console_dialog.raise_()

        self._console_mode = "detached"
        self._sync_console_dock_availability()
        self._sync_console_header_pill()
        self._dispatch_responsive_states(force=True)

    def dock_console(self, *, user_initiated: bool = False) -> None:
        """Reparent ConsolePanel into the right-side QSplitter dock."""
        if self.width() < MANUAL_DOCK_MIN_WINDOW_WIDTH:
            self.detach_console(user_initiated=False)
            return

        if user_initiated:
            self._user_prefers_detached = False

        self.console_dialog.release_panel()
        self.console_dialog.hide()

        self.console_panel.setParent(self.console_side_dock)
        self.console_panel.set_detached_mode(False)
        self.console_panel.set_vertical_fill_mode(True)
        if self._side_dock_layout.indexOf(self.console_panel) < 0:
            self._side_dock_layout.addWidget(self.console_panel)
        self.console_panel.show()

        dock_w = min(
            max(260, self._last_dock_width),
            max(260, min(460, int(self.width() * 0.36))),
        )
        left_w = max(460, self.width() - dock_w)
        self.console_side_dock.show()
        self.content_splitter.setSizes([left_w, dock_w])

        self._console_mode = "docked"
        self._sync_console_dock_availability()
        self._sync_console_header_pill()
        self._dispatch_responsive_states(force=True)

    def hide_console(self) -> None:
        """Hide console (docked or detached) without interrupting running tasks."""
        if self.console_side_dock.isVisible() and self.console_side_dock.width() >= 260:
            self._last_dock_width = self.console_side_dock.width()
        self.console_side_dock.hide()
        self.console_dialog.hide()
        self._console_mode = "hidden"
        self._sync_console_header_pill()
        self._dispatch_responsive_states(force=True)

    def toggle_console(self) -> None:
        """Toggle visibility of the Installation Console (bound to Ctrl+J & HeaderBar)."""
        if self._console_mode == "hidden":
            self.show_console()
        else:
            self.hide_console()

    def _on_splitter_moved(self, _pos: int, _index: int) -> None:
        if self.console_side_dock.isVisible() and self.console_side_dock.width() >= 260:
            self._last_dock_width = self.console_side_dock.width()
        self._dispatch_responsive_states(force=False)

    # ------------------------------------------------------------------
    # Responsive Breakpoint Dispatch (Window-Level vs. Content-Pane-Level)
    # ------------------------------------------------------------------
    def _update_footer_hint(self, state: ResponsiveState) -> None:
        if state.is_expanded:
            hint = "WASD / Arrows: Navigate & Switch Source • Space: Toggle • Enter: Continue • Ctrl+T: Theme"
            suffix = " [DRY-RUN]" if self.dry_run else ""
        elif state.is_medium:
            hint = "WASD/Arrows: Nav • Space: Toggle • Enter: Next • Ctrl+T: Theme"
            suffix = " [DRY-RUN]" if self.dry_run else ""
        else:
            hint = "WASD • Space: Toggle • Enter • Ctrl+T: Theme"
            suffix = " [DRY-RUN]" if self.dry_run else ""
        self.keybind_label.setText(f"{hint}{suffix}")

    def _apply_window_state(self, state: ResponsiveState) -> None:
        self._last_window_state = state
        self.header_bar.set_responsive_state(state)

        f_horiz = 14 if state.is_compact else 20
        f_vert = 7 if state.is_short else 10
        self._footer_layout.setContentsMargins(f_horiz, f_vert, f_horiz, f_vert)
        self._footer_layout.setSpacing(8 if state.is_compact else 12)
        self._update_footer_hint(state)
        self._sync_console_dock_availability()

    def _apply_content_state(self, state: ResponsiveState) -> None:
        self._last_content_state = state
        if self.carousel is not None:
            self.carousel.set_responsive_state(state)
        for slide in self.tour_slides:
            slide.set_responsive_state(state)
        if self.welcome_page is not None:
            self.welcome_page.set_responsive_state(state)
        if self.overview_page is not None:
            self.overview_page.set_responsive_state(state)
        self.setup_page.set_responsive_state(state)
        self.packages_page.set_responsive_state(state)

    def _effective_content_width(self) -> int:
        if self.console_side_dock.isVisible():
            primary = self._primary_content_widget()
            if primary is not None and primary.width() > 0:
                return primary.width()
            dock_w = self.console_side_dock.width() or self._last_dock_width
            return max(460, self.width() - dock_w - self.content_splitter.handleWidth())
        return self.width()

    @staticmethod
    def _needs_state_update(
        prev: ResponsiveState | None, curr: ResponsiveState
    ) -> bool:
        return (
            prev is None
            or curr.width_tier != prev.width_tier
            or curr.height_tier != prev.height_tier
            or (curr.width < 860) != (prev.width < 860)
            or (curr.width < 700) != (prev.width < 700)
            or abs(curr.width - prev.width) >= 24
            or abs(curr.height - prev.height) >= 24
        )

    def _dispatch_responsive_states(self, *, force: bool = False) -> None:
        win_state = ResponsiveState.from_size(self.width(), self.height())
        if force or self._needs_state_update(self._last_window_state, win_state):
            self._apply_window_state(win_state)

        content_state = ResponsiveState.from_size(
            self._effective_content_width(), self.height()
        )
        if force or self._needs_state_update(self._last_content_state, content_state):
            self._apply_content_state(content_state)

    def showEvent(self, event: QtGui.QShowEvent | None) -> None:
        super().showEvent(event)
        if not self._initial_center_done:
            self._initial_center_done = True
            avail = resolve_target_available_geometry(
                simulated_screen=self._simulated_screen
            )
            center_window_on_screen(self, available_geometry=avail)

    def resizeEvent(self, event: QtGui.QResizeEvent | None) -> None:
        super().resizeEvent(event)
        # If window narrows below minimum dockable width while docked, cleanly detach to dialog
        if (
            self._console_mode == "docked"
            and self.width() < MANUAL_DOCK_MIN_WINDOW_WIDTH
        ):
            self.detach_console(user_initiated=False)
            return
        self._dispatch_responsive_states(force=False)

    def closeEvent(self, event: QtGui.QCloseEvent | None) -> None:
        if self.runner.is_running and event is not None:
            reply = QtWidgets.QMessageBox.question(
                self,
                "Installation in Progress",
                "An installation is currently running. Closing now will cancel "
                "remaining tasks and clean up temporary build files.\n\nQuit anyway?",
                QtWidgets.QMessageBox.StandardButton.Yes
                | QtWidgets.QMessageBox.StandardButton.No,
                QtWidgets.QMessageBox.StandardButton.No,
            )
            if reply != QtWidgets.QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self.runner.cancel()

        self.console_dialog.allow_close_for_shutdown()
        app = QtWidgets.QApplication.instance()
        if app is not None and hasattr(self, "nav_filter"):
            app.removeEventFilter(self.nav_filter)
        super().closeEvent(event)
