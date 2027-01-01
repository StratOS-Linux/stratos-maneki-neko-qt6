"""Responsive breakpoints and adaptive PyQt6 layout primitives.

Provides:
- `ResponsiveState`: Width (`compact` / `medium` / `expanded`) and height
  (`short` / `regular`) breakpoint snapshot with gutter and sizing helpers.
- `ElidingLabel`: Single-line `QLabel` that elides cleanly with `ElideRight`
  without pushing or overlapping sibling widgets.
- `ResponsivePixmapLabel`: Aspect-ratio-preserving image widget that scales
  dynamically to its container bounds without rigid `setFixedSize` clipping.
- `ContentClamp`: Libadwaita `AdwClamp` equivalent that lets content fill up to
  `max_width` and horizontally centers it on wide / maximized / tiled screens.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.paths import resolve_asset

WidthTier = Literal["compact", "medium", "expanded"]
HeightTier = Literal["short", "regular"]

COMPACT_WIDTH_THRESHOLD = 780
EXPANDED_WIDTH_THRESHOLD = 920
SHORT_HEIGHT_THRESHOLD = 580


@dataclass(frozen=True)
class ResponsiveState:
    """Snapshot of the active window dimensions and derived breakpoint tiers."""

    width: int
    height: int
    width_tier: WidthTier
    height_tier: HeightTier

    @classmethod
    def from_size(cls, width: int, height: int) -> ResponsiveState:
        w = max(0, int(width))
        h = max(0, int(height))

        if w < COMPACT_WIDTH_THRESHOLD:
            w_tier: WidthTier = "compact"
        elif w < EXPANDED_WIDTH_THRESHOLD:
            w_tier = "medium"
        else:
            w_tier = "expanded"

        h_tier: HeightTier = "short" if h < SHORT_HEIGHT_THRESHOLD else "regular"
        return cls(width=w, height=h, width_tier=w_tier, height_tier=h_tier)

    @property
    def is_compact(self) -> bool:
        return self.width_tier == "compact"

    @property
    def is_medium(self) -> bool:
        return self.width_tier == "medium"

    @property
    def is_expanded(self) -> bool:
        return self.width_tier == "expanded"

    @property
    def is_short(self) -> bool:
        return self.height_tier == "short"

    def gutter(self, is_gnome: bool) -> int:
        """Horizontal page margin adapted for edition and width tier."""
        if is_gnome:
            if self.width_tier == "compact":
                return 54
            if self.width_tier == "medium":
                return 64
            return 78
        if self.width_tier == "compact":
            return 16
        if self.width_tier == "medium":
            return 24
        return 32

    @property
    def carousel_nav_size(self) -> int:
        """Diameter of floating '<' / '>' carousel buttons."""
        if self.width_tier == "compact":
            return 34
        if self.width_tier == "medium":
            return 36
        return 40

    @property
    def carousel_nav_offset(self) -> int:
        """Horizontal inset of floating '<' / '>' carousel buttons from edge."""
        if self.width_tier == "compact":
            return 10
        if self.width_tier == "medium":
            return 14
        return 22

    @staticmethod
    def content_max_width(is_gnome: bool) -> int:
        """Maximum comfortable centered reading width (`ContentClamp`)."""
        return 980 if is_gnome else 1040

    @property
    def terminal_log_height(self) -> int:
        """Proportional height for the embedded TerminalDrawer log area."""
        return max(100, min(170, int(self.height * 0.24)))

    @property
    def vertical_margin(self) -> int:
        return 12 if self.height_tier == "short" else 18


class ElidingLabel(QtWidgets.QLabel):
    """Single-line label that elides text instead of pushing or overlapping siblings."""

    def __init__(
        self,
        text: str = "",
        parent: QtWidgets.QWidget | None = None,
        elide_mode: QtCore.Qt.TextElideMode = QtCore.Qt.TextElideMode.ElideRight,
    ) -> None:
        super().__init__(parent)
        self._full_text: str = text
        self._elide_mode: QtCore.Qt.TextElideMode = elide_mode
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Ignored,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        super().setText(text)

    def setText(self, text: str | None) -> None:
        self._full_text = text or ""
        super().setText(self._full_text)
        self.updateGeometry()
        self.update()

    def text(self) -> str:
        return self._full_text

    def setElideMode(self, mode: QtCore.Qt.TextElideMode) -> None:
        self._elide_mode = mode
        self.update()

    def minimumSizeHint(self) -> QtCore.QSize:
        fm = QtGui.QFontMetrics(self.font())
        m = self.contentsMargins()
        return QtCore.QSize(0, fm.height() + m.top() + m.bottom() + 2)

    def sizeHint(self) -> QtCore.QSize:
        fm = QtGui.QFontMetrics(self.font())
        m = self.contentsMargins()
        return QtCore.QSize(
            fm.horizontalAdvance(self._full_text) + m.left() + m.right() + 4,
            fm.height() + m.top() + m.bottom() + 2,
        )

    def paintEvent(self, _event: QtGui.QPaintEvent | None) -> None:
        painter = QtGui.QPainter(self)
        opt = QtWidgets.QStyleOption()
        opt.initFrom(self)
        style = self.style()
        if style is not None:
            style.drawPrimitive(
                QtWidgets.QStyle.PrimitiveElement.PE_Widget, opt, painter, self
            )

        rect = self.contentsRect()
        fm = QtGui.QFontMetrics(self.font())
        elided = fm.elidedText(self._full_text, self._elide_mode, max(0, rect.width()))
        if elided != self._full_text:
            self.setToolTip(self._full_text)
        elif self.toolTip() == self._full_text:
            self.setToolTip("")

        painter.setFont(self.font())
        painter.setPen(self.palette().color(self.foregroundRole()))
        alignment = self.alignment()
        if not (alignment & QtCore.Qt.AlignmentFlag.AlignVertical_Mask):
            alignment |= QtCore.Qt.AlignmentFlag.AlignVCenter
        painter.drawText(rect, int(alignment), elided)
        painter.end()


class ResponsivePixmapLabel(QtWidgets.QLabel):
    """Aspect-ratio-preserving image label that scales cleanly inside flexible layouts."""

    def __init__(
        self,
        max_size: tuple[int, int] = (420, 240),
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._source_pixmap: QtGui.QPixmap = QtGui.QPixmap()
        self._max_size = QtCore.QSize(max(1, max_size[0]), max(1, max_size[1]))
        self._fallback_text: str = ""
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.setMinimumSize(1, 1)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )

    def set_max_size(self, width: int, height: int) -> None:
        new_size = QtCore.QSize(max(1, int(width)), max(1, int(height)))
        if new_size != self._max_size:
            self._max_size = new_size
            self.updateGeometry()
            self._render_scaled()

    def max_size(self) -> QtCore.QSize:
        return QtCore.QSize(self._max_size)

    def set_source_pixmap(self, pixmap: QtGui.QPixmap) -> None:
        self._source_pixmap = pixmap
        self._fallback_text = ""
        self.updateGeometry()
        self._render_scaled()

    def set_image_path(self, image_path: str | Path, fallback_text: str = "") -> bool:
        resolved = resolve_asset(str(image_path))
        candidate = resolved if resolved.is_file() else Path(image_path)
        if candidate.is_file():
            pix = QtGui.QPixmap(str(candidate))
            if not pix.isNull():
                self.set_source_pixmap(pix)
                return True
        self._source_pixmap = QtGui.QPixmap()
        self._fallback_text = fallback_text
        super().setPixmap(QtGui.QPixmap())
        super().setText(fallback_text)
        self.updateGeometry()
        return False

    def _target_display_size(self, avail_w: int, avail_h: int) -> QtCore.QSize:
        bound_w = min(max(1, avail_w), self._max_size.width())
        bound_h = min(max(1, avail_h), self._max_size.height())
        if self._source_pixmap.isNull():
            return QtCore.QSize(bound_w, bound_h)
        return self._source_pixmap.size().scaled(
            bound_w, bound_h, QtCore.Qt.AspectRatioMode.KeepAspectRatio
        )

    def sizeHint(self) -> QtCore.QSize:
        if self._source_pixmap.isNull():
            if self._fallback_text:
                return super().sizeHint()
            return QtCore.QSize(self._max_size)
        return self._source_pixmap.size().scaled(
            self._max_size, QtCore.Qt.AspectRatioMode.KeepAspectRatio
        )

    def hasHeightForWidth(self) -> bool:
        return not self._source_pixmap.isNull()

    def heightForWidth(self, width: int) -> int:
        if self._source_pixmap.isNull() or width <= 0:
            return self.sizeHint().height()
        return self._target_display_size(width, self._max_size.height()).height()

    def resizeEvent(self, event: QtGui.QResizeEvent | None) -> None:
        super().resizeEvent(event)
        self._render_scaled()

    def showEvent(self, event: QtGui.QShowEvent | None) -> None:
        super().showEvent(event)
        self._render_scaled()

    def _render_scaled(self) -> None:
        if self._source_pixmap.isNull():
            return
        rect = self.contentsRect()
        avail_w = rect.width() if rect.width() > 1 else self._max_size.width()
        avail_h = rect.height() if rect.height() > 1 else self._max_size.height()
        target = self._target_display_size(avail_w, avail_h)
        if target.width() <= 0 or target.height() <= 0:
            return

        dpr = max(1.0, float(self.devicePixelRatioF()))
        scaled = self._source_pixmap.scaled(
            max(1, round(target.width() * dpr)),
            max(1, round(target.height() * dpr)),
            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        scaled.setDevicePixelRatio(dpr)
        super().setPixmap(scaled)


class _ClampLayout(QtWidgets.QLayout):
    """Single-child layout implementing Libadwaita AdwClamp centering & heightForWidth."""

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        max_width: int = 980,
    ) -> None:
        super().__init__(parent)
        self._item: QtWidgets.QLayoutItem | None = None
        self._max_width: int = max(1, int(max_width))
        self.setContentsMargins(0, 0, 0, 0)

    def maxWidth(self) -> int:
        return self._max_width

    def setMaxWidth(self, max_width: int) -> None:
        new_max = max(1, int(max_width))
        if new_max != self._max_width:
            self._max_width = new_max
            self.invalidate()

    def addItem(self, item: QtWidgets.QLayoutItem | None) -> None:
        if item is not None:
            self._item = item

    def count(self) -> int:
        return 1 if self._item is not None else 0

    def itemAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        if index == 0:
            return self._item
        return None

    def takeAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        if index == 0 and self._item is not None:
            item = self._item
            self._item = None
            return item
        return None

    def hasHeightForWidth(self) -> bool:
        return self._item is not None and self._item.hasHeightForWidth()

    def heightForWidth(self, width: int) -> int:
        if self._item is None:
            return 0
        m = self.contentsMargins()
        avail_w = max(0, width - m.left() - m.right())
        child_w = min(avail_w, self._max_width)
        if self._item.hasHeightForWidth():
            child_h = self._item.heightForWidth(child_w)
        else:
            child_h = self._item.sizeHint().height()
        return child_h + m.top() + m.bottom()

    def sizeHint(self) -> QtCore.QSize:
        m = self.contentsMargins()
        if self._item is None:
            return QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        hint = self._item.sizeHint()
        return QtCore.QSize(
            min(hint.width(), self._max_width) + m.left() + m.right(),
            hint.height() + m.top() + m.bottom(),
        )

    def minimumSize(self) -> QtCore.QSize:
        m = self.contentsMargins()
        if self._item is None:
            return QtCore.QSize(m.left() + m.right(), m.top() + m.bottom())
        ms = self._item.minimumSize()
        return QtCore.QSize(
            min(ms.width(), self._max_width) + m.left() + m.right(),
            ms.height() + m.top() + m.bottom(),
        )

    def setGeometry(self, rect: QtCore.QRect) -> None:
        super().setGeometry(rect)
        if self._item is None:
            return
        m = self.contentsMargins()
        avail = rect.adjusted(m.left(), m.top(), -m.right(), -m.bottom())
        if avail.width() <= 0 or avail.height() <= 0:
            return
        child_w = min(avail.width(), self._max_width)
        child_x = avail.x() + (avail.width() - child_w) // 2
        self._item.setGeometry(
            QtCore.QRect(child_x, avail.y(), child_w, avail.height())
        )


class ContentClamp(QtWidgets.QWidget):
    """Libadwaita AdwClamp equivalent for PyQt6.

    Allows its child widget to expand to 100% width when narrower than `max_width`,
    and horizontally centers it at `max_width` when the parent grows wider (e.g.
    maximized or full-screen tiled on 1080p/1440p/ultrawide displays).
    """

    def __init__(
        self,
        child: QtWidgets.QWidget | None = None,
        max_width: int = 980,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ContentClamp")
        self._clamp_layout = _ClampLayout(self, max_width=max_width)
        self._child: QtWidgets.QWidget | None = None
        if child is not None:
            self.set_child(child)

    def set_child(self, child: QtWidgets.QWidget) -> None:
        old = self._clamp_layout.takeAt(0)
        if old is not None and old.widget() is not None:
            old.widget().setParent(None)
        child.setParent(self)
        self._child = child
        self._clamp_layout.addWidget(child)

    def child_widget(self) -> QtWidgets.QWidget | None:
        return self._child

    def max_width(self) -> int:
        return self._clamp_layout.maxWidth()

    def set_max_width(self, max_width: int) -> None:
        self._clamp_layout.setMaxWidth(max_width)

    def set_horizontal_margins(self, left: int, top: int, right: int, bottom: int) -> None:
        self._clamp_layout.setContentsMargins(left, top, right, bottom)
