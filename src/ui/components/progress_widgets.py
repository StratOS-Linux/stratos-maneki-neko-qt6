"""Animated palette-aware progress bar and per-app task progress checklist widgets."""

from __future__ import annotations

import math
from typing import Sequence

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.runner import TaskItemSpec
from src.ui.responsive import ElidingLabel

SOURCE_BADGE_LABELS: dict[str, str] = {
    "pacman": "Pacman",
    "flatpak": "Flatpak",
    "aur": "AUR",
    "script": "Script",
    "system": "System",
}


def _lerp_color(c1: QtGui.QColor, c2: QtGui.QColor, t: float) -> QtGui.QColor:
    t = max(0.0, min(1.0, float(t)))
    return QtGui.QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


class AnimatedProgressBar(QtWidgets.QWidget):
    """Custom QPainter progress bar supporting indeterminate loop sweep & determinate shimmer.

    - Indeterminate mode (`indeterminate=True` while `active=True`): smoothly sweeps a
      glowing accent pill continuously across the track (ideal for AUR builds, `git clone`,
      `makepkg`, and unknown-duration setup commands).
    - Determinate mode (`0 < value <= maximum`): eases smoothly to `value / maximum` and
      overlays a subtle travelling shimmer pulse while `active=True` and `< 100%` so the
      bar never looks frozen between apps.
    - Stops its 30 FPS animation timer automatically whenever idle or hidden (0% idle CPU).
    """

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("ConsoleProgressBar")
        self.setFixedHeight(10)
        self.setMinimumWidth(90)
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )

        self._minimum: int = 0
        self._maximum: int = 100
        self._value: int = 0
        self._display_fraction: float = 0.0
        self._indeterminate: bool = False
        self._active: bool = False
        self._has_error: bool = False
        self._phase: float = 0.0  # 0.0 .. 1.0 continuous loop phase

        self._timer = QtCore.QTimer(self)
        self._timer.setInterval(33)  # ~30 FPS
        self._timer.timeout.connect(self._on_tick)

    def minimum(self) -> int:
        return self._minimum

    def maximum(self) -> int:
        return self._maximum

    def value(self) -> int:
        return self._value

    def is_indeterminate(self) -> bool:
        return self._indeterminate

    def is_animating(self) -> bool:
        return self._timer.isActive()

    def setRange(self, minimum: int, maximum: int) -> None:
        self._minimum = int(minimum)
        self._maximum = int(maximum)
        if self._minimum == 0 and self._maximum == 0:
            self._indeterminate = True
        else:
            self._value = max(self._minimum, min(self._maximum, self._value))
        self._sync_timer()
        self.update()

    def setValue(self, value: int) -> None:
        if self._maximum > self._minimum:
            self._value = max(self._minimum, min(self._maximum, int(value)))
            if not self._active:
                self._display_fraction = self._target_fraction()
        else:
            self._value = int(value)
        self._sync_timer()
        self.update()

    def set_indeterminate(self, indeterminate: bool) -> None:
        self._indeterminate = bool(indeterminate)
        self._sync_timer()
        self.update()

    def set_active(self, active: bool) -> None:
        self._active = bool(active)
        if not self._active:
            self._indeterminate = False
            self._display_fraction = self._target_fraction()
        self._sync_timer()
        self.update()

    def set_error(self, has_error: bool) -> None:
        self._has_error = bool(has_error)
        self.update()

    def reset(self) -> None:
        self._minimum = 0
        self._maximum = 100
        self._value = 0
        self._display_fraction = 0.0
        self._indeterminate = False
        self._active = False
        self._has_error = False
        self._phase = 0.0
        self._sync_timer()
        self.update()

    def _target_fraction(self) -> float:
        span = self._maximum - self._minimum
        if span <= 0:
            return 0.0
        return max(0.0, min(1.0, (self._value - self._minimum) / float(span)))

    def _should_animate(self) -> bool:
        if not self.isVisible():
            return False
        if self._active:
            return True
        return abs(self._display_fraction - self._target_fraction()) > 0.004

    def _sync_timer(self) -> None:
        if self._should_animate():
            if not self._timer.isActive():
                self._timer.start()
        elif self._timer.isActive():
            self._timer.stop()

    def showEvent(self, event: QtGui.QShowEvent | None) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event: QtGui.QHideEvent | None) -> None:
        super().hideEvent(event)
        if self._timer.isActive():
            self._timer.stop()

    def _on_tick(self) -> None:
        # Advance continuous loop (~1.3s cycle)
        self._phase = (self._phase + 0.025) % 1.0

        target = self._target_fraction()
        diff = target - self._display_fraction
        if abs(diff) > 0.004:
            self._display_fraction += diff * 0.22
        else:
            self._display_fraction = target

        self._sync_timer()
        self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent | None) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        pal = self.palette()
        rect = QtCore.QRectF(self.rect()).adjusted(0.6, 0.6, -0.6, -0.6)
        radius = rect.height() / 2.0

        track_bg = pal.color(QtGui.QPalette.ColorRole.Window)
        border_col = pal.color(QtGui.QPalette.ColorRole.Mid)
        accent = (
            QtGui.QColor("#f7768e")
            if self._has_error and not self._active
            else pal.color(QtGui.QPalette.ColorRole.Highlight)
        )
        bright = pal.color(QtGui.QPalette.ColorRole.BrightText)

        # Draw track
        painter.setPen(QtGui.QPen(border_col, 1.0))
        painter.setBrush(QtGui.QBrush(track_bg))
        painter.drawRoundedRect(rect, radius, radius)

        inner = rect.adjusted(1.0, 1.0, -1.0, -1.0)
        if inner.width() <= 2.0 or inner.height() <= 1.0:
            painter.end()
            return

        clip_path = QtGui.QPainterPath()
        clip_path.addRoundedRect(inner, inner.height() / 2.0, inner.height() / 2.0)
        painter.setClipPath(clip_path)

        if self._indeterminate and self._active:
            # Smooth looping accent sweep across the full track
            pill_w = max(28.0, inner.width() * 0.34)
            # Ease phase slightly for fluid acceleration/deceleration
            eased = 0.5 - 0.5 * math.cos(self._phase * math.pi)
            # Sweep smoothly from off-left (-pill_w) to off-right (inner.width())
            travel = inner.width() + pill_w
            x = inner.left() - pill_w + (self._phase * 0.7 + eased * 0.3) * travel

            grad = QtGui.QLinearGradient(x, 0.0, x + pill_w, 0.0)
            edge_col = QtGui.QColor(accent)
            edge_col.setAlpha(45)
            mid_col = _lerp_color(accent, bright, 0.20)
            grad.setColorAt(0.0, edge_col)
            grad.setColorAt(0.35, accent)
            grad.setColorAt(0.5, mid_col)
            grad.setColorAt(0.65, accent)
            grad.setColorAt(1.0, edge_col)

            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QBrush(grad))
            painter.drawRoundedRect(
                QtCore.QRectF(x, inner.top(), pill_w, inner.height()),
                inner.height() / 2.0,
                inner.height() / 2.0,
            )
        else:
            frac = self._display_fraction
            fill_w = inner.width() * frac
            if fill_w > 0.5:
                fill_rect = QtCore.QRectF(
                    inner.left(), inner.top(), fill_w, inner.height()
                )
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(QtGui.QBrush(accent))
                painter.drawRoundedRect(
                    fill_rect, inner.height() / 2.0, inner.height() / 2.0
                )

                # Overlay a travelling shimmer while still actively installing remaining apps
                if self._active and frac < 0.995:
                    shimmer_w = max(24.0, inner.width() * 0.24)
                    sx = inner.left() - shimmer_w + self._phase * (fill_w + shimmer_w)
                    s_grad = QtGui.QLinearGradient(sx, 0.0, sx + shimmer_w, 0.0)
                    transparent = QtGui.QColor(bright)
                    transparent.setAlpha(0)
                    glow = QtGui.QColor(bright)
                    glow.setAlpha(95)
                    s_grad.setColorAt(0.0, transparent)
                    s_grad.setColorAt(0.5, glow)
                    s_grad.setColorAt(1.0, transparent)
                    painter.setBrush(QtGui.QBrush(s_grad))
                    painter.drawRect(fill_rect)

        painter.end()


