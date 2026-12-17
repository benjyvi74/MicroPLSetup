"""
Power Series Sequence Editor tab for AutomationPanel.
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
    QMessageBox,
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
    POWER_UNIT_MULTIPLIERS,
    add_import_export_buttons,
    build_table_toolbar_buttons,
    export_json_sequence,
    import_json_sequence,
    populate_power_combo,
    reindex_step_column,
    remove_selected_table_rows,
    select_nearest_power_in_combo,
)
from .widgets import ReorderableTableWidget


class PowerSeriesTab(QGroupBox):
    """Controls for creating and running an automated optical power sweep."""

    def __init__(
        self,
        hw: HardwareManager,
        on_run_clicked: Callable[[], None],
        parent: Optional[QWidget] = None,
        ensure_powers_cb: Optional[Callable[[List[float]], Any]] = None,
    ) -> None:
        super().__init__("Power Series Sequence Editor", parent)
        self.hw = hw
        self._on_run_clicked = on_run_clicked
        self._ensure_powers_cb = ensure_powers_cb
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        self.power_table = ReorderableTableWidget()
        table_toolbar = build_table_toolbar_buttons(
            on_add=self._on_add_power_step,
            on_remove=self._on_remove_power_step,
            on_clear=lambda: self.power_table.setRowCount(0),
        )
        table_toolbar.addStretch()
        layout.addLayout(table_toolbar)

        # Generator Tool
        gen_group = QGroupBox("Sweep Generator")
        gen_group.setStyleSheet("QGroupBox { font-weight: normal; }")
        gen_grid = QGridLayout()
        gen_grid.setContentsMargins(10, 8, 10, 8)
        gen_grid.setVerticalSpacing(6)
        gen_grid.setHorizontalSpacing(16)
        gen_group.setLayout(gen_grid)

        gen_grid.addWidget(QLabel("Start:"), 0, 0)
        self.ps_start_combo = QComboBox()
        self.ps_start_combo.setFixedSize(110, 24)
        gen_grid.addWidget(self.ps_start_combo, 0, 1)

        gen_grid.addWidget(QLabel("End:"), 1, 0)
        self.ps_end_combo = QComboBox()
        self.ps_end_combo.setFixedSize(110, 24)
        gen_grid.addWidget(self.ps_end_combo, 1, 1)

        ps_opts_layout = QHBoxLayout()
        ps_opts_layout.setSpacing(6)
        self.ps_mode_count_radio = QRadioButton("Number of values:")
        self.ps_mode_count_radio.setChecked(True)
        ps_opts_layout.addWidget(self.ps_mode_count_radio)

        self.ps_steps_spin = QSpinBox()
        self.ps_steps_spin.setRange(2, 100)
        self.ps_steps_spin.setValue(10)
        self.ps_steps_spin.setFixedWidth(55)
        ps_opts_layout.addWidget(self.ps_steps_spin)

        ps_opts_layout.addSpacing(16)
        self.ps_mode_step_radio = QRadioButton("Step size:")
        ps_opts_layout.addWidget(self.ps_mode_step_radio)

        self.ps_step_size_spin = QDoubleSpinBox()
        self.ps_step_size_spin.setRange(0.01, 10000.0)
        self.ps_step_size_spin.setDecimals(2)
        self.ps_step_size_spin.setValue(10.0)
        self.ps_step_size_spin.setFixedWidth(70)
        self.ps_step_size_spin.setEnabled(False)
        ps_opts_layout.addWidget(self.ps_step_size_spin)

        self.ps_step_unit_combo = QComboBox()
        self.ps_step_unit_combo.addItems(["nW", "µW", "mW"])
        self.ps_step_unit_combo.setCurrentText("µW")
        self.ps_step_unit_combo.setFixedWidth(55)
        self.ps_step_unit_combo.setEnabled(False)
        ps_opts_layout.addWidget(self.ps_step_unit_combo)

        self.ps_mode_count_radio.toggled.connect(self._on_ps_sweep_mode_changed)

        ps_opts_layout.addSpacing(16)
        self.ps_log_check = QCheckBox("Log")
        ps_opts_layout.addWidget(self.ps_log_check)

        ps_opts_layout.addSpacing(16)
        gen_btn = QPushButton("Generate")
        gen_btn.setFixedWidth(90)
        gen_btn.clicked.connect(self._on_generate_power_sweep)
        ps_opts_layout.addWidget(gen_btn)
        ps_opts_layout.addStretch()

        gen_grid.addLayout(ps_opts_layout, 0, 2, 2, 1, Qt.AlignmentFlag.AlignVCenter)
        gen_grid.setColumnStretch(2, 1)
        layout.addWidget(gen_group)

        # Table
        self.power_table.setColumnCount(2)
        self.power_table.setHorizontalHeaderLabels(["Step #", "Power"])
        self.power_table.order_changed.connect(self._reindex_power_steps)
        power_header = self.power_table.horizontalHeader()
        if power_header is not None:
            power_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.power_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.power_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        layout.addWidget(self.power_table)

        # Parameters & Run
        param_layout = QHBoxLayout()
        param_layout.addWidget(QLabel("Stabilization Delay:"))
        self.ps_stab_spin = QDoubleSpinBox()
        self.ps_stab_spin.setRange(0, 60)
        self.ps_stab_spin.setValue(1.0)
        self.ps_stab_spin.setSuffix(" s")
        self.ps_stab_spin.setFixedWidth(80)
        param_layout.addWidget(self.ps_stab_spin)
        param_layout.addSpacing(12)
        self.ps_wide_chk = QCheckBox("Wide Spectrum")
        self.ps_wide_chk.setToolTip("Acquire a stitched wide-range spectrum (from Wide Spectrum tab) at each power step")
        param_layout.addWidget(self.ps_wide_chk)
        param_layout.addStretch()

        self.power_import_btn, self.power_export_btn = add_import_export_buttons(
            param_layout,
            self._on_import_sequence,
            self._on_export_sequence,
        )

        self.power_run_btn = QPushButton("START POWER SERIES")
        self.power_run_btn.setFixedWidth(160)
        self.power_run_btn.clicked.connect(self._on_run_clicked)
        self.power_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.power_run_btn.hide()
        param_layout.addWidget(self.power_run_btn)
        layout.addLayout(param_layout)

    def refresh_power_combos(self, select_min: bool = False) -> None:
        cal = self.hw.polarizer_calibration
        populate_power_combo(self.ps_start_combo, cal)
        populate_power_combo(self.ps_end_combo, cal)
        if select_min:
            if self.ps_start_combo.count() > 0:
                self.ps_start_combo.setCurrentIndex(0)
            if self.ps_end_combo.count() > 0:
                self.ps_end_combo.setCurrentIndex(self.ps_end_combo.count() - 1)

        for r in range(self.power_table.rowCount()):
            p_combo = self.power_table.cellWidget(r, 1)
            if isinstance(p_combo, QComboBox):
                populate_power_combo(p_combo, cal)

    def get_power_series_steps(self) -> List[float]:
        powers: List[float] = []
        for r in range(self.power_table.rowCount()):
            p_combo = self.power_table.cellWidget(r, 1)
            if isinstance(p_combo, QComboBox):
                val = p_combo.currentData()
                if val is not None:
                    powers.append(float(val))
        return powers

    def get_ps_stabilization_delay(self) -> float:
        return float(self.ps_stab_spin.value())

    def is_wide_spectrum_enabled(self) -> bool:
        return bool(self.ps_wide_chk.isChecked())

    def _on_ps_sweep_mode_changed(self, is_count_mode: bool) -> None:
        self.ps_steps_spin.setEnabled(is_count_mode)
        self.ps_step_size_spin.setEnabled(not is_count_mode)
        self.ps_step_unit_combo.setEnabled(not is_count_mode)

    def _on_generate_power_sweep(self) -> None:
        start_w = self.ps_start_combo.currentData()
        end_w = self.ps_end_combo.currentData()
        steps = self.ps_steps_spin.value()

        if start_w is None or end_w is None:
            QMessageBox.warning(
                self, "Incomplete Selection", "Please select both start and end powers from the calibrated list."
            )
            return

        cal = self.hw.polarizer_calibration
        if not cal or not cal.points:
            QMessageBox.warning(self, "No Calibration", "No calibrated powers found. Please calibrate first.")
            return

        sorted_points = sorted(
            [(float(p["power"]) * POWER_UNIT_MULTIPLIERS.get(str(p["unit"]), 1.0), p["power"], p["unit"]) for p in cal.points],
            key=lambda x: x[0],
        )

        min_w = min(float(start_w), float(end_w))
        max_w = max(float(start_w), float(end_w))
        epsilon = 1e-12
        filtered = [pt for pt in sorted_points if min_w - epsilon <= pt[0] <= max_w + epsilon]

        if float(start_w) > float(end_w):
            filtered.reverse()

        if self.ps_mode_count_radio.isChecked():
            if len(filtered) > steps:
                indices = np.round(np.linspace(0, len(filtered) - 1, steps)).astype(int)
                filtered = [filtered[idx] for idx in indices]
        elif filtered:
            step_w = self.ps_step_size_spin.value() * POWER_UNIT_MULTIPLIERS.get(
                self.ps_step_unit_combo.currentText(), 1.0
            )
            if abs(float(end_w) - float(start_w)) < epsilon:
                filtered = [filtered[0]]
            else:
                signed_step = step_w if float(end_w) >= float(start_w) else -step_w
                count = int(np.floor(abs(float(end_w) - float(start_w)) / step_w + 1e-9)) + 1
                targets = float(start_w) + np.arange(count) * signed_step
                selected: List[Tuple[float, Any, Any]] = []
                for t_w in targets:
                    nearest = min(filtered, key=lambda pt: abs(pt[0] - t_w))
                    if not selected or selected[-1][0] != nearest[0]:
                        selected.append(nearest)
                filtered = selected

        self._populate_power_rows([pt[0] for pt in filtered])

    def _populate_power_rows(self, powers_w: List[float]) -> None:
        self.power_table.setRowCount(0)
        self.power_table.setSortingEnabled(False)
        self.power_table.blockSignals(True)
        try:
            for i, p_w in enumerate(powers_w):
                row = self.power_table.rowCount()
                self.power_table.insertRow(row)

                step_item = QTableWidgetItem(str(i + 1))
                step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self.power_table.setItem(row, 0, step_item)

                p_combo = QComboBox()
                populate_power_combo(p_combo, self.hw.polarizer_calibration)
                select_nearest_power_in_combo(p_combo, p_w)
                self.power_table.setCellWidget(row, 1, p_combo)
        finally:
            self.power_table.blockSignals(False)
        self.power_table.setSortingEnabled(True)

    def _on_add_power_step(self) -> None:
        row = self.power_table.currentRow()
        row = self.power_table.rowCount() if row < 0 else row + 1

        self.power_table.setSortingEnabled(False)
        self.power_table.insertRow(row)

        step_item = QTableWidgetItem()
        step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.power_table.setItem(row, 0, step_item)

        p_combo = QComboBox()
        populate_power_combo(p_combo, self.hw.polarizer_calibration)
        self.power_table.setCellWidget(row, 1, p_combo)

        self._reindex_power_steps()
        self.power_table.setSortingEnabled(True)

    def _on_remove_power_step(self) -> None:
        remove_selected_table_rows(self.power_table, reindex_fn=self._reindex_power_steps, fallback_last=True)

    def _reindex_power_steps(self) -> None:
        reindex_step_column(self.power_table, offset=1, editable=False)

    def _on_export_sequence(self) -> None:
        export_json_sequence(self, "Export Power Series Sequence", self.export_state())

    def _on_import_sequence(self) -> None:
        state = import_json_sequence(self, "Import Power Series Sequence")
        if state is None:
            return
        if self._ensure_powers_cb is not None:
            needed: List[float] = []
            for key in ("start_power_w", "end_power_w"):
                val = state.get(key)
                if isinstance(val, (int, float)):
                    needed.append(float(val))
            for val in state.get("steps", []):
                if isinstance(val, (int, float)):
                    needed.append(float(val))
            if needed:
                self._ensure_powers_cb(needed)
        self.import_state(state)

    def export_state(self) -> Dict[str, Any]:
        return {
            "start_power_w": self.ps_start_combo.currentData(),
            "end_power_w": self.ps_end_combo.currentData(),
            "mode": "count" if self.ps_mode_count_radio.isChecked() else "step",
            "num_steps": int(self.ps_steps_spin.value()),
            "step_size": float(self.ps_step_size_spin.value()),
            "step_unit": self.ps_step_unit_combo.currentText(),
            "log_scale": bool(self.ps_log_check.isChecked()),
            "stabilization_delay": float(self.ps_stab_spin.value()),
            "wide_spectrum": bool(self.ps_wide_chk.isChecked()),
            "steps": self.get_power_series_steps(),
        }

    def import_state(self, state: Dict[str, Any]) -> None:
        self.refresh_power_combos(select_min=False)
        if state.get("start_power_w") is not None:
            select_nearest_power_in_combo(self.ps_start_combo, float(state["start_power_w"]))
        if state.get("end_power_w") is not None:
            select_nearest_power_in_combo(self.ps_end_combo, float(state["end_power_w"]))
        if state.get("mode") == "step":
            self.ps_mode_step_radio.setChecked(True)
        elif state.get("mode") == "count":
            self.ps_mode_count_radio.setChecked(True)
        if "num_steps" in state:
            self.ps_steps_spin.setValue(int(state["num_steps"]))
        if "step_size" in state:
            self.ps_step_size_spin.setValue(float(state["step_size"]))
        if "step_unit" in state:
            self.ps_step_unit_combo.setCurrentText(str(state["step_unit"]))
        if "log_scale" in state:
            self.ps_log_check.setChecked(bool(state["log_scale"]))
        if "stabilization_delay" in state:
            self.ps_stab_spin.setValue(float(state["stabilization_delay"]))
        if "wide_spectrum" in state:
            self.ps_wide_chk.setChecked(bool(state["wide_spectrum"]))
        if "steps" in state:
            self._populate_power_rows([float(p) for p in state["steps"]])
