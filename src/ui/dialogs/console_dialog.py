"""Non-modal detached Installation Console dialog inheriting app QPalette, QSS, and typography."""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.paths import resolve_asset
from src.core.theme_manager import ThemeManager
from src.core.window_geometry import resolve_target_available_geometry
from src.ui.components.terminal_drawer import ConsolePanel


class ConsoleDialog(QtWidgets.QDialog):
    """Floating non-modal dialog that hosts `ConsolePanel` when detached from `MainWindow`.

    Inherits the active `QApplication` palette, structural QSS (`layout_gnome.qss` or
    `layout_wm.qss`), and edition typography automatically, and re-polishes live whenever
    `ThemeManager` switches themes or fonts. Closing the dialog hides it safely without
    destroying `ConsolePanel` or cancelling active background tasks.
    """

    closedByUser = QtCore.pyqtSignal()

    def __init__(
        self,
        theme_manager: ThemeManager | None = None,
        simulated_screen: QtCore.QSize | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ConsoleDialog")
        self.setWindowTitle("Installation Console — StratOS Maneki Neko")
        self.setModal(False)
        self.setMinimumSize(360, 280)

        self._theme_manager = theme_manager
        self._simulated_screen = simulated_screen
        self._panel: ConsolePanel | None = None
        self._positioned_once: bool = False
        self._allow_destroy: bool = False

        icon_path = resolve_asset("images:maneki_neko.png")
        if icon_path.is_file():
            self.setWindowIcon(QtGui.QIcon(str(icon_path)))

        self._layout = QtWidgets.QVBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(0)

        if self._theme_manager is not None:
            self._theme_manager.themeChanged.connect(self.repolish_theme)
            self._theme_manager.fontChanged.connect(self.repolish_theme)

    def panel(self) -> ConsolePanel | None:
        return self._panel

    def attach_panel(self, panel: ConsolePanel) -> None:
        """Reparent `panel` into this dialog with vertical-fill log sizing."""
        if self._panel is panel:
            panel.set_detached_mode(True)
            panel.set_vertical_fill_mode(True)
            panel.show()
            return

        self.release_panel()
        panel.setParent(self)
        panel.set_detached_mode(True)
        panel.set_vertical_fill_mode(True)
        self._layout.addWidget(panel)
        self._panel = panel
        panel.show()
        self.repolish_theme()

    def release_panel(self) -> ConsolePanel | None:
        """Detach and return the hosted `ConsolePanel` without deleting it."""
        panel = self._panel
        if panel is not None:
            self._layout.removeWidget(panel)
            self._panel = None
        return panel

    def position_relative_to_parent(
        self,
        parent_window: QtWidgets.QWidget | None = None,
        *,
        force: bool = False,
    ) -> QtCore.QRect:
        """Size proportionally to the screen and place beside `parent_window` on X11."""
        avail = resolve_target_available_geometry(
            simulated_screen=self._simulated_screen
        )
        max_w = max(360, min(560, avail.width() - 48))
        max_h = max(280, min(520, avail.height() - 72))
        w = max(min(420, max_w), min(round(avail.width() * 0.42), max_w))
        h = max(min(340, max_h), min(round(avail.height() * 0.56), max_h))

        if not self._positioned_once or force:
            self.resize(w, h)
            self._positioned_once = True

        target = QtCore.QRect(
            avail.x() + max(0, (avail.width() - w) // 2),
            avail.y() + max(0, (avail.height() - h) // 2),
            w,
            h,
        )

        anchor = parent_window or self.parentWidget()
        platform = (QtGui.QGuiApplication.platformName() or "").lower()
        if "wayland" not in platform:
            if anchor is not None and anchor.isVisible():
                p_geo = anchor.frameGeometry()
                gap = 12
                # Prefer right side of parent, then left side, else centered in availableGeometry
                if p_geo.right() + gap + w <= avail.right():
                    x = p_geo.right() + gap
                    y = max(avail.y(), min(p_geo.y(), avail.bottom() - h + 1))
                    target.moveTopLeft(QtCore.QPoint(x, y))
                elif p_geo.left() - gap - w >= avail.left():
                    x = p_geo.left() - gap - w
                    y = max(avail.y(), min(p_geo.y(), avail.bottom() - h + 1))
                    target.moveTopLeft(QtCore.QPoint(x, y))
            self.move(target.topLeft())

        return target

    def repolish_theme(self, *_args: object) -> None:
        """Refresh palette & stylesheet rendering when ThemeManager switches themes/fonts."""
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()
        if self._panel is not None:
            self._panel.repolish_theme()

    def allow_close_for_shutdown(self) -> None:
        """Allow the dialog to close permanently when MainWindow is shutting down."""
        self._allow_destroy = True
        self.close()

    def reject(self) -> None:
        """Treat Escape key as a safe hide so hosted ConsolePanel & running tasks survive."""
        if self._allow_destroy:
            super().reject()
            return
        self.hide()
        self.closedByUser.emit()

    def closeEvent(self, event: QtGui.QCloseEvent | None) -> None:
        if self._allow_destroy:
            super().closeEvent(event)
            return
        if event is not None:
            event.ignore()
        self.hide()
        self.closedByUser.emit()
