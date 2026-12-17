"""
Reusable widgets for the Automation panel (loop editor, reorderable tables, map preview).
"""

from __future__ import annotations

from typing import Any, Callable, List, Optional, Tuple

from ...qt import (
    QComboBox,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QSizePolicy,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QTimer,
    Qt,
    QtCore,
    QtGui,
    QWidget,
    pyqtSignal,
)


class LoopParamWidget(QWidget):
    """
    Compact widget to configure loop parameters in the sequence table:
    From step N to step M, repeating X times (total executions).
    """

    valueChanged = pyqtSignal()

    def __init__(
        self,
        from_step: int = 1,
        to_step: int = 1,
        count: int = 2,
        max_steps: int = 999,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 1, 4, 1)
        layout.setSpacing(3)

        def _add_label(text: str) -> None:
            lbl = QLabel(text)
            lbl.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
            layout.addWidget(lbl)

        _add_label("From:")
        self.from_spin = QSpinBox()
        self.from_spin.setRange(1, max(1, max_steps))
        self.from_spin.setValue(max(1, from_step))
        self.from_spin.setFixedWidth(54)
        self.from_spin.setToolTip("Starting step number of the loop")
        layout.addWidget(self.from_spin)
        layout.addSpacing(8)

        _add_label("To:")
        self.to_spin = QSpinBox()
        self.to_spin.setRange(1, max(1, max_steps))
        self.to_spin.setValue(max(1, to_step))
        self.to_spin.setFixedWidth(54)
        self.to_spin.setToolTip("Ending step number of the loop")
        layout.addWidget(self.to_spin)
        layout.addSpacing(8)

        _add_label("Count:")
        self.count_spin = QSpinBox()
        self.count_spin.setRange(1, 9999)
        self.count_spin.setValue(max(1, count))
        self.count_spin.setFixedWidth(60)
        self.count_spin.setSuffix("x")
        self.count_spin.setToolTip("Total number of times these steps will be executed")
        layout.addWidget(self.count_spin)
        layout.addStretch()

        self.from_spin.valueChanged.connect(self._on_change)
        self.to_spin.valueChanged.connect(self._on_change)
        self.count_spin.valueChanged.connect(self._on_change)

    def _on_change(self) -> None:
        self.valueChanged.emit()

    def get_values(self) -> Tuple[int, int, int]:
        return self.from_spin.value(), self.to_spin.value(), self.count_spin.value()

    def set_values(self, from_step: int, to_step: int, count: int) -> None:
        self.from_spin.blockSignals(True)
        self.to_spin.blockSignals(True)
        self.count_spin.blockSignals(True)
        self.from_spin.setValue(max(1, from_step))
        self.to_spin.setValue(max(1, to_step))
        self.count_spin.setValue(max(1, count))
        self.from_spin.blockSignals(False)
        self.to_spin.blockSignals(False)
        self.count_spin.blockSignals(False)

    def set_max_steps(self, max_steps: int) -> None:
        m = max(1, max_steps)
        self.from_spin.setMaximum(m)
        self.to_spin.setMaximum(m)


