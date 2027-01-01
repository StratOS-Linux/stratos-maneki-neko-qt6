"""Detachable vertical installation console panel for StratOS Maneki Neko.

`ConsolePanel` (aliased as `TerminalDrawer` for backward compatibility) is a single
stateful widget that displays live `TaskRunner` progress and monospace output. It can
be reparented seamlessly between `MainWindow`'s right-side dock and a non-modal
`ConsoleDialog` without interrupting active tasks or losing log lines.
"""

from __future__ import annotations

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.runner import TaskItemSpec, TaskRunner
from src.ui.components.progress_widgets import AnimatedProgressBar, TaskProgressList
from src.ui.responsive import ElidingLabel, ResponsiveState


def _lerp_color(c1: QtGui.QColor, c2: QtGui.QColor, t: float) -> QtGui.QColor:
    t = max(0.0, min(1.0, float(t)))
    return QtGui.QColor(
        int(c1.red() + (c2.red() - c1.red()) * t),
        int(c1.green() + (c2.green() - c1.green()) * t),
        int(c1.blue() + (c2.blue() - c1.blue()) * t),
        int(c1.alpha() + (c2.alpha() - c1.alpha()) * t),
    )


class KnobSplitterHandle(QtWidgets.QSplitterHandle):
    """Palette-aware QSplitterHandle with a centered grab knob and hover/drag highlight."""

    def __init__(
        self,
        orientation: QtCore.Qt.Orientation,
        parent: QtWidgets.QSplitter,
    ) -> None:
        super().__init__(orientation, parent)
        self.setObjectName("ConsoleResizeHandle")
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover, True)
        self.setMouseTracking(True)
        self.setCursor(
            QtCore.Qt.CursorShape.SplitHCursor
            if orientation == QtCore.Qt.Orientation.Horizontal
            else QtCore.Qt.CursorShape.SplitVCursor
        )
        self.setToolTip("Drag to resize Installation Console")
        self._hovered: bool = False
        self._pressed: bool = False

    def sizeHint(self) -> QtCore.QSize:
        if self.orientation() == QtCore.Qt.Orientation.Horizontal:
            return QtCore.QSize(18, 60)
        return QtCore.QSize(60, 18)

    def enterEvent(self, event: QtGui.QEnterEvent | None) -> None:
        super().enterEvent(event)
        self._hovered = True
        self.update()

    def leaveEvent(self, event: QtCore.QEvent | None) -> None:
        super().leaveEvent(event)
        self._hovered = False
        self.update()

    def mousePressEvent(self, event: QtGui.QMouseEvent | None) -> None:
        if event is not None and event.button() == QtCore.Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QtGui.QMouseEvent | None) -> None:
        if self._pressed:
            self._pressed = False
            self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event: QtGui.QPaintEvent | None) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing, True)

        pal = self.palette()
        w = float(self.width())
        h = float(self.height())
        cx = w / 2.0
        cy = h / 2.0

        mid = pal.color(QtGui.QPalette.ColorRole.Mid)
        highlight = pal.color(QtGui.QPalette.ColorRole.Highlight)
        btn_bg = pal.color(QtGui.QPalette.ColorRole.Button)
        win_fg = pal.color(QtGui.QPalette.ColorRole.WindowText)
        hi_fg = pal.color(QtGui.QPalette.ColorRole.HighlightedText)

        active = self._hovered or self._pressed

        # Subtle center hairline divider
        line_color = _lerp_color(mid, highlight, 0.7 if active else 0.0)
        painter.setPen(QtGui.QPen(line_color, 1.2))
        painter.drawLine(QtCore.QPointF(cx, 0.0), QtCore.QPointF(cx, h))

        # Centered thick pill knob (12px wide x 56px tall with full semicircular caps)
        knob_w = min(12.0, max(10.0, w - 4.0))
        knob_h = min(56.0, max(36.0, h * 0.16))
        knob_rect = QtCore.QRectF(
            cx - knob_w / 2.0,
            cy - knob_h / 2.0,
            knob_w,
            knob_h,
        )
        radius = knob_w / 2.0

        if self._pressed:
            fill = highlight
            border = highlight
            dot_color = hi_fg
        elif self._hovered:
            fill = _lerp_color(btn_bg, highlight, 0.85)
            border = highlight
            dot_color = hi_fg
        else:
            fill = _lerp_color(btn_bg, mid, 0.45)
            border = _lerp_color(mid, win_fg, 0.35)
            dot_color = QtGui.QColor(win_fg)
            dot_color.setAlpha(185)

        painter.setPen(QtGui.QPen(border, 1.3))
        painter.setBrush(QtGui.QBrush(fill))
        painter.drawRoundedRect(knob_rect, radius, radius)

        # 3 crisp centered grip dots inside the pill
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(QtGui.QBrush(dot_color))
        dot_r = 1.7
        for dy in (-9.0, 0.0, 9.0):
            painter.drawEllipse(QtCore.QPointF(cx, cy + dy), dot_r, dot_r)

        painter.end()