class StatusSpinner(QtWidgets.QWidget):
    """16x16 palette-aware status icon: hollow dot, rotating spinner, check, cross, or skip."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFixedSize(16, 16)
        self._state: str = "queued"
        self._angle: float = 0.0

    def state(self) -> str:
        return self._state

    def set_state(self, state: str) -> None:
        if state != self._state:
            self._state = state
            self.update()

    def set_angle(self, angle_deg: float) -> None:
        self._angle = angle_deg % 360.0
        if self._state == "running":
            self.update()

    def paintEvent(self, _event: QtGui.QPaintEvent | None) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        pal = self.palette()
        rect = QtCore.QRectF(2.0, 2.0, 12.0, 12.0)
        highlight = pal.color(QtGui.QPalette.ColorRole.Highlight)
        hi_fg = pal.color(QtGui.QPalette.ColorRole.HighlightedText)
        mid = pal.color(QtGui.QPalette.ColorRole.Mid)
        muted = pal.color(QtGui.QPalette.ColorRole.PlaceholderText)

        if self._state == "running":
            # Subtle background ring + crisp rotating 260-degree arc
            bg_ring = QtGui.QColor(mid)
            bg_ring.setAlpha(110)
            painter.setPen(QtGui.QPen(bg_ring, 2.0))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect)

            arc_pen = QtGui.QPen(
                highlight, 2.1, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap
            )
            painter.setPen(arc_pen)
            # Qt drawArc uses 1/16th of a degree, counterclockwise
            start_16 = int(-self._angle * 16)
            span_16 = int(-250 * 16)
            painter.drawArc(rect, start_16, span_16)
        elif self._state == "done":
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QBrush(highlight))
            painter.drawEllipse(rect)

            check_pen = QtGui.QPen(
                hi_fg,
                1.9,
                QtCore.Qt.PenStyle.SolidLine,
                QtCore.Qt.PenCapStyle.RoundCap,
                QtCore.Qt.PenJoinStyle.RoundJoin,
            )
            painter.setPen(check_pen)
            path = QtGui.QPainterPath()
            path.moveTo(5.2, 8.2)
            path.lineTo(7.1, 10.1)
            path.lineTo(10.9, 6.0)
            painter.drawPath(path)
        elif self._state == "failed":
            err_bg = QtGui.QColor("#f7768e")
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            painter.setBrush(QtGui.QBrush(err_bg))
            painter.drawEllipse(rect)

            cross_pen = QtGui.QPen(
                QtGui.QColor("#1a1b26"),
                1.9,
                QtCore.Qt.PenStyle.SolidLine,
                QtCore.Qt.PenCapStyle.RoundCap,
            )
            painter.setPen(cross_pen)
            painter.drawLine(QtCore.QPointF(5.5, 5.5), QtCore.QPointF(10.5, 10.5))
            painter.drawLine(QtCore.QPointF(10.5, 5.5), QtCore.QPointF(5.5, 10.5))
        elif self._state == "skipped":
            painter.setPen(QtGui.QPen(muted, 1.8, QtCore.Qt.PenStyle.SolidLine, QtCore.Qt.PenCapStyle.RoundCap))
            painter.drawLine(QtCore.QPointF(4.5, 8.0), QtCore.QPointF(11.5, 8.0))
        else:
            # Queued hollow dot
            painter.setPen(QtGui.QPen(mid, 1.6))
            painter.setBrush(QtCore.Qt.BrushStyle.NoBrush)
            painter.drawEllipse(rect.adjusted(1.5, 1.5, -1.5, -1.5))

        painter.end()


class TaskProgressRow(QtWidgets.QFrame):
    """Compact single-line per-app progress row inside `TaskProgressList`."""

    def __init__(
        self,
        spec: TaskItemSpec,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("TaskProgressRow")
        self.spec = spec
        self._state: str = "queued"
        self._phase: str = "queued"
        self._percent: int | None = None

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(8, 5, 8, 5)
        layout.setSpacing(8)

        self.spinner = StatusSpinner(self)
        layout.addWidget(self.spinner)

        self.name_label = ElidingLabel(spec.display_name, self)
        self.name_label.setObjectName("RowTitle")
        layout.addWidget(self.name_label, stretch=1)

        badge_text = SOURCE_BADGE_LABELS.get(spec.source, spec.source.capitalize())
        self.source_badge = QtWidgets.QLabel(badge_text, self)
        self.source_badge.setObjectName("SourceMicroBadge")
        self.source_badge.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        layout.addWidget(self.source_badge)

        self.detail_label = QtWidgets.QLabel("Queued", self)
        self.detail_label.setObjectName("RowSubtitle")
        self.detail_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        layout.addWidget(self.detail_label)

    @property
    def state(self) -> str:
        return self._state

    @property
    def phase(self) -> str:
        return self._phase

    @property
    def percent(self) -> int | None:
        return self._percent

    def update_progress(
        self,
        *,
        state: str | None = None,
        phase: str | None = None,
        detail: str | None = None,
        percent: int | None = None,
    ) -> None:
        if state:
            self._state = state
            self.spinner.set_state(state)
        if phase:
            self._phase = phase
        self._percent = percent

        if detail:
            self.detail_label.setText(detail)
        elif percent is not None and self._state == "running":
            self.detail_label.setText(f"{percent}%")
        elif self._state == "done":
            self.detail_label.setText("Installed" if self.spec.source != "system" else "Done")
        elif self._state == "failed":
            self.detail_label.setText("Failed")
        elif self._state == "skipped":
            self.detail_label.setText("Skipped")
        elif self._state == "running":
            self.detail_label.setText("Running...")


class TaskProgressList(QtWidgets.QScrollArea):
    """Scrollable per-app / per-task progress checklist with a shared 30 FPS spinner timer."""

    def __init__(self, parent: QtWidgets.QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("TaskProgressList")
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)

        self._container = QtWidgets.QWidget(self)
        self._container.setObjectName("ScrollContents")
        self._layout = QtWidgets.QVBoxLayout(self._container)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(4)
        self._layout.addStretch(1)
        self.setWidget(self._container)

        self._rows_by_target: dict[str, TaskProgressRow] = {}
        self._ordered_rows: list[TaskProgressRow] = []
        self._angle: float = 0.0

        self._spinner_timer = QtCore.QTimer(self)
        self._spinner_timer.setInterval(33)
        self._spinner_timer.timeout.connect(self._tick_spinners)

        self.hide()

    def is_animating(self) -> bool:
        return self._spinner_timer.isActive()

    def row_for_target(self, target: str) -> TaskProgressRow | None:
        return self._rows_by_target.get(target)

    def rows(self) -> list[TaskProgressRow]:
        return list(self._ordered_rows)

    def clear_items(self) -> None:
        self._spinner_timer.stop()
        for row in self._ordered_rows:
            self._layout.removeWidget(row)
            row.deleteLater()
        self._ordered_rows.clear()
        self._rows_by_target.clear()
        self.hide()

    def set_items(self, items: Sequence[TaskItemSpec]) -> None:
        self.clear_items()
        if not items:
            return
        for spec in items:
            if spec.target in self._rows_by_target:
                continue
            row = TaskProgressRow(spec, parent=self._container)
            # Insert before trailing stretch
            self._layout.insertWidget(self._layout.count() - 1, row)
            self._rows_by_target[spec.target] = row
            self._ordered_rows.append(row)

        # Compact dynamic height: fit up to 4 rows without scrolling, cap at 148px for 5+ rows
        row_h = 32
        desired_h = min(148, len(self._ordered_rows) * row_h + max(0, len(self._ordered_rows) - 1) * 4 + 4)
        self.setMinimumHeight(min(36, desired_h))
        self.setMaximumHeight(desired_h)
        self.show()
        self._sync_timer()

    def update_item(self, event: dict) -> TaskProgressRow | None:
        target = str(event.get("target", "")).strip()
        if not target:
            return None
        row = self._rows_by_target.get(target)
        if row is None:
            # Lazily add unexpected dynamic target if emitted
            spec = TaskItemSpec(
                target=target,
                display_name=target,
                source=str(event.get("source") or "system"),
            )
            row = TaskProgressRow(spec, parent=self._container)
            self._layout.insertWidget(self._layout.count() - 1, row)
            self._rows_by_target[target] = row
            self._ordered_rows.append(row)
            row_h = 32
            desired_h = min(148, len(self._ordered_rows) * row_h + max(0, len(self._ordered_rows) - 1) * 4 + 4)
            self.setMaximumHeight(desired_h)
            self.show()

        raw_pct = event.get("percent")
        pct = int(raw_pct) if isinstance(raw_pct, (int, float)) else None
        row.update_progress(
            state=str(event.get("state") or "") or None,
            phase=str(event.get("phase") or "") or None,
            detail=str(event.get("detail") or "") or None,
            percent=pct,
        )
        if row.state == "running":
            self.ensureWidgetVisible(row, 0, 8)
        self._sync_timer()
        return row

    def counts(self) -> tuple[int, int, int, int]:
        """Return `(done_count, failed_count, running_count, total_count)`."""
        done = sum(1 for r in self._ordered_rows if r.state == "done")
        failed = sum(1 for r in self._ordered_rows if r.state in ("failed", "skipped"))
        running = sum(1 for r in self._ordered_rows if r.state == "running")
        return (done, failed, running, len(self._ordered_rows))

    def _has_running(self) -> bool:
        return any(r.state == "running" for r in self._ordered_rows)

    def _sync_timer(self) -> None:
        if self.isVisible() and self._has_running():
            if not self._spinner_timer.isActive():
                self._spinner_timer.start()
        elif self._spinner_timer.isActive():
            self._spinner_timer.stop()

    def _tick_spinners(self) -> None:
        self._angle = (self._angle + 10.0) % 360.0
        for row in self._ordered_rows:
            if row.state == "running":
                row.spinner.set_angle(self._angle)

    def showEvent(self, event: QtGui.QShowEvent | None) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event: QtGui.QHideEvent | None) -> None:
        super().hideEvent(event)
        if self._spinner_timer.isActive():
            self._spinner_timer.stop()

    def repolish_theme(self) -> None:
        style = self.style()
        if style is not None:
            for w in (self, self._container, *self._ordered_rows):
                style.unpolish(w)
                style.polish(w)
                w.update()