class WideSpectrumParamWidget(QWidget):
    """Compact widget to configure Wide Spectrum step parameters in Custom Sequence."""

    valueChanged = pyqtSignal()

    def __init__(
        self,
        start_nm: float = 800.0,
        end_nm: float = 1050.0,
        overlap_pct: float = 15.0,
        prefix: str = "",
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(4, 1, 4, 1)
        layout.setSpacing(4)

        self.start_spin = QDoubleSpinBox()
        self.start_spin.setRange(100.0, 5000.0)
        self.start_spin.setDecimals(1)
        self.start_spin.setValue(start_nm)
        self.start_spin.setSuffix(" nm")
        self.start_spin.setFixedWidth(82)

        self.end_spin = QDoubleSpinBox()
        self.end_spin.setRange(100.0, 5000.0)
        self.end_spin.setDecimals(1)
        self.end_spin.setValue(end_nm)
        self.end_spin.setSuffix(" nm")
        self.end_spin.setFixedWidth(82)

        self.overlap_spin = QDoubleSpinBox()
        self.overlap_spin.setRange(0.0, 80.0)
        self.overlap_spin.setDecimals(1)
        self.overlap_spin.setValue(overlap_pct)
        self.overlap_spin.setSuffix(" %")
        self.overlap_spin.setFixedWidth(64)

        self.prefix_edit = QLineEdit(prefix)
        self.prefix_edit.setPlaceholderText("prefix")
        self.prefix_edit.setMinimumWidth(70)

        layout.addWidget(self.start_spin)
        layout.addWidget(QLabel("→"))
        layout.addWidget(self.end_spin)
        layout.addWidget(self.overlap_spin)
        layout.addWidget(self.prefix_edit)

        for w in (self.start_spin, self.end_spin, self.overlap_spin):
            w.valueChanged.connect(lambda *_: self.valueChanged.emit())
        self.prefix_edit.textChanged.connect(lambda *_: self.valueChanged.emit())

    def get_values(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "start_nm": float(self.start_spin.value()),
            "end_nm": float(self.end_spin.value()),
            "overlap_pct": float(self.overlap_spin.value()),
        }
        prefix = self.prefix_edit.text().strip()
        if prefix:
            out["prefix"] = prefix
        return out

    def set_values(self, params: dict[str, Any]) -> None:
        if "start_nm" in params:
            self.start_spin.setValue(float(params["start_nm"]))
        if "end_nm" in params:
            self.end_spin.setValue(float(params["end_nm"]))
        if "overlap_pct" in params:
            self.overlap_spin.setValue(float(params["overlap_pct"]))
        if "prefix" in params:
            self.prefix_edit.setText(str(params["prefix"]))


class NumericTableWidgetItem(QTableWidgetItem):
    """QTableWidgetItem that sorts numerically instead of alphabetically when possible."""

    def __lt__(self, other: QTableWidgetItem) -> bool:
        try:
            return float(self.text()) < float(other.text())
        except ValueError:
            return bool(super().__lt__(other))


class ReorderableTableWidget(QTableWidget):
    """
    A QTableWidget subclass that supports drag-and-drop row reordering,
    preserving custom cell widgets.
    """

    order_changed = pyqtSignal()

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._widget_reconnect_callbacks: dict[int, Callable[[], None]] = {}
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        vp = self.viewport()
        if vp is not None:
            vp.setAcceptDrops(True)
        self.setDragDropOverwriteMode(False)
        self.setDragDropMode(QTableWidget.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)

    def set_combo_reconnect_callback(self, column: int, callback: Callable[[], None]) -> None:
        """Register a slot to reconnect when cloning QComboBox widgets in ``column``."""
        self._widget_reconnect_callbacks[column] = callback

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        vp = self.viewport()
        if vp is not None:
            vp.setAcceptDrops(True)

    def dropEvent(self, event: Any) -> None:
        if event.source() != self:
            event.ignore()
            return

        selected_rows = sorted(list(set(index.row() for index in self.selectedIndexes())))
        if not selected_rows:
            event.ignore()
            return

        pos = event.position()
        target_row = self.rowAt(int(pos.y()))

        if target_row == -1:
            target_row = self.rowCount()
        else:
            row_y = self.rowViewportPosition(target_row)
            row_height = self.rowHeight(target_row)
            if pos.y() > row_y + row_height / 2:
                target_row += 1

        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()

        QTimer.singleShot(0, lambda: self.move_rows(selected_rows, target_row))

    def _clone_cell_widget(self, widget: Optional[QWidget], col: int) -> Optional[QWidget]:
        """Clone supported cell widgets during drag-and-drop row moves."""
        if widget is None:
            return None

        if isinstance(widget, QComboBox):
            cloned = QComboBox()
            for i in range(widget.count()):
                cloned.addItem(widget.itemText(i), widget.itemData(i))
            cloned.setCurrentIndex(widget.currentIndex())
            cb = self._widget_reconnect_callbacks.get(col)
            if cb is not None:
                cloned.currentIndexChanged.connect(cb)
            elif col == 1:
                parent = self.parent()
                if parent is not None and hasattr(parent, "_on_custom_action_changed"):
                    cloned.currentIndexChanged.connect(getattr(parent, "_on_custom_action_changed"))
            return cloned

        if isinstance(widget, QDoubleSpinBox):
            cloned_d = QDoubleSpinBox()
            cloned_d.setRange(widget.minimum(), widget.maximum())
            cloned_d.setValue(widget.value())
            cloned_d.setSuffix(widget.suffix())
            cloned_d.setDecimals(widget.decimals())
            cloned_d.setSingleStep(widget.singleStep())
            return cloned_d

        if isinstance(widget, QSpinBox):
            cloned_i = QSpinBox()
            cloned_i.setRange(widget.minimum(), widget.maximum())
            cloned_i.setValue(widget.value())
            cloned_i.setSuffix(widget.suffix())
            cloned_i.setSingleStep(widget.singleStep())
            return cloned_i

        if isinstance(widget, QLabel):
            cloned_l = QLabel(widget.text())
            cloned_l.setStyleSheet(widget.styleSheet())
            return cloned_l

        if isinstance(widget, QLineEdit):
            cloned_e = QLineEdit(widget.text())
            cloned_e.setPlaceholderText(widget.placeholderText())
            return cloned_e

        if isinstance(widget, LoopParamWidget):
            from_s, to_s, cnt = widget.get_values()
            return LoopParamWidget(from_s, to_s, cnt, max_steps=widget.to_spin.maximum())

        return None

    def move_rows(self, source_rows: List[int], target_row: int) -> None:
        was_sorting = self.isSortingEnabled()
        self.setSortingEnabled(False)
        self.blockSignals(True)

        source_rows = sorted(list(set(source_rows)))
        if not source_rows:
            self.blockSignals(False)
            self.setSortingEnabled(was_sorting)
            return

        moved_data: List[List[Tuple[Optional[QTableWidgetItem], Optional[QWidget]]]] = []
        for r in source_rows:
            row_cols: List[Tuple[Optional[QTableWidgetItem], Optional[QWidget]]] = []
            for c in range(self.columnCount()):
                item = self.item(r, c)
                cloned_item = QTableWidgetItem(item) if item is not None else None
                widget = self.cellWidget(r, c)
                cloned_widget = self._clone_cell_widget(widget, c)
                row_cols.append((cloned_item, cloned_widget))
            moved_data.append(row_cols)

        for r in reversed(source_rows):
            self.removeRow(r)

        num_removed_before_target = sum(1 for r in source_rows if r < target_row)
        new_target = target_row - num_removed_before_target
        new_target = max(0, min(new_target, self.rowCount()))

        for i, row_cols in enumerate(moved_data):
            insert_idx = new_target + i
            self.insertRow(insert_idx)
            for c, (item, widget) in enumerate(row_cols):
                if item is not None:
                    self.setItem(insert_idx, c, item)
                if widget is not None:
                    self.setCellWidget(insert_idx, c, widget)

        self.blockSignals(False)
        self.order_changed.emit()
        self.setSortingEnabled(was_sorting)


class MapPreviewWidget(QWidget):
    """
    A small canvas that visualises the mapping scan pattern.
    Draws a bounding rectangle, circle, or quarter circle and marks every point
    that will be visited with a red dot.
    """

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._points: List[Tuple[float, float]] = []
        self._x_min = self._x_max = 0.0
        self._y_min = self._y_max = 0.0
        self._x_start = self._x_end = 0.0
        self._y_start = self._y_end = 0.0
        self._shape = "rectangle"  # "rectangle" | "circle" | "quarter_circle"
        self._diameter = 45.0
        self._selected_index = -1
        self.setMinimumSize(160, 160)
        self.setStyleSheet("background-color: #1a1a2e; border-radius: 6px;")

    def set_selected_index(self, index: int) -> None:
        self._selected_index = index
        self.update()

    def set_data(
        self,
        points: List[Tuple[float, float]],
        x_min: float,
        x_max: float,
        y_min: float,
        y_max: float,
        shape: str = "rectangle",
        diameter: float = 45.0,
        x_start: Optional[float] = None,
        x_end: Optional[float] = None,
        y_start: Optional[float] = None,
        y_end: Optional[float] = None,
    ) -> None:
        self._points = points
        self._x_min = x_min
        self._x_max = x_max
        self._y_min = y_min
        self._y_max = y_max
        self._x_start = x_min if x_start is None else x_start
        self._x_end = x_max if x_end is None else x_end
        self._y_start = y_min if y_start is None else y_start
        self._y_end = y_max if y_end is None else y_end
        self._shape = shape
        self._diameter = diameter
        self.update()

    def clear(self) -> None:
        self._points = []
        self._selected_index = -1
        self.update()

    def paintEvent(self, event: Any) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        margin = 18

        painter.fillRect(0, 0, w, h, QtGui.QColor("#1a1a2e"))

        if not self._points:
            painter.setPen(QtGui.QColor("#555577"))
            font = painter.font()
            font.setPointSize(8)
            painter.setFont(font)
            painter.drawText(
                QtCore.QRect(0, 0, w, h),
                Qt.AlignmentFlag.AlignCenter,
                "No points to visualise",
            )
            painter.end()
            return

        pad_frac = 0.15
        dx = max(self._x_max - self._x_min, 1e-6)
        dy = max(self._y_max - self._y_min, 1e-6)
        side = max(dx, dy) * (1 + pad_frac)
        cx_data = (self._x_min + self._x_max) / 2.0
        cy_data = (self._y_min + self._y_max) / 2.0

        avail_w = w - 2 * margin
        avail_h = h - 2 * margin
        scale = min(avail_w / side, avail_h / side)

        def to_px(x: float, y: float) -> Tuple[float, float]:
            px = margin + avail_w / 2 + (x - cx_data) * scale
            py = margin + avail_h / 2 - (y - cy_data) * scale
            return px, py

        shape_pen = QtGui.QPen(QtGui.QColor("#4a9eff"), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(shape_pen)
        painter.setBrush(QtGui.QBrush(QtGui.QColor(0, 80, 180, 30)))

        if self._shape == "circle":
            r_px = (self._diameter / 2.0) * scale
            c_px, c_py = to_px(cx_data, cy_data)
            painter.drawEllipse(QtCore.QPointF(c_px, c_py), r_px, r_px)
        elif self._shape == "quarter_circle":
            cx_px, cy_px = to_px(self._x_start, self._y_start)
            rx_px = abs(self._x_end - self._x_start) * scale
            ry_px = abs(self._y_end - self._y_start) * scale
            rect = QtCore.QRectF(cx_px - rx_px, cy_px - ry_px, 2 * rx_px, 2 * ry_px)
            start_angle = 0.0 if self._x_end >= self._x_start else 180.0
            sweep = (90.0 if self._y_end >= self._y_start else -90.0) * (
                1.0 if self._x_end >= self._x_start else -1.0
            )
            path = QtGui.QPainterPath(QtCore.QPointF(cx_px, cy_px))
            path.arcTo(rect, start_angle, sweep)
            path.closeSubpath()
            painter.drawPath(path)
        else:
            tl_x, tl_y = to_px(self._x_min, self._y_max)
            br_x, br_y = to_px(self._x_max, self._y_min)
            painter.drawRect(QtCore.QRectF(tl_x, tl_y, br_x - tl_x, br_y - tl_y))

        dot_r = max(1.5, min(3.0, 100.0 / max(len(self._points), 1) ** 0.5))
        painter.setPen(QtGui.QPen(QtGui.QColor("#ff4444"), 1))
        painter.setBrush(QtGui.QBrush(QtGui.QColor("#ff2222")))
        for i, (x, y) in enumerate(self._points):
            if i == self._selected_index:
                continue
            px, py = to_px(x, y)
            painter.drawEllipse(QtCore.QPointF(px, py), dot_r, dot_r)

        if 0 <= self._selected_index < len(self._points):
            x, y = self._points[self._selected_index]
            px, py = to_px(x, y)
            painter.setPen(QtGui.QPen(QtGui.QColor("#ffff00"), 2))
            painter.setBrush(QtGui.QBrush(QtGui.QColor("#ffee00")))
            painter.drawEllipse(QtCore.QPointF(px, py), dot_r * 1.5, dot_r * 1.5)

        painter.setPen(QtGui.QColor("#888899"))
        font = painter.font()
        font.setPointSize(7)
        painter.setFont(font)
        painter.drawText(2, h - 2, f"X:{self._x_min:.1f}")
        painter.drawText(w - 45, h - 2, f"X:{self._x_max:.1f}")
        painter.drawText(2, margin - 2, f"Y:{self._y_max:.1f}")
        painter.drawText(2, h - margin + 10, f"Y:{self._y_min:.1f}")

        painter.end()
