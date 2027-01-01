"""Libadwaita-inspired PreferencesGroup, ActionRow, and SourcePillBar widgets."""

from __future__ import annotations

from typing import TYPE_CHECKING, Sequence

from PyQt6 import QtCore, QtGui, QtWidgets

from src.core.paths import resolve_asset
from src.ui.components.header_bar import HeaderStepButton
from src.ui.components.toggle_switch import ToggleSwitch
from src.ui.responsive import ResponsiveState

if TYPE_CHECKING:
    from src.core.defaults_manager import (
        DefaultCategorySpec,
        DefaultsManager,
        DesktopAppEntry,
    )

SOURCE_LABELS: dict[str, str] = {
    "pacman": "Pacman",
    "flatpak": "Flatpak",
    "aur": "AUR",
    "script": "Script",
}


class SourcePillBar(QtWidgets.QFrame):
    """Inline segmented pill selector for package sources (pacman / flatpak / aur / script)."""

    sourceChanged = QtCore.pyqtSignal(str)

    def __init__(
        self,
        sources: Sequence[str],
        default_source: str | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("SourcePillContainer")
        self.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Fixed,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        self._sources: list[str] = list(sources)
        self._buttons: dict[str, HeaderStepButton] = {}
        self._selected: str = (
            default_source
            if default_source in self._sources
            else (self._sources[0] if self._sources else "")
        )

        layout = QtWidgets.QHBoxLayout(self)
        layout.setContentsMargins(2, 2, 2, 2)
        layout.setSpacing(4)

        for src in self._sources:
            btn = HeaderStepButton(
                SOURCE_LABELS.get(src, src.capitalize()), self, compact=True
            )
            btn.setObjectName("SourcePillButton")
            btn.setChecked(src == self._selected)
            btn.clicked.connect(lambda _checked=False, s=src: self.set_selected_source(s))
            layout.addWidget(btn)
            self._buttons[src] = btn

    @property
    def sources(self) -> list[str]:
        return list(self._sources)

    def selected_source(self) -> str:
        return self._selected

    def set_selected_source(self, source: str) -> None:
        if source not in self._buttons:
            return
        changed = source != self._selected
        self._selected = source
        for src, btn in self._buttons.items():
            btn.setChecked(src == source)
        if changed:
            self.sourceChanged.emit(source)

    def cycle_source(self, delta: int) -> str:
        """Cycle backward (-1) or forward (+1) through available sources."""
        if len(self._sources) <= 1:
            return self._selected
        try:
            idx = self._sources.index(self._selected)
        except ValueError:
            idx = 0
        next_idx = (idx + delta) % len(self._sources)
        next_src = self._sources[next_idx]
        self.set_selected_source(next_src)
        return next_src


class AdwActionRow(QtWidgets.QFrame):
    """Libadwaita-inspired horizontal card row supporting icon, title/subtitle, source pills, and toggle/action."""

    toggled = QtCore.pyqtSignal(bool)
    activated = QtCore.pyqtSignal()
    sourceChanged = QtCore.pyqtSignal(str)

    def __init__(
        self,
        title: str,
        subtitle: str = "",
        icon_path: str | None = None,
        icon_size: int = 32,
        has_toggle: bool = False,
        checked: bool = False,
        action_text: str | None = None,
        sources: Sequence[str] | None = None,
        default_source: str | None = None,
        row_id: str | None = None,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("AdwActionRow")
        self.setProperty("focused", "false")
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.StrongFocus)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

        self.row_id = row_id or title
        self._title_text = title
        self._subtitle_text = subtitle
        self._stacked_controls: bool = False
        self._expand_controls_when_stacked: bool = False
        self._stack_threshold: int = 510

        self._grid = QtWidgets.QGridLayout(self)
        self._grid.setContentsMargins(14, 10, 14, 10)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(8)
        self._grid.setColumnStretch(0, 0)
        self._grid.setColumnStretch(1, 1)
        self._grid.setColumnStretch(2, 0)

        # Optional leading icon
        self.icon_label: QtWidgets.QLabel | None = None
        if icon_path:
            self.icon_label = QtWidgets.QLabel(self)
            self.icon_label.setFixedSize(icon_size, icon_size)
            self.icon_label.setScaledContents(True)
            self.set_icon(icon_path, icon_size)
            self._grid.addWidget(
                self.icon_label,
                0,
                0,
                1,
                1,
                QtCore.Qt.AlignmentFlag.AlignLeft | QtCore.Qt.AlignmentFlag.AlignVCenter,
            )

        # Title + Subtitle vertical stack wrapped in a container widget for clean grid reflow
        self._text_container = QtWidgets.QWidget(self)
        self._text_container.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        text_col = QtWidgets.QVBoxLayout(self._text_container)
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        self.title_label = QtWidgets.QLabel(title, self._text_container)
        self.title_label.setObjectName("RowTitle")
        self.title_label.setWordWrap(True)
        self.title_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        text_col.addWidget(self.title_label)

        self.subtitle_label = QtWidgets.QLabel(subtitle, self._text_container)
        self.subtitle_label.setObjectName("RowSubtitle")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Expanding,
            QtWidgets.QSizePolicy.Policy.Preferred,
        )
        self.subtitle_label.setVisible(bool(subtitle))
        text_col.addWidget(self.subtitle_label)

        self._grid.addWidget(self._text_container, 0, 1, 1, 1)

        # Trailing controls container (SourcePillBar + ToggleSwitch / ActionButton / custom)
        self._controls_container = QtWidgets.QWidget(self)
        self._controls_layout = QtWidgets.QHBoxLayout(self._controls_container)
        self._controls_layout.setContentsMargins(0, 0, 0, 0)
        self._controls_layout.setSpacing(10)

        # Optional SourcePillBar
        self.source_pill_bar: SourcePillBar | None = None
        if sources and len(sources) > 0:
            self.source_pill_bar = SourcePillBar(
                sources=sources,
                default_source=default_source,
                parent=self._controls_container,
            )
            self.source_pill_bar.sourceChanged.connect(self.sourceChanged.emit)
            self._controls_layout.addWidget(self.source_pill_bar)

        # Optional trailing ToggleSwitch
        self.toggle_switch: ToggleSwitch | None = None
        if has_toggle:
            self.toggle_switch = ToggleSwitch(
                parent=self._controls_container, checked=checked
            )
            self.toggle_switch.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            self.toggle_switch.toggled.connect(self.toggled.emit)
            self._controls_layout.addWidget(self.toggle_switch)

        # Optional trailing action button
        self.action_button: QtWidgets.QPushButton | None = None
        if action_text:
            self.action_button = QtWidgets.QPushButton(
                action_text, self._controls_container
            )
            self.action_button.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
            self.action_button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
            self.action_button.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            self.action_button.clicked.connect(self.activated.emit)
            self._controls_layout.addWidget(self.action_button)

        self._has_controls = self._controls_layout.count() > 0
        self._controls_container.setVisible(self._has_controls)
        if self._has_controls:
            self._grid.addWidget(
                self._controls_container,
                0,
                2,
                1,
                1,
                QtCore.Qt.AlignmentFlag.AlignRight | QtCore.Qt.AlignmentFlag.AlignVCenter,
            )

    def add_trailing_widget(
        self,
        widget: QtWidgets.QWidget,
        *,
        expand_when_stacked: bool = False,
    ) -> None:
        """Append a trailing widget (e.g. a QComboBox) into the responsive controls slot."""
        widget.setParent(self._controls_container)
        self._controls_layout.addWidget(widget)
        self._expand_controls_when_stacked = (
            self._expand_controls_when_stacked or expand_when_stacked
        )
        if not self._has_controls:
            self._has_controls = True
            self._controls_container.setVisible(True)
            self._apply_controls_placement(self._stacked_controls)

    def _can_stack_controls(self) -> bool:
        """Return True for wide multi-control rows that benefit from 2-row compact reflow."""
        if not self._has_controls:
            return False
        if self._expand_controls_when_stacked:
            return True
        return self.source_pill_bar is not None and (
            self.toggle_switch is not None or self.action_button is not None
        )

    def _apply_controls_placement(self, stacked: bool) -> None:
        if not self._has_controls:
            return
        self._stacked_controls = stacked
        self._grid.removeWidget(self._text_container)
        self._grid.removeWidget(self._controls_container)

        if stacked:
            self._grid.addWidget(self._text_container, 0, 1, 1, 2)
            if self._expand_controls_when_stacked:
                self._controls_container.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Expanding,
                    QtWidgets.QSizePolicy.Policy.Fixed,
                )
                self._grid.addWidget(self._controls_container, 1, 1, 1, 2)
            else:
                self._controls_container.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Fixed,
                    QtWidgets.QSizePolicy.Policy.Fixed,
                )
                self._grid.addWidget(
                    self._controls_container,
                    1,
                    1,
                    1,
                    2,
                    QtCore.Qt.AlignmentFlag.AlignRight
                    | QtCore.Qt.AlignmentFlag.AlignVCenter,
                )
        else:
            self._grid.addWidget(self._text_container, 0, 1, 1, 1)
            self._controls_container.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Fixed,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            self._grid.addWidget(
                self._controls_container,
                0,
                2,
                1,
                1,
                QtCore.Qt.AlignmentFlag.AlignRight
                | QtCore.Qt.AlignmentFlag.AlignVCenter,
            )

    def set_responsive_state(self, state: ResponsiveState) -> None:
        """Adjust padding and optional 2-row control stacking for compact widths."""
        pad_x = 12 if state.is_compact else 14
        pad_y = 8 if state.is_short else 10
        self._grid.setContentsMargins(pad_x, pad_y, pad_x, pad_y)
        self._grid.setHorizontalSpacing(10 if state.is_compact else 12)
        if self._can_stack_controls():
            # Stack wide multi-control rows when compact and narrow
            should_stack = state.is_compact and (
                self.width() <= 0 or self.width() < self._stack_threshold
            )
            if should_stack != self._stacked_controls:
                self._apply_controls_placement(should_stack)

    def resizeEvent(self, event: QtGui.QResizeEvent | None) -> None:
        super().resizeEvent(event)
        if self._can_stack_controls() and self.width() > 0:
            should_stack = self.width() < self._stack_threshold
            if should_stack != self._stacked_controls:
                self._apply_controls_placement(should_stack)

    def set_icon(self, icon_path: str, size: int = 32) -> None:
        if self.icon_label is None:
            return
        resolved = resolve_asset(icon_path)
        pix = QtGui.QPixmap(str(resolved) if resolved.is_file() else icon_path)
        if not pix.isNull():
            scaled = pix.scaled(
                size,
                size,
                QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                QtCore.Qt.TransformationMode.SmoothTransformation,
            )
            self.icon_label.setPixmap(scaled)

    def set_icon_pixmap(self, pixmap: QtGui.QPixmap, size: int = 32) -> None:
        if self.icon_label is None or pixmap.isNull():
            return
        scaled = pixmap.scaled(
            size,
            size,
            QtCore.Qt.AspectRatioMode.KeepAspectRatio,
            QtCore.Qt.TransformationMode.SmoothTransformation,
        )
        self.icon_label.setPixmap(scaled)

    def set_subtitle(self, subtitle: str) -> None:
        self._subtitle_text = subtitle
        self.subtitle_label.setText(subtitle)
        self.subtitle_label.setVisible(bool(subtitle))

    def is_checked(self) -> bool:
        return self.toggle_switch.isChecked() if self.toggle_switch else False

    def set_checked(self, checked: bool, immediate: bool = False) -> None:
        if self.toggle_switch is not None:
            if immediate:
                self.toggle_switch.setCheckedImmediate(checked)
            else:
                self.toggle_switch.setChecked(checked)

    def selected_source(self) -> str | None:
        if self.source_pill_bar is not None:
            return self.source_pill_bar.selected_source()
        return None

    def set_selected_source(self, source: str) -> None:
        if self.source_pill_bar is not None:
            self.source_pill_bar.set_selected_source(source)

    def cycle_source(self, delta: int) -> str | None:
        if self.source_pill_bar is not None and len(self.source_pill_bar.sources) > 1:
            return self.source_pill_bar.cycle_source(delta)
        return None

    def trigger_primary(self) -> None:
        """Toggle the switch or click the action button when Space/Enter/Click is used."""
        if not self.isEnabled():
            return
        if self.toggle_switch is not None and self.toggle_switch.isEnabled():
            self.toggle_switch.toggle()
        elif self.action_button is not None and self.action_button.isEnabled():
            self.action_button.click()
        else:
            self.activated.emit()

    def _repolish(self) -> None:
        style = self.style()
        if style is not None:
            style.unpolish(self)
            style.polish(self)
        self.update()

    def focusInEvent(self, event: QtGui.QFocusEvent | None) -> None:
        super().focusInEvent(event)
        self.setProperty("focused", "true")
        self._repolish()

    def focusOutEvent(self, event: QtGui.QFocusEvent | None) -> None:
        super().focusOutEvent(event)
        self.setProperty("focused", "false")
        self._repolish()

    def mousePressEvent(self, event: QtGui.QMouseEvent | None) -> None:
        if event is not None and event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
            # If user clicked outside the SourcePillBar or ToggleSwitch directly, toggle/activate
            child = self.childAt(event.position().toPoint())
            if self.source_pill_bar is not None and (
                child is self.source_pill_bar or self.source_pill_bar.isAncestorOf(child)
            ):
                super().mousePressEvent(event)
                return
            self.trigger_primary()
            event.accept()
            return
        super().mousePressEvent(event)


