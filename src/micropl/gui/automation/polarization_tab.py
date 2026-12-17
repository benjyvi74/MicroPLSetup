"""
Polarization Angle Series Editor tab for AutomationPanel.
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from ...qt import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    Qt,
)
from ...hardware.manager import HardwareManager
from .helpers import (
    add_import_export_buttons,
    build_table_toolbar_buttons,
    export_json_sequence,
    import_json_sequence,
    reindex_step_column,
    remove_selected_table_rows,
)
from .widgets import ReorderableTableWidget


class PolarizationSeriesTab(QGroupBox):
    """Controls for creating and running an automated rotation-stage polarization sweep."""

    def __init__(
        self,
        hw: HardwareManager,
        on_run_clicked: Callable[[], None],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Polarization Sequence Editor", parent)
        self.hw = hw
        self._on_run_clicked = on_run_clicked
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        self.pol_seq_table = ReorderableTableWidget()
        table_toolbar = build_table_toolbar_buttons(
            on_add=self._on_add_pol_step,
            on_remove=self._on_remove_pol_step,
            on_clear=lambda: self.pol_seq_table.setRowCount(0),
        )
        table_toolbar.addSpacing(12)
        table_toolbar.addWidget(QLabel("Stage:"))
        self.pol_device_combo = QComboBox()
        self.pol_device_combo.setFixedWidth(160)
        table_toolbar.addWidget(self.pol_device_combo)

        table_toolbar.addSpacing(12)
        table_toolbar.addWidget(QLabel("Detector:"))
        self.pol_detector_combo = QComboBox()
        self.pol_detector_combo.setFixedWidth(180)
        self.pol_detector_combo.currentIndexChanged.connect(self._on_detector_changed)
        table_toolbar.addWidget(self.pol_detector_combo)

        self.refresh_polarization_devices()
        if self.hw.service:
            self.hw.service.hw_config_changed.connect(self.refresh_polarization_devices)

        table_toolbar.addStretch()
        layout.addLayout(table_toolbar)

        # Sweep Generator
        gen_group = QGroupBox("Sweep Generator")
        gen_group.setStyleSheet("QGroupBox { font-weight: normal; }")
        gen_grid = QGridLayout()
        gen_grid.setContentsMargins(10, 8, 10, 8)
        gen_grid.setVerticalSpacing(6)
        gen_grid.setHorizontalSpacing(16)
        gen_group.setLayout(gen_grid)

        gen_grid.addWidget(QLabel("Start:"), 0, 0)
        self.pol_start_spin = QDoubleSpinBox()
        self.pol_start_spin.setRange(-360.0, 360.0)
        self.pol_start_spin.setDecimals(2)
        self.pol_start_spin.setValue(0.0)
        self.pol_start_spin.setSuffix(" °")
        self.pol_start_spin.setFixedSize(85, 24)
        gen_grid.addWidget(self.pol_start_spin, 0, 1)

        gen_grid.addWidget(QLabel("End:"), 1, 0)
        self.pol_end_spin = QDoubleSpinBox()
        self.pol_end_spin.setRange(-360.0, 360.0)
        self.pol_end_spin.setDecimals(2)
        self.pol_end_spin.setValue(180.0)
        self.pol_end_spin.setSuffix(" °")
        self.pol_end_spin.setFixedSize(85, 24)
        gen_grid.addWidget(self.pol_end_spin, 1, 1)

        pol_opts_layout = QHBoxLayout()
        pol_opts_layout.setSpacing(6)
        self.pol_mode_count_radio = QRadioButton("Number of values:")
        self.pol_mode_count_radio.setChecked(True)
        pol_opts_layout.addWidget(self.pol_mode_count_radio)

        self.pol_steps_spin = QSpinBox()
        self.pol_steps_spin.setRange(2, 360)
        self.pol_steps_spin.setValue(10)
        self.pol_steps_spin.setFixedWidth(55)
        pol_opts_layout.addWidget(self.pol_steps_spin)

        pol_opts_layout.addSpacing(16)
        self.pol_mode_step_radio = QRadioButton("Step size:")
        pol_opts_layout.addWidget(self.pol_mode_step_radio)

        self.pol_step_size_spin = QDoubleSpinBox()
        self.pol_step_size_spin.setRange(0.01, 360.0)
        self.pol_step_size_spin.setDecimals(2)
        self.pol_step_size_spin.setValue(15.0)
        self.pol_step_size_spin.setSuffix(" °")
        self.pol_step_size_spin.setFixedWidth(85)
        self.pol_step_size_spin.setEnabled(False)
        pol_opts_layout.addWidget(self.pol_step_size_spin)

        self.pol_mode_count_radio.toggled.connect(self._on_pol_sweep_mode_changed)

        pol_opts_layout.addSpacing(16)
        gen_btn = QPushButton("Generate")
        gen_btn.setFixedWidth(90)
        gen_btn.clicked.connect(self._on_generate_pol_sweep)
        pol_opts_layout.addWidget(gen_btn)
        pol_opts_layout.addStretch()

        gen_grid.addLayout(pol_opts_layout, 0, 2, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        gen_grid.setColumnStretch(2, 1)
        layout.addWidget(gen_group)

        # Table
        self.pol_seq_table.setColumnCount(2)
        self.pol_seq_table.setHorizontalHeaderLabels(["Step #", "Angle (°)"])
        self.pol_seq_table.order_changed.connect(self._reindex_pol_steps)
        pol_header = self.pol_seq_table.horizontalHeader()
        if pol_header is not None:
            pol_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.pol_seq_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.pol_seq_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        layout.addWidget(self.pol_seq_table)

        # Parameters & Run
        param_layout = QHBoxLayout()
        param_layout.addWidget(QLabel("Stabilization Delay:"))
        self.pol_stab_spin = QDoubleSpinBox()
        self.pol_stab_spin.setRange(0, 60)
        self.pol_stab_spin.setValue(1.0)
        self.pol_stab_spin.setSuffix(" s")
        self.pol_stab_spin.setFixedWidth(80)
        param_layout.addWidget(self.pol_stab_spin)
        param_layout.addSpacing(12)
        self.pol_wide_chk = QCheckBox("Wide Spectrum")
        self.pol_wide_chk.setToolTip("Acquire a stitched wide-range spectrum (from Wide Spectrum tab) at each angle step")
        param_layout.addWidget(self.pol_wide_chk)
        param_layout.addStretch()

        self.pol_import_btn, self.pol_export_btn = add_import_export_buttons(
            param_layout,
            self._on_import_sequence,
            self._on_export_sequence,
        )

        self.pol_run_btn = QPushButton("START POLARIZATION SERIES")
        self.pol_run_btn.setFixedWidth(190)
        self.pol_run_btn.clicked.connect(self._on_run_clicked)
        self.pol_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.pol_run_btn.hide()
        param_layout.addWidget(self.pol_run_btn)
        layout.addLayout(param_layout)

    def refresh_polarization_devices(self) -> None:
        if not hasattr(self, "pol_device_combo"):
            return
        current_id = self.pol_device_combo.currentData()
        self.pol_device_combo.blockSignals(True)
        self.pol_device_combo.clear()

        accessories = self.hw.config.get("hardware", {}).get("accessories", [])
        rotators = [
            acc
            for acc in accessories
            if acc.get("driver") == "kdc101"
            and (acc.get("scale") == "PRM1-Z8" or acc.get("id") in ("hwp1", "hwp2", "polarizer"))
        ]
        enabled_rotators = [acc for acc in rotators if acc.get("enabled", True)]
        for acc in (enabled_rotators or rotators):
            acc_id = str(acc.get("id", ""))
            self.pol_device_combo.addItem(str(acc.get("name", acc_id)), acc_id)

        if current_id is not None:
            idx = self.pol_device_combo.findData(current_id)
            if idx >= 0:
                self.pol_device_combo.setCurrentIndex(idx)
        self.pol_device_combo.blockSignals(False)
        self.refresh_polarization_detectors()

    def refresh_polarization_detectors(self) -> None:
        if not hasattr(self, "pol_detector_combo"):
            return
        current_data = self.pol_detector_combo.currentData()
        self.pol_detector_combo.blockSignals(True)
        self.pol_detector_combo.clear()

        hw_cfg = self.hw.config.get("hardware", {})
        cameras = hw_cfg.get("cameras", [])
        enabled_cams = [c for c in cameras if c.get("enabled", False)]
        default_spec_idx = -1
        for cam in (enabled_cams or cameras):
            cam_id = str(cam.get("id", ""))
            self.pol_detector_combo.addItem(str(cam.get("name", cam_id)), f"camera:{cam_id}")
            if default_spec_idx < 0 and cam.get("role") == "spectroscopy":
                default_spec_idx = self.pol_detector_combo.count() - 1

        accessories = hw_cfg.get("accessories", [])
        pms = [acc for acc in accessories if acc.get("driver") == "pm100"]
        enabled_pms = [acc for acc in pms if acc.get("enabled", True)]
        for pm in (enabled_pms or pms):
            pm_id = str(pm.get("id", ""))
            self.pol_detector_combo.addItem(str(pm.get("name", pm_id)), f"power_meter:{pm_id}")

        if current_data is not None:
            idx = self.pol_detector_combo.findData(current_data)
            if idx >= 0:
                self.pol_detector_combo.setCurrentIndex(idx)
        elif default_spec_idx >= 0:
            self.pol_detector_combo.setCurrentIndex(default_spec_idx)
        self.pol_detector_combo.blockSignals(False)
        self._on_detector_changed()

    def _on_detector_changed(self) -> None:
        if not hasattr(self, "pol_wide_chk"):
            return
        det_type, _ = self.get_polarization_detector()
        is_cam = det_type == "camera"
        if not is_cam:
            self.pol_wide_chk.setChecked(False)
        self.pol_wide_chk.setEnabled(is_cam)
        self.pol_wide_chk.setToolTip(
            "Acquire a stitched wide-range spectrum (from Wide Spectrum tab) at each angle step"
            if is_cam
            else "Wide Spectrum requires a camera detector"
        )

    def get_polarization_series_steps(self) -> List[float]:
        angles: List[float] = []
        for r in range(self.pol_seq_table.rowCount()):
            spin = self.pol_seq_table.cellWidget(r, 1)
            if isinstance(spin, QDoubleSpinBox):
                angles.append(float(spin.value()))
        return angles

    def get_polarization_device_id(self) -> str:
        return str(self.pol_device_combo.currentData() or "hwp1")

    def get_polarization_device_name(self) -> str:
        return str(self.pol_device_combo.currentText())

    def get_polarization_detector(self) -> Tuple[str, str]:
        data = self.pol_detector_combo.currentData()
        if isinstance(data, str) and ":" in data:
            det_type, det_id = data.split(":", 1)
            return det_type, det_id
        return "camera", ""

    def get_polarization_detector_name(self) -> str:
        return str(self.pol_detector_combo.currentText())

    def get_pol_stabilization_delay(self) -> float:
        return float(self.pol_stab_spin.value())

    @staticmethod
    def _create_angle_spinbox(value: float = 0.0) -> QDoubleSpinBox:
        spin = QDoubleSpinBox()
        spin.setRange(-360.0, 360.0)
        spin.setDecimals(2)
        spin.setValue(value)
        spin.setSuffix(" °")
        return spin

    def _on_pol_sweep_mode_changed(self, is_count_mode: bool) -> None:
        self.pol_steps_spin.setEnabled(is_count_mode)
        self.pol_step_size_spin.setEnabled(not is_count_mode)

    def _on_generate_pol_sweep(self) -> None:
        start_a = self.pol_start_spin.value()
        end_a = self.pol_end_spin.value()

        if self.pol_mode_count_radio.isChecked():
            steps = self.pol_steps_spin.value()
            angles: np.ndarray[Any, np.dtype[Any]] = np.linspace(start_a, end_a, steps)
        else:
            step_size = self.pol_step_size_spin.value()
            if abs(end_a - start_a) < 1e-9:
                angles = np.array([start_a], dtype=float)
            else:
                signed_step = step_size if end_a >= start_a else -step_size
                count = int(np.floor(abs(end_a - start_a) / step_size + 1e-9)) + 1
                angles = start_a + np.arange(count, dtype=float) * signed_step

        self._populate_angle_rows([float(a) for a in angles])

    def _populate_angle_rows(self, angles: List[float]) -> None:
        self.pol_seq_table.setRowCount(0)
        self.pol_seq_table.setSortingEnabled(False)
        self.pol_seq_table.blockSignals(True)
        try:
            for i, angle in enumerate(angles):
                row = self.pol_seq_table.rowCount()
                self.pol_seq_table.insertRow(row)

                step_item = QTableWidgetItem(str(i + 1))
                step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.pol_seq_table.setItem(row, 0, step_item)
                self.pol_seq_table.setCellWidget(row, 1, self._create_angle_spinbox(angle))
        finally:
            self.pol_seq_table.blockSignals(False)
        self.pol_seq_table.setSortingEnabled(True)

    def _on_add_pol_step(self) -> None:
        row = self.pol_seq_table.currentRow()
        row = self.pol_seq_table.rowCount() if row < 0 else row + 1

        self.pol_seq_table.setSortingEnabled(False)
        self.pol_seq_table.insertRow(row)

        step_item = QTableWidgetItem()
        step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.pol_seq_table.setItem(row, 0, step_item)
        self.pol_seq_table.setCellWidget(row, 1, self._create_angle_spinbox(0.0))

        self._reindex_pol_steps()
        self.pol_seq_table.setSortingEnabled(True)

    def _on_remove_pol_step(self) -> None:
        remove_selected_table_rows(self.pol_seq_table, reindex_fn=self._reindex_pol_steps, fallback_last=True)

    def _reindex_pol_steps(self) -> None:
        reindex_step_column(self.pol_seq_table, offset=1, editable=False)

    def _on_export_sequence(self) -> None:
        export_json_sequence(self, "Export Polarization Sequence", self.export_state())

    def _on_import_sequence(self) -> None:
        state = import_json_sequence(self, "Import Polarization Sequence")
        if state is not None:
            self.import_state(state)

    def export_state(self) -> Dict[str, Any]:
        det_type, det_id = self.get_polarization_detector()
        return {
            "device_id": self.get_polarization_device_id(),
            "detector_type": det_type,
            "detector_id": det_id,
            "start_angle": float(self.pol_start_spin.value()),
            "end_angle": float(self.pol_end_spin.value()),
            "mode": "count" if self.pol_mode_count_radio.isChecked() else "step",
            "num_steps": int(self.pol_steps_spin.value()),
            "step_size": float(self.pol_step_size_spin.value()),
            "stabilization_delay": float(self.pol_stab_spin.value()),
            "wide_spectrum": bool(self.pol_wide_chk.isChecked()),
            "steps": self.get_polarization_series_steps(),
        }

    def import_state(self, state: Dict[str, Any]) -> None:
        self.refresh_polarization_devices()
        if "device_id" in state:
            idx = self.pol_device_combo.findData(state["device_id"])
            if idx >= 0:
                self.pol_device_combo.setCurrentIndex(idx)
        if "detector_type" in state and "detector_id" in state:
            d_idx = self.pol_detector_combo.findData(f"{state['detector_type']}:{state['detector_id']}")
            if d_idx >= 0:
                self.pol_detector_combo.setCurrentIndex(d_idx)
        self._on_detector_changed()
        if "start_angle" in state:
            self.pol_start_spin.setValue(float(state["start_angle"]))
        if "end_angle" in state:
            self.pol_end_spin.setValue(float(state["end_angle"]))
        if state.get("mode") == "step":
            self.pol_mode_step_radio.setChecked(True)
        elif state.get("mode") == "count":
            self.pol_mode_count_radio.setChecked(True)
        if "num_steps" in state:
            self.pol_steps_spin.setValue(int(state["num_steps"]))
        if "step_size" in state:
            self.pol_step_size_spin.setValue(float(state["step_size"]))
        if "stabilization_delay" in state:
            self.pol_stab_spin.setValue(float(state["stabilization_delay"]))
        if "wide_spectrum" in state:
            self.pol_wide_chk.setChecked(bool(state["wide_spectrum"]))
        if "steps" in state:
            self._populate_angle_rows([float(a) for a in state["steps"]])
