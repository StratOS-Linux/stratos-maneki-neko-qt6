"""Wrapping FlowLayout for PyQt6 (supports left-aligned and centered rows)."""

from __future__ import annotations

from PyQt6 import QtCore, QtWidgets


class FlowLayout(QtWidgets.QLayout):
    """Standard Qt wrapping layout with height-for-width and optional row alignment.

    Arranges child widgets left-to-right and wraps onto additional rows whenever
    horizontal space is insufficient. Hidden child widgets are skipped cleanly.
    """

    def __init__(
        self,
        parent: QtWidgets.QWidget | None = None,
        margin: int = 0,
        h_spacing: int = -1,
        v_spacing: int = -1,
        alignment: QtCore.Qt.AlignmentFlag = QtCore.Qt.AlignmentFlag.AlignLeft,
    ) -> None:
        super().__init__(parent)
        self._items: list[QtWidgets.QLayoutItem] = []
        self._h_space: int = h_spacing
        self._v_space: int = v_spacing
        self._row_alignment: QtCore.Qt.AlignmentFlag = alignment
        if margin >= 0:
            self.setContentsMargins(margin, margin, margin, margin)

    def __del__(self) -> None:
        item = self.takeAt(0)
        while item is not None:
            item = self.takeAt(0)

    def addItem(self, item: QtWidgets.QLayoutItem | None) -> None:
        if item is not None:
            self._items.append(item)

    def horizontalSpacing(self) -> int:
        if self._h_space >= 0:
            return self._h_space
        return self._smart_spacing(QtWidgets.QStyle.PixelMetric.PM_LayoutHorizontalSpacing)

    def verticalSpacing(self) -> int:
        if self._v_space >= 0:
            return self._v_space
        return self._smart_spacing(QtWidgets.QStyle.PixelMetric.PM_LayoutVerticalSpacing)

    def setHorizontalSpacing(self, spacing: int) -> None:
        self._h_space = spacing
        self.invalidate()

    def setVerticalSpacing(self, spacing: int) -> None:
        self._v_space = spacing
        self.invalidate()

    def setRowAlignment(self, alignment: QtCore.Qt.AlignmentFlag) -> None:
        self._row_alignment = alignment
        self.invalidate()

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int) -> QtWidgets.QLayoutItem | None:
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self) -> QtCore.Qt.Orientation:
        return QtCore.Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:
        return True

    def heightForWidth(self, width: int) -> int:
        return self._do_layout(QtCore.QRect(0, 0, width, 0), test_only=True)

    def setGeometry(self, rect: QtCore.QRect) -> None:
        super().setGeometry(rect)
        self._do_layout(rect, test_only=False)

    def sizeHint(self) -> QtCore.QSize:
        margins = self.contentsMargins()
        h_space = max(0, self.horizontalSpacing())
        total_w = 0
        max_h = 0
        visible_count = 0
        for item in self._items:
            if self._is_item_hidden(item):
                continue
            hint = item.sizeHint()
            if visible_count > 0:
                total_w += h_space
            total_w += hint.width()
            max_h = max(max_h, hint.height())
            visible_count += 1
        return QtCore.QSize(
            total_w + margins.left() + margins.right(),
            max_h + margins.top() + margins.bottom(),
        )

    def minimumSize(self) -> QtCore.QSize:
        size = QtCore.QSize()
        for item in self._items:
            if self._is_item_hidden(item):
                continue
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QtCore.QSize(
            margins.left() + margins.right(),
            margins.top() + margins.bottom(),
        )
        return size

    @staticmethod
    def _is_item_hidden(item: QtWidgets.QLayoutItem) -> bool:
        widget = item.widget()
        return widget is not None and widget.isHidden()

    def _do_layout(self, rect: QtCore.QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(
            margins.left(), margins.top(), -margins.right(), -margins.bottom()
        )
        max_row_width = max(0, effective.width())

        # Group visible items into horizontal rows
        rows: list[list[tuple[QtWidgets.QLayoutItem, QtCore.QSize, int]]] = []
        current_row: list[tuple[QtWidgets.QLayoutItem, QtCore.QSize, int]] = []
        current_x = 0

        for item in self._items:
            if self._is_item_hidden(item):
                continue

            widget = item.widget()
            space_x = self.horizontalSpacing()
            if space_x < 0 and widget is not None:
                space_x = widget.style().layoutSpacing(
                    QtWidgets.QSizePolicy.ControlType.PushButton,
                    QtWidgets.QSizePolicy.ControlType.PushButton,
                    QtCore.Qt.Orientation.Horizontal,
                )
            space_x = max(0, space_x)

            hint = item.sizeHint()
            item_w = hint.width()

            if current_row and (current_x + space_x + item_w) > max_row_width:
                rows.append(current_row)
                current_row = [(item, hint, 0)]
                current_x = item_w
            else:
                lead_space = space_x if current_row else 0
                current_row.append((item, hint, lead_space))
                current_x += lead_space + item_w

        if current_row:
            rows.append(current_row)

        space_y = max(0, self.verticalSpacing())
        y = effective.y()

        for row_idx, row in enumerate(rows):
            row_width = sum(lead + sz.width() for _item, sz, lead in row)
            row_height = max(sz.height() for _item, sz, _lead in row)

            if self._row_alignment & QtCore.Qt.AlignmentFlag.AlignHCenter:
                x = effective.x() + max(0, (max_row_width - row_width) // 2)
            elif self._row_alignment & QtCore.Qt.AlignmentFlag.AlignRight:
                x = effective.x() + max(0, max_row_width - row_width)
            else:
                x = effective.x()

            if not test_only:
                for item, sz, lead in row:
                    x += lead
                    item_y = y + (row_height - sz.height()) // 2
                    item.setGeometry(QtCore.QRect(QtCore.QPoint(x, item_y), sz))
                    x += sz.width()

            y += row_height
            if row_idx < len(rows) - 1:
                y += space_y

        return (y - rect.y()) + margins.bottom()

    def _smart_spacing(self, pm: QtWidgets.QStyle.PixelMetric) -> int:
        parent = self.parent()
        if parent is None:
            return 6
        if isinstance(parent, QtWidgets.QWidget):
            style = parent.style()
            return style.pixelMetric(pm, None, parent) if style is not None else 6
        if isinstance(parent, QtWidgets.QLayout):
            return parent.spacing()
        return 6