class AdwPreferencesGroup(QtWidgets.QWidget):
    """Titled section container grouping multiple AdwActionRow cards vertically."""

    def __init__(
        self,
        title: str = "",
        description: str = "",
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("AdwPreferencesGroup")

        self._rows: list[AdwActionRow] = []
        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(0, 4, 0, 8)
        layout.setSpacing(6)

        self.title_label = QtWidgets.QLabel(title, self)
        self.title_label.setObjectName("GroupTitle")
        self.title_label.setVisible(bool(title))
        layout.addWidget(self.title_label)

        self.description_label = QtWidgets.QLabel(description, self)
        self.description_label.setObjectName("GroupDescription")
        self.description_label.setWordWrap(True)
        self.description_label.setVisible(bool(description))
        layout.addWidget(self.description_label)

        self.rows_layout = QtWidgets.QVBoxLayout()
        self.rows_layout.setContentsMargins(0, 2, 0, 0)
        self.rows_layout.setSpacing(6)
        layout.addLayout(self.rows_layout)

    def add_row(self, row: AdwActionRow) -> AdwActionRow:
        self._rows.append(row)
        self.rows_layout.addWidget(row)
        return row

    def add_widget(self, widget: QtWidgets.QWidget) -> None:
        self.rows_layout.addWidget(widget)

    @property
    def rows(self) -> list[AdwActionRow]:
        return list(self._rows)


class NoWheelComboBox(QtWidgets.QComboBox):
    """QComboBox that ignores mouse wheel scrolling, elides long text cleanly, and widens popups."""

    def wheelEvent(self, event: QtGui.QWheelEvent | None) -> None:
        if event is not None:
            event.ignore()

    def _bold_font_metrics(self) -> QtGui.QFontMetrics:
        font = QtGui.QFont(self.font())
        font.setBold(True)
        return QtGui.QFontMetrics(font)

    def ideal_width_for_text(self, text: str, has_icon: bool = True) -> int:
        """Compute logical pixel width needed to display `text` without clipping."""
        fm = self._bold_font_metrics()
        text_w = fm.horizontalAdvance(text)
        icon_w = (self.iconSize().width() + 10) if has_icon else 0
        # Account for QSS horizontal padding (12px*2), dropdown arrow (~26px), borders & safety margin
        return text_w + icon_w + 64

    def ideal_width_for_current_text(self) -> int:
        idx = self.currentIndex()
        has_icon = idx >= 0 and not self.itemIcon(idx).isNull()
        return self.ideal_width_for_text(self.currentText(), has_icon=has_icon)

    def showPopup(self) -> None:
        view = self.view()
        if view is not None and self.count() > 0:
            fm = self._bold_font_metrics()
            max_item_w = 0
            for i in range(self.count()):
                icon_w = (self.iconSize().width() + 10) if not self.itemIcon(i).isNull() else 0
                w = fm.horizontalAdvance(self.itemText(i)) + icon_w + 44
                if w > max_item_w:
                    max_item_w = w
            view.setMinimumWidth(min(520, max(self.width(), max_item_w)))
        super().showPopup()

    def paintEvent(self, _event: QtGui.QPaintEvent | None) -> None:
        painter = QtWidgets.QStylePainter(self)
        opt = QtWidgets.QStyleOptionComboBox()
        self.initStyleOption(opt)

        # Draw frame, background, and dropdown chevron
        painter.drawComplexControl(QtWidgets.QStyle.ComplexControl.CC_ComboBox, opt)

        # Compute exact text area inside the edit field and elide cleanly (never hard-cut mid-character)
        style = self.style()
        full_text = opt.currentText
        if style is not None and full_text:
            edit_rect = style.subControlRect(
                QtWidgets.QStyle.ComplexControl.CC_ComboBox,
                opt,
                QtWidgets.QStyle.SubControl.SC_ComboBoxEditField,
                self,
            )
            icon_allowance = (
                (opt.iconSize.width() + 8) if not opt.currentIcon.isNull() else 0
            )
            avail_text_w = max(24, edit_rect.width() - icon_allowance - 6)
            fm = self._bold_font_metrics()
            elided = fm.elidedText(
                full_text, QtCore.Qt.TextElideMode.ElideRight, avail_text_w
            )
            opt.currentText = elided
            if elided != full_text:
                self.setToolTip(full_text)
            elif self.toolTip() == full_text:
                self.setToolTip("")

        painter.drawControl(QtWidgets.QStyle.ControlElement.CE_ComboBoxLabel, opt)
        painter.end()


class DefaultAppRow(AdwActionRow):
    """Adaptive row for selecting a default application per MIME category.

    Displays the active application's favicon (`QPixmap`), category title,
    active program name + package source badge (`<Name> • <Source>`), and a
    trailing `NoWheelComboBox` populated with all compatible `.desktop` applications
    discovered across native, Flatpak, and Bedrock Linux strata directories.
    """

    defaultAppChanged = QtCore.pyqtSignal(str, str)  # (category_id, desktop_id)

    def __init__(
        self,
        spec: DefaultCategorySpec,
        defaults_manager: DefaultsManager,
        parent: QtWidgets.QWidget | None = None,
    ) -> None:
        super().__init__(
            title=spec.title,
            subtitle=spec.description,
            icon_path=spec.fallback_icon,
            icon_size=32,
            row_id=f"default_app_{spec.id}",
            parent=parent,
        )
        self.spec = spec
        self.defaults_manager = defaults_manager
        self._candidates: list[DesktopAppEntry] = []
        self._candidates_by_id: dict[str, DesktopAppEntry] = {}
        self._current_entry: DesktopAppEntry | None = None
        self._stack_threshold = 560

        self.app_combo = NoWheelComboBox(self)
        self.app_combo.setObjectName("DefaultAppCombo")
        self.app_combo.setFocusPolicy(QtCore.Qt.FocusPolicy.NoFocus)
        self.app_combo.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.app_combo.setIconSize(QtCore.QSize(18, 18))
        self.app_combo.setMinimumContentsLength(14)
        self.app_combo.setSizeAdjustPolicy(
            QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
        )
        self.app_combo.setMinimumWidth(210)
        self.app_combo.setMaximumWidth(360)
        view = self.app_combo.view()
        if view is not None:
            view.setTextElideMode(QtCore.Qt.TextElideMode.ElideRight)

        self.add_trailing_widget(self.app_combo, expand_when_stacked=True)

        self.refresh_candidates()
        self.app_combo.currentIndexChanged.connect(self._on_combo_index_changed)

    def _sync_combo_width(self) -> None:
        """Size the dropdown to fit its active label cleanly without crowding the title column."""
        if self._stacked_controls:
            self.app_combo.setMinimumWidth(160)
            self.app_combo.setMaximumWidth(16777215)
            self.app_combo.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Fixed,
            )
            return

        self.app_combo.setSizePolicy(
            QtWidgets.QSizePolicy.Policy.Preferred,
            QtWidgets.QSizePolicy.Policy.Fixed,
        )
        card_w = self.width() if self.width() > 0 else 680
        # Allow up to ~50% of the card width (260..380px) so standard labels fit completely untruncated
        max_inline_w = min(380, max(260, int(card_w * 0.50)))
        ideal_w = self.app_combo.ideal_width_for_current_text()
        target_min = max(210, min(ideal_w, max_inline_w))
        self.app_combo.setMinimumWidth(target_min)
        self.app_combo.setMaximumWidth(max_inline_w)

    def _apply_controls_placement(self, stacked: bool) -> None:
        super()._apply_controls_placement(stacked)
        self._sync_combo_width()

    def set_responsive_state(self, state: ResponsiveState) -> None:
        super().set_responsive_state(state)
        self._sync_combo_width()

    def resizeEvent(self, event: QtGui.QResizeEvent | None) -> None:
        super().resizeEvent(event)
        self._sync_combo_width()

    @property
    def candidates(self) -> list[DesktopAppEntry]:
        return list(self._candidates)

    def refresh_candidates(self) -> None:
        """Populate the combo box with a 'Current Default: <App>' header item followed by compatible apps."""
        self.app_combo.blockSignals(True)
        self.app_combo.clear()

        self._candidates = self.defaults_manager.get_candidates(self.spec)
        self._candidates_by_id = {c.desktop_id: c for c in self._candidates}
        self._current_entry = self.defaults_manager.get_current_default(
            self.spec, self._candidates
        )

        if not self._candidates:
            self.app_combo.addItem("No compatible apps installed", userData="")
            self.app_combo.setEnabled(False)
            self.set_icon(self.spec.fallback_icon, 32)
            self.set_subtitle(f"No installed handler found • {self.spec.description}")
            self.app_combo.blockSignals(False)
            self._sync_combo_width()
            return

        self.app_combo.setEnabled(True)

        # Index 0: Explicit "Current Default: <App Name>" header item so alphabetical sorting
        # never misleads or auto-selects the first alphabetical app.
        if self._current_entry is not None:
            cur_icon = self._current_entry.resolve_qicon(
                fallback_asset=self.spec.fallback_icon
            )
            self.app_combo.addItem(
                cur_icon,
                f"Current Default: {self._current_entry.display_label}",
                userData=self._current_entry.desktop_id,
            )
            self._apply_entry_visuals(self._current_entry)
        else:
            fallback_qicon = QtGui.QIcon(str(resolve_asset(self.spec.fallback_icon)))
            self.app_combo.addItem(
                fallback_qicon,
                "Current Default: None",
                userData="",
            )
            self.set_icon(self.spec.fallback_icon, 32)
            self.set_subtitle(f"No default set • {self.spec.description}")

        for entry in self._candidates:
            qicon = entry.resolve_qicon(fallback_asset=self.spec.fallback_icon)
            self.app_combo.addItem(
                qicon,
                entry.display_label,
                userData=entry.desktop_id,
            )
            item_idx = self.app_combo.count() - 1
            source_info = f" ({entry.source_badge})" if entry.source_badge else ""
            self.app_combo.setItemData(
                item_idx,
                f"{entry.name}{source_info}\nDesktop ID: {entry.desktop_id}\nPath: {entry.desktop_path}",
                QtCore.Qt.ItemDataRole.ToolTipRole,
            )

        self.app_combo.setCurrentIndex(0)
        self.app_combo.blockSignals(False)
        self._sync_combo_width()

    def _apply_entry_visuals(self, entry: DesktopAppEntry) -> None:
        pix = entry.resolve_pixmap(size=32, fallback_asset=self.spec.fallback_icon)
        self.set_icon_pixmap(pix, size=32)
        self.set_subtitle(entry.subtitle_summary)

    def _on_combo_index_changed(self, index: int) -> None:
        if index <= 0:
            return
        desktop_id = str(self.app_combo.itemData(index) or "")
        entry = self._candidates_by_id.get(desktop_id)
        if entry is None:
            return

        self._current_entry = entry
        self._apply_entry_visuals(entry)
        self.defaults_manager.set_default_for_category(self.spec, entry.desktop_id)

        # Update the Index 0 "Current Default: <App>" item and snap back to Index 0
        self.app_combo.blockSignals(True)
        qicon = entry.resolve_qicon(fallback_asset=self.spec.fallback_icon)
        self.app_combo.setItemIcon(0, qicon)
        self.app_combo.setItemText(0, f"Current Default: {entry.display_label}")
        self.app_combo.setItemData(0, entry.desktop_id)
        self.app_combo.setCurrentIndex(0)
        self.app_combo.blockSignals(False)
        self._sync_combo_width()

        self.sourceChanged.emit(entry.desktop_id)
        self.defaultAppChanged.emit(self.spec.id, entry.desktop_id)

    def selected_desktop_id(self) -> str | None:
        if self._current_entry is not None:
            return self._current_entry.desktop_id
        data = self.app_combo.currentData()
        return str(data) if data else None

    def selected_entry(self) -> DesktopAppEntry | None:
        return self._current_entry

    def cycle_source(self, delta: int) -> str | None:
        """WASD / Arrow key cycling is disabled on DefaultAppRow to prevent accidental changes."""
        return None

    def trigger_primary(self) -> None:
        """Open the candidate dropdown when Space/Enter or row click is used."""
        if not self.isEnabled() or not self.app_combo.isEnabled():
            return
        self.app_combo.showPopup()

    def mousePressEvent(self, event: QtGui.QMouseEvent | None) -> None:
        if event is not None and event.button() == QtCore.Qt.MouseButton.LeftButton:
            self.setFocus(QtCore.Qt.FocusReason.MouseFocusReason)
            child = self.childAt(event.position().toPoint())
            if child is self.app_combo or self.app_combo.isAncestorOf(child):
                super().mousePressEvent(event)
                return
            self.trigger_primary()
            event.accept()
            return
        super().mousePressEvent(event)