class KnobSplitter(QtWidgets.QSplitter):
    """QSplitter using `KnobSplitterHandle` for an easy-to-grab centered resize knob."""

    def createHandle(self) -> QtWidgets.QSplitterHandle:
        return KnobSplitterHandle(self.orientation(), self)


class ConsolePanel(QtWidgets.QFrame):
    """Vertical-first live console displaying TaskRunner status, progress, and logs."""

    detachRequested = QtCore.pyqtSignal()
    dockRequested = QtCore.pyqtSignal()
    closeRequested = QtCore.pyqtSignal()
    statusSummaryChanged = QtCore.pyqtSignal(str, bool)  # (summary_text, is_running)

    def __init__(
        self,
        runner: TaskRunner,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("ConsolePanel")
        self.runner = runner
        self._logs_expanded: bool = True
        self._is_detached: bool = False
        self._vertical_fill_mode: bool = False
        self._is_running: bool = False
        self._has_output: bool = False
        self._compact_labels: bool = False

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)
        self._root_layout = layout

        # Row 1: Console Title + Detach/Dock + Close
        top_bar = QtWidgets.QHBoxLayout()
        top_bar.setContentsMargins(0, 0, 0, 0)
        top_bar.setSpacing(8)
        self._top_bar = top_bar

        self.title_label = QtWidgets.QLabel("Installation Console", self)
        self.title_label.setObjectName("GroupTitle")
        self.title_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        top_bar.addWidget(self.title_label, stretch=1)

        self.detach_btn = QtWidgets.QPushButton("Detach ↗", self)
        self.detach_btn.setObjectName("ConsoleToolButton")
        self.detach_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.detach_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.detach_btn.setToolTip("Detach console into a floating window")
        self.detach_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.detach_btn.clicked.connect(self._on_detach_or_dock_clicked)
        top_bar.addWidget(self.detach_btn)

        self.close_btn = QtWidgets.QPushButton("Close", self)
        self.close_btn.setObjectName("ConsoleToolButton")
        self.close_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.close_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.close_btn.setToolTip("Hide console (running tasks continue in the background)")
        self.close_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.close_btn.clicked.connect(self._on_close_clicked)
        top_bar.addWidget(self.close_btn)

        layout.addLayout(top_bar)

        # Row 2: Live Task Status + Animated Loop Progress Bar + Per-App Counter
        status_block = QtWidgets.QVBoxLayout()
        status_block.setContentsMargins(0, 0, 0, 0)
        status_block.setSpacing(6)

        status_row = QtWidgets.QHBoxLayout()
        status_row.setContentsMargins(0, 0, 0, 0)
        status_row.setSpacing(8)
        self._header_row = status_row

        self.status_label = ElidingLabel("Ready", self)
        self.status_label.setObjectName("RowTitle")
        status_row.addWidget(self.status_label, stretch=1)

        self.progress_count_label = QtWidgets.QLabel("", self)
        self.progress_count_label.setObjectName("RowSubtitle")
        self.progress_count_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.progress_count_label.hide()
        status_row.addWidget(self.progress_count_label)
        status_block.addLayout(status_row)

        self.progress_bar = AnimatedProgressBar(self)
        status_block.addWidget(self.progress_bar)
        layout.addLayout(status_block)

        # Row 3: Per-App / Per-Task Live Progress Checklist (hidden until tasks are queued)
        self.task_list = TaskProgressList(self)
        layout.addWidget(self.task_list)

        # Row 4: Collapsible Output Logs Header + Monospace Log View
        self.logs_toggle_btn = QtWidgets.QPushButton("▾ Output Logs", self)
        self.logs_toggle_btn.setObjectName("ConsoleLogsToggle")
        self.logs_toggle_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.logs_toggle_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.logs_toggle_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.logs_toggle_btn.clicked.connect(self._toggle_logs_visibility)
        layout.addWidget(self.logs_toggle_btn)

        self.log_view = QtWidgets.QPlainTextEdit(self)
        self.log_view.setObjectName("TerminalLogView")
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(150)
        self.log_view.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        layout.addWidget(self.log_view, stretch=1)

        # Row 5: Action Footer (Clear + Cancel + SizeGrip)
        footer_row = QtWidgets.QHBoxLayout()
        footer_row.setContentsMargins(0, 0, 0, 0)
        footer_row.setSpacing(8)
        self._footer_row = footer_row

        self.clear_btn = QtWidgets.QPushButton("Clear", self)
        self.clear_btn.setObjectName("ConsoleToolButton")
        self.clear_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.clear_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.clear_btn.setToolTip("Clear console output")
        self.clear_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.clear_btn.clicked.connect(self.clear_logs)
        footer_row.addWidget(self.clear_btn)

        # Backward-compatible alias referencing the collapsible logs toggle button
        self.toggle_logs_btn = self.logs_toggle_btn

        footer_row.addStretch(1)

        self.cancel_btn = QtWidgets.QPushButton("Cancel", self)
        self.cancel_btn.setObjectName("ConsoleToolButton")
        self.cancel_btn.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.cancel_btn.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.cancel_btn.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self.cancel_btn.setEnabled(False)
        self.cancel_btn.clicked.connect(self.runner.cancel)
        footer_row.addWidget(self.cancel_btn)

        # Native bottom-right corner resize grip (shown when detached in ConsoleDialog)
        self.size_grip = QtWidgets.QSizeGrip(self)
        self.size_grip.setToolTip("Drag to resize dialog")
        self.size_grip.hide()
        footer_row.addWidget(
            self.size_grip,
            0,
            QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignBottom,
        )

        layout.addLayout(footer_row)

        # Connect TaskRunner signals
        self.runner.queueStarted.connect(self._on_queue_started)
        self.runner.itemsQueued.connect(self._on_items_queued)
        self.runner.taskStarted.connect(self._on_task_started)
        self.runner.outputReceived.connect(self._on_output_received)
        self.runner.appProgressUpdated.connect(self._on_app_progress_updated)
        self.runner.taskFinished.connect(self._on_task_finished)
        self.runner.queueCompleted.connect(self._on_queue_completed)

        self.hide()

    @property
    def is_detached(self) -> bool:
        return self._is_detached

    @property
    def is_running(self) -> bool:
        return self._is_running

    @property
    def has_output(self) -> bool:
        return self._has_output or bool(self.log_view.toPlainText().strip())

    def set_detached_mode(self, detached: bool) -> None:
        """Toggle header button between 'Detach ↗' (docked) and 'Dock ↙' (detached dialog)."""
        self._is_detached = detached
        self.size_grip.setVisible(detached)
        if detached:
            self.detach_btn.setText("Dock ↙")
            self.detach_btn.setToolTip("Dock console back into the side panel")
            self.title_label.setText("Installation Console")
        else:
            self.detach_btn.setText("Detach ↗")
            self.detach_btn.setToolTip("Detach console into a floating window")
            self.title_label.setText("Console")

    def set_dock_enabled(self, enabled: bool, reason: str = "") -> None:
        """Enable or disable the Dock action when the parent window is too narrow."""
        if not self._is_detached:
            self.detach_btn.setEnabled(True)
            return
        self.detach_btn.setEnabled(enabled)
        if enabled:
            self.detach_btn.setToolTip("Dock console back into the side panel")
        elif reason:
            self.detach_btn.setToolTip(reason)

    def set_vertical_fill_mode(self, fill: bool) -> None:
        """Allow `log_view` to expand vertically inside a side dock or detached dialog."""
        self._vertical_fill_mode = fill
        if fill:
            self.log_view.setMinimumHeight(140)
            self.log_view.setMaximumHeight(16777215)
            self.log_view.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Expanding,
            )
        else:
            self.log_view.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Scale padding and (when not in vertical-fill mode) proportional log height."""
        if not self._vertical_fill_mode:
            self.log_view.setFixedHeight(state.terminal_log_height)
        pad_x = 10 if state.is_compact else 14
        pad_y = 8 if state.is_short else 12
        self._root_layout.setContentsMargins(pad_x, pad_y, pad_x, pad_y)
        self._header_row.setSpacing(6 if state.is_compact else 8)
        self._compact_labels = state.is_compact
        self._sync_toggle_logs_label()

    def repolish_theme(self) -> None:
        """Re-polish panel and child controls after a live ThemeManager palette/font change."""
        style = self.style()
        if style is not None:
            for widget in (
                self,
                self.title_label,
                self.status_label,
                self.progress_count_label,
                self.progress_bar,
                self.logs_toggle_btn,
                self.log_view,
                self.detach_btn,
                self.clear_btn,
                self.cancel_btn,
                self.close_btn,
            ):
                style.unpolish(widget)
                style.polish(widget)
                widget.update()
        self.task_list.repolish_theme()

    def _on_detach_or_dock_clicked(self) -> None:
        if self._is_detached:
            self.dockRequested.emit()
        else:
            self.detachRequested.emit()

    def _on_close_clicked(self) -> None:
        self.closeRequested.emit()
        if not self._is_detached:
            self.hide()

    def _sync_toggle_logs_label(self) -> None:
        self.logs_toggle_btn.setText(
            "▾ Output Logs" if self._logs_expanded else "▸ Output Logs"
        )

    def _toggle_logs_visibility(self) -> None:
        self._logs_expanded = not self._logs_expanded
        self.log_view.setVisible(self._logs_expanded)
        self._sync_toggle_logs_label()

    def clear_logs(self) -> None:
        self.log_view.clear()
        if not self._is_running:
            self._has_output = False
            self.status_label.setText("Ready")
            self.progress_count_label.hide()
            self.progress_bar.reset()
            self.task_list.clear_items()
            self.statusSummaryChanged.emit("", False)

    def _sync_overall_progress(self, active_detail: str = "") -> None:
        """Sync AnimatedProgressBar, counter label, and HeaderBar pill from per-app counts."""
        done, failed, _running, total = self.task_list.counts()
        finished = done + failed
        if total <= 0:
            return

        self.progress_count_label.setText(f"{finished} / {total}")
        self.progress_count_label.show()

        if self._is_running:
            if finished == 0:
                # Smooth looping indeterminate sweep until the first item finishes
                self.progress_bar.setRange(0, total * 100)
                self.progress_bar.setValue(0)
                self.progress_bar.set_indeterminate(True)
                self.progress_bar.set_active(True)
            else:
                # Determinate progress + subtle active shimmer pulse while remaining apps build
                self.progress_bar.setRange(0, total * 100)
                self.progress_bar.setValue(finished * 100)
                self.progress_bar.set_indeterminate(False)
                self.progress_bar.set_active(True)

            if active_detail:
                self.status_label.setText(active_detail)
            self.statusSummaryChanged.emit(f"Installing ({finished}/{total})", True)

    def _on_queue_started(self, total: int) -> None:
        self._is_running = True
        self._has_output = True
        self.show()
        self.cancel_btn.setEnabled(True)
        self.progress_bar.set_error(False)
        self.progress_bar.setRange(0, max(1, total) * 100)
        self.progress_bar.setValue(0)
        self.progress_bar.set_indeterminate(True)
        self.progress_bar.set_active(True)
        self.status_label.setText(f"Starting {total} task(s)...")
        self.statusSummaryChanged.emit(f"Installing (0/{total})", True)

    def _on_items_queued(self, items: list[TaskItemSpec]) -> None:
        self.task_list.set_items(items)
        self._sync_overall_progress()

    def _on_task_started(self, idx: int, total: int, title: str) -> None:
        if not self.task_list.rows():
            self.status_label.setText(f"[{idx}/{total}] {title}")
            self.statusSummaryChanged.emit(f"Console ({idx}/{total})", True)
        else:
            self.status_label.setText(title)

    def _on_app_progress_updated(self, event: dict) -> None:
        row = self.task_list.update_item(event)
        active_detail = ""
        if row is not None and row.state == "running":
            detail = str(event.get("detail") or "").strip()
            active_detail = (
                f"{row.spec.display_name}: {detail}"
                if detail
                else f"Processing {row.spec.display_name}..."
            )
        self._sync_overall_progress(active_detail=active_detail)

    def _on_output_received(self, text: str) -> None:
        self._has_output = True
        cursor = self.log_view.textCursor()
        cursor.movePosition(QtGui.QTextCursor.MoveOperation.End)
        cursor.insertText(text)
        self.log_view.setTextCursor(cursor)
        self.log_view.ensureCursorVisible()

    def _on_task_finished(self, idx: int, _exit_code: int) -> None:
        if not self.task_list.rows():
            self.progress_bar.set_indeterminate(False)
            self.progress_bar.setValue(idx * 100)

    def _on_queue_completed(self, all_succeeded: bool, failed_count: int) -> None:
        self._is_running = False
        self.cancel_btn.setEnabled(False)
        done, failed, _running, total = self.task_list.counts()

        self.progress_bar.set_indeterminate(False)
        if total > 0:
            self.progress_bar.setRange(0, total * 100)
            self.progress_bar.setValue((done + failed) * 100)
            self.progress_count_label.setText(f"{done} / {total}")
            self.progress_count_label.show()
        else:
            self.progress_bar.setValue(self.progress_bar.maximum())

        self.progress_bar.set_error(not all_succeeded)
        self.progress_bar.set_active(False)

        if all_succeeded:
            self.status_label.setText("All tasks completed successfully.")
            self.statusSummaryChanged.emit("Console (Done)", False)
        else:
            if total > 1 and done > 0:
                self.status_label.setText(
                    f"Completed: {done}/{total} succeeded ({failed} failed)."
                )
                self.statusSummaryChanged.emit(f"Console ({done}/{total} OK)", False)
            else:
                self.status_label.setText(
                    f"Completed with {failed_count} failed/cancelled task(s)."
                )
                self.statusSummaryChanged.emit("Console (Errors)", False)


# Backward-compatible alias for existing imports and tests
TerminalDrawer = ConsolePanel
