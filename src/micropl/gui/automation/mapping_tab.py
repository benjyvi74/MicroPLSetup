"""
XY Spatial Mapping Sequence Editor tab for AutomationPanel.
"""

from __future__ import annotations

import logging
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from ...qt import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTimer,
    QVBoxLayout,
    QWidget,
    Qt,
)
from ...hardware.manager import HardwareManager
from .helpers import (
    add_import_export_buttons,
    export_json_sequence,
    import_json_sequence,
)
from .widgets import MapPreviewWidget, NumericTableWidgetItem

logger = logging.getLogger(__name__)


class XYMappingTab(QGroupBox):
    """Controls for configuring and previewing an XY stage mapping scan."""

    def __init__(
        self,
        hw: HardwareManager,
        on_run_clicked: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("XY Spatial Mapping Sequence Editor", parent)
        self.hw = hw
        self._on_run_clicked = on_run_clicked
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        max_limit = self.get_stage_physical_limit() - 5.0

        grid_group = QGroupBox("Grid Settings")
        grid_group.setStyleSheet("QGroupBox { font-weight: normal; }")
        grid_layout = QHBoxLayout()
        grid_group.setLayout(grid_layout)

        # Shape Selection
        shape_container = QWidget()
        shape_vlayout = QVBoxLayout(shape_container)
        shape_vlayout.setContentsMargins(0, 0, 0, 0)
        shape_vlayout.setSpacing(5)

        shape_row1 = QHBoxLayout()
        shape_row1.addWidget(QLabel("Scan Shape:"))
        self.map_shape_combo = QComboBox()
        self.map_shape_combo.addItems(["Rectangle", "Circle", "Quarter Circle"])
        self.map_shape_combo.setFixedWidth(180)
        shape_row1.addWidget(self.map_shape_combo)
        shape_row1.addStretch()
        shape_vlayout.addLayout(shape_row1)

        shape_row2 = QHBoxLayout()
        self.map_diameter_label = QLabel("Diameter:")
        self.map_diameter_spin = QDoubleSpinBox()
        self.map_diameter_spin.setRange(0.1, max_limit)
        self.map_diameter_spin.setValue(max_limit)
        self.map_diameter_spin.setSingleStep(1.0)
        self.map_diameter_spin.setSuffix(" mm")
        self.map_diameter_spin.setFixedWidth(100)
        for w in (self.map_diameter_label, self.map_diameter_spin):
            sp = w.sizePolicy()
            sp.setRetainSizeWhenHidden(True)
            w.setSizePolicy(sp)
        shape_row2.addWidget(self.map_diameter_label)
        shape_row2.addWidget(self.map_diameter_spin)
        shape_row2.addStretch()
        shape_vlayout.addLayout(shape_row2)

        self.map_shape_combo.currentIndexChanged.connect(self._on_map_shape_changed)
        grid_layout.addWidget(shape_container)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.VLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        grid_layout.addWidget(line)

        # Range Controls
        range_container = QWidget()
        range_vlayout = QVBoxLayout(range_container)
        range_vlayout.setContentsMargins(0, 0, 0, 0)
        range_vlayout.setSpacing(5)

        x_row = QHBoxLayout()
        x_lbl = QLabel("X range:")
        x_lbl.setFixedWidth(60)
        x_row.addWidget(x_lbl)
        self.map_x_start = QDoubleSpinBox()
        self.map_x_start.setRange(0.0, max_limit)
        self.map_x_start.setKeyboardTracking(False)
        self.map_x_start.setSuffix(" mm")
        self.map_x_start.setFixedWidth(85)
        x_row.addWidget(self.map_x_start)
        x_row.addWidget(QLabel("to"))
        self.map_x_end = QDoubleSpinBox()
        self.map_x_end.setRange(0.0, max_limit)
        self.map_x_end.setKeyboardTracking(False)
        self.map_x_end.setSuffix(" mm")
        self.map_x_end.setFixedWidth(85)
        x_row.addWidget(self.map_x_end)
        x_row.addSpacing(10)
        x_row.addWidget(QLabel("Step:"))
        self.map_x_step = QDoubleSpinBox()
        self.map_x_step.setRange(0.001, max_limit)
        self.map_x_step.setValue(5.0)
        self.map_x_step.setSingleStep(1.0)
        self.map_x_step.setSuffix(" mm")
        self.map_x_step.setFixedWidth(85)
        x_row.addWidget(self.map_x_step)
        x_row.addStretch()
        range_vlayout.addLayout(x_row)

        y_row = QHBoxLayout()
        y_lbl = QLabel("Y range:")
        y_lbl.setFixedWidth(60)
        y_row.addWidget(y_lbl)
        self.map_y_start = QDoubleSpinBox()
        self.map_y_start.setRange(0.0, max_limit)
        self.map_y_start.setKeyboardTracking(False)
        self.map_y_start.setSuffix(" mm")
        self.map_y_start.setFixedWidth(85)
        y_row.addWidget(self.map_y_start)
        y_row.addWidget(QLabel("to"))
        self.map_y_end = QDoubleSpinBox()
        self.map_y_end.setRange(0.0, max_limit)
        self.map_y_end.setKeyboardTracking(False)
        self.map_y_end.setSuffix(" mm")
        self.map_y_end.setFixedWidth(85)
        y_row.addWidget(self.map_y_end)
        y_row.addSpacing(10)
        x_row_lbl = QLabel("Step:")
        y_row.addWidget(x_row_lbl)
        self.map_y_step = QDoubleSpinBox()
        self.map_y_step.setRange(0.001, max_limit)
        self.map_y_step.setValue(5.0)
        self.map_y_step.setSingleStep(1.0)
        self.map_y_step.setSuffix(" mm")
        self.map_y_step.setFixedWidth(85)
        y_row.addWidget(self.map_y_step)
        y_row.addStretch()
        range_vlayout.addLayout(y_row)

        grid_layout.addWidget(range_container)
        grid_layout.setStretch(0, 1)
        grid_layout.setStretch(2, 2)
        layout.addWidget(grid_group)

        # Table + Preview Splitter
        content_splitter = QSplitter(Qt.Orientation.Horizontal)
        content_splitter.setChildrenCollapsible(False)

        self.map_table = QTableWidget()
        self.map_table.setColumnCount(3)
        self.map_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.map_table.setHorizontalHeaderLabels(["Idx", "X (mm)", "Y (mm)"])
        map_header = self.map_table.horizontalHeader()
        if map_header is not None:
            map_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.map_table.setMinimumWidth(200)
        content_splitter.addWidget(self.map_table)

        self.map_preview = MapPreviewWidget()
        self.map_preview.setMinimumWidth(200)
        self.map_preview.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        content_splitter.addWidget(self.map_preview)
        content_splitter.setStretchFactor(0, 2)
        content_splitter.setStretchFactor(1, 1)
        layout.addWidget(content_splitter)

        self.map_x_start.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_x_end.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_x_step.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_y_start.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_y_end.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_y_step.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_diameter_spin.valueChanged.connect(self.update_map_spinbox_limits)
        self.map_diameter_spin.valueChanged.connect(lambda _: self.on_generate_map())
        self.map_table.itemSelectionChanged.connect(self._on_map_table_selection_changed)

        if self.hw.service:
            self.hw.service.stage_zero_offset_changed.connect(self.update_map_spinbox_limits)
            self.hw.service.hw_config_changed.connect(self.update_map_spinbox_limits)
        self.update_map_spinbox_limits()

        # Controls
        ctrl_layout = QHBoxLayout()
        ctrl_layout.addWidget(QLabel("Stabilization Delay:"))
        self.map_stab_spin = QDoubleSpinBox()
        self.map_stab_spin.setRange(0, 10)
        self.map_stab_spin.setValue(1.0)
        self.map_stab_spin.setSuffix(" s")
        self.map_stab_spin.setFixedWidth(80)
        ctrl_layout.addWidget(self.map_stab_spin)
        ctrl_layout.addSpacing(12)
        self.map_wide_chk = QCheckBox("Wide Spectrum")
        self.map_wide_chk.setToolTip("Acquire a stitched wide-range spectrum (from Wide Spectrum tab) at each XY map point")
        ctrl_layout.addWidget(self.map_wide_chk)
        ctrl_layout.addStretch()

        self.map_import_btn, self.map_export_btn = add_import_export_buttons(
            ctrl_layout,
            self._on_import_sequence,
            self._on_export_sequence,
        )

        self.map_run_btn = QPushButton("START MAPPING")
        self.map_run_btn.setFixedWidth(160)
        self.map_run_btn.clicked.connect(self._on_run_clicked)
        self.map_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.map_run_btn.hide()
        ctrl_layout.addWidget(self.map_run_btn)
        layout.addLayout(ctrl_layout)

        self.map_diameter_label.setVisible(False)
        self.map_diameter_spin.setVisible(False)
        QTimer.singleShot(0, self.on_generate_map)

    def _on_map_shape_changed(self) -> None:
        is_circle = self.map_shape_combo.currentText() == "Circle"
        self.map_diameter_label.setVisible(is_circle)
        self.map_diameter_spin.setVisible(is_circle)
        self.update_map_spinbox_limits()
        self.on_generate_map()

    def get_stage_physical_limit(self) -> float:
        hw_cfg = self.hw.config.get("hardware", {}).get("accessories", [])
        stage_cfg = next((c for c in hw_cfg if c.get("id") in ("stage_x", "stage_y")), None)
        if stage_cfg:
            return float(stage_cfg.get("physical_limit", 50.0))
        return 50.0

    def update_map_spinbox_limits(self) -> None:
        phys_limit = self.get_stage_physical_limit()
        cfg_x = self.hw.get_accessory_config("stage_x") or {}
        cfg_y = self.hw.get_accessory_config("stage_y") or {}
        x_offset = (
            float(getattr(self.hw.stage_x, "zero_offset", cfg_x.get("zero_offset", 0.0)))
            if self.hw.stage_x
            else float(cfg_x.get("zero_offset", 0.0))
        )
        y_offset = (
            float(getattr(self.hw.stage_y, "zero_offset", cfg_y.get("zero_offset", 0.0)))
            if self.hw.stage_y
            else float(cfg_y.get("zero_offset", 0.0))
        )
        x_invert = (
            bool(getattr(self.hw.stage_x, "invert", cfg_x.get("invert", False)))
            if self.hw.stage_x
            else bool(cfg_x.get("invert", False))
        )
        y_invert = (
            bool(getattr(self.hw.stage_y, "invert", cfg_y.get("invert", False)))
            if self.hw.stage_y
            else bool(cfg_y.get("invert", False))
        )

        x_min, x_max = (-phys_limit - x_offset, -x_offset) if x_invert else (-x_offset, phys_limit - x_offset)
        y_min, y_max = (-phys_limit - y_offset, -y_offset) if y_invert else (-y_offset, phys_limit - y_offset)

        if self.map_shape_combo.currentText() == "Circle":
            radius = self.map_diameter_spin.value() / 2.0
            x_min, x_max = max(x_min, -radius), min(x_max, radius)
            y_min, y_max = max(y_min, -radius), min(y_max, radius)
            if x_min > x_max:
                x_min = x_max = 0.0
            if y_min > y_max:
                y_min = y_max = 0.0

        self.map_x_start.setRange(x_min, x_max)
        self.map_x_end.setRange(x_min, x_max)
        self.map_y_start.setRange(y_min, y_max)
        self.map_y_end.setRange(y_min, y_max)

    def _on_map_table_selection_changed(self) -> None:
        selected = self.map_table.selectedItems()
        if selected:
            self.map_preview.set_selected_index(selected[0].row())
        else:
            self.map_preview.set_selected_index(-1)

    def on_generate_map(self) -> None:
        x_step = self.map_x_step.value()
        y_step = self.map_y_step.value()
        if x_step <= 1e-6 or y_step <= 1e-6:
            return

        x_start = self.map_x_start.value()
        x_end = self.map_x_end.value()
        y_start = self.map_y_start.value()
        y_end = self.map_y_end.value()

        xs = (
            np.arange(x_start, x_end + x_step / 10.0, x_step)
            if x_start <= x_end
            else np.arange(x_start, x_end - x_step / 10.0, -x_step)
        )
        ys = (
            np.arange(y_start, y_end + y_step / 10.0, y_step)
            if y_start <= y_end
            else np.arange(y_start, y_end - y_step / 10.0, -y_step)
        )

        points: List[Tuple[float, float]] = []
        shape_text = self.map_shape_combo.currentText()
        is_circle = shape_text == "Circle"
        is_quarter = shape_text == "Quarter Circle"
        if is_circle:
            radius = self.map_diameter_spin.value() / 2.0
            for y in ys:
                for x in xs:
                    if np.sqrt(x**2 + y**2) <= radius + 1e-6:
                        points.append((float(x), float(y)))
        elif is_quarter:
            rx = max(abs(x_end - x_start), 1e-9)
            ry = max(abs(y_end - y_start), 1e-9)
            for y in ys:
                for x in xs:
                    if ((x - x_start) / rx) ** 2 + ((y - y_start) / ry) ** 2 <= 1.0 + 1e-6:
                        points.append((float(x), float(y)))
        else:
            for y in ys:
                for x in xs:
                    points.append((float(x), float(y)))

        if len(points) > 5000:
            self.map_table.setRowCount(0)
            self.map_preview.clear()
            return

        self.map_table.setRowCount(0)
        self.map_table.setSortingEnabled(False)
        for idx, (pt_x, pt_y) in enumerate(points, start=1):
            row = self.map_table.rowCount()
            self.map_table.insertRow(row)
            self.map_table.setItem(row, 0, NumericTableWidgetItem(str(idx)))
            self.map_table.setItem(row, 1, NumericTableWidgetItem(f"{pt_x:.3f}"))
            self.map_table.setItem(row, 2, NumericTableWidgetItem(f"{pt_y:.3f}"))
        self.map_table.setSortingEnabled(True)

        if is_circle:
            radius_f = float(self.map_diameter_spin.value()) / 2.0
            preview_x_min, preview_x_max = -radius_f, radius_f
            preview_y_min, preview_y_max = -radius_f, radius_f
        else:
            preview_x_min = min(x_start, x_end)
            preview_x_max = max(x_start, x_end)
            preview_y_min = min(y_start, y_end)
            preview_y_max = max(y_start, y_end)

        preview_shape = "circle" if is_circle else ("quarter_circle" if is_quarter else "rectangle")
        self.map_preview.set_data(
            points,
            x_min=preview_x_min,
            x_max=preview_x_max,
            y_min=preview_y_min,
            y_max=preview_y_max,
            shape=preview_shape,
            diameter=self.map_diameter_spin.value() if is_circle else 0.0,
            x_start=x_start,
            x_end=x_end,
            y_start=y_start,
            y_end=y_end,
        )

    def get_mapping_points(self) -> List[Tuple[float, float]]:
        points: List[Tuple[float, float]] = []
        for row in range(self.map_table.rowCount()):
            x_item = self.map_table.item(row, 1)
            y_item = self.map_table.item(row, 2)
            if x_item is not None and y_item is not None:
                try:
                    points.append((float(x_item.text()), float(y_item.text())))
                except ValueError:
                    logger.error(f"Invalid coordinate values at row {row}: X='{x_item.text()}', Y='{y_item.text()}'")
        return points

    def _on_export_sequence(self) -> None:
        export_json_sequence(self, "Export XY Mapping Sequence", self.export_state())

    def _on_import_sequence(self) -> None:
        state = import_json_sequence(self, "Import XY Mapping Sequence")
        if state is not None:
            self.import_state(state)

    def export_state(self) -> Dict[str, Any]:
        return {
            "shape": self.map_shape_combo.currentText(),
            "diameter_mm": float(self.map_diameter_spin.value()),
            "x_start": float(self.map_x_start.value()),
            "x_end": float(self.map_x_end.value()),
            "x_step": float(self.map_x_step.value()),
            "y_start": float(self.map_y_start.value()),
            "y_end": float(self.map_y_end.value()),
            "y_step": float(self.map_y_step.value()),
            "stabilization_delay": float(self.map_stab_spin.value()),
            "wide_spectrum": bool(self.map_wide_chk.isChecked()),
        }

    def import_state(self, state: Dict[str, Any]) -> None:
        self.update_map_spinbox_limits()
        widgets = (
            self.map_shape_combo,
            self.map_diameter_spin,
            self.map_x_start,
            self.map_x_end,
            self.map_x_step,
            self.map_y_start,
            self.map_y_end,
            self.map_y_step,
        )
        for w in widgets:
            w.blockSignals(True)
        try:
            if "shape" in state:
                self.map_shape_combo.setCurrentText(str(state["shape"]))
                is_circle = self.map_shape_combo.currentText() == "Circle"
                self.map_diameter_label.setVisible(is_circle)
                self.map_diameter_spin.setVisible(is_circle)
            if "diameter_mm" in state:
                self.map_diameter_spin.setValue(float(state["diameter_mm"]))
            self.update_map_spinbox_limits()
            if "x_start" in state:
                self.map_x_start.setValue(float(state["x_start"]))
            if "x_end" in state:
                self.map_x_end.setValue(float(state["x_end"]))
            if "x_step" in state:
                self.map_x_step.setValue(float(state["x_step"]))
            if "y_start" in state:
                self.map_y_start.setValue(float(state["y_start"]))
            if "y_end" in state:
                self.map_y_end.setValue(float(state["y_end"]))
            if "y_step" in state:
                self.map_y_step.setValue(float(state["y_step"]))
            if "stabilization_delay" in state:
                self.map_stab_spin.setValue(float(state["stabilization_delay"]))
            if "wide_spectrum" in state:
                self.map_wide_chk.setChecked(bool(state["wide_spectrum"]))
        finally:
            for w in widgets:
                w.blockSignals(False)
        self.on_generate_map()
