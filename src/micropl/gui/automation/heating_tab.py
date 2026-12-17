"""
Laser Heating Sequence Editor tab for AutomationPanel.
"""

from __future__ import annotations

import csv
import logging
from typing import Any, Callable, Dict, List, Optional

from ...qt import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ...hardware.manager import HardwareManager
from .helpers import (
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

logger = logging.getLogger(__name__)


class LaserHeatingTab(QGroupBox):
    """Controls for creating and running an automated laser heating sequence."""

    def __init__(
        self,
        hw: HardwareManager,
        on_toggle_run: Callable[[], None],
        parent: Optional[QWidget] = None,
        ensure_powers_cb: Optional[Callable[[List[float]], Any]] = None,
    ) -> None:
        super().__init__("Laser Heating Sequence Editor", parent)
        self.hw = hw
        self._on_toggle_run = on_toggle_run
        self._ensure_powers_cb = ensure_powers_cb
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        self.heating_table = ReorderableTableWidget()
        # Toolbar
        table_toolbar = build_table_toolbar_buttons(
            on_add=self._on_add_heating_step,
            on_remove=self._on_remove_heating_step,
            on_clear=lambda: self.heating_table.setRowCount(0),
        )
        table_toolbar.addSpacing(20)

        table_toolbar.addWidget(QLabel("Measurement (PL) Power:"))
        self.meas_power_combo = QComboBox()
        self.meas_power_combo.setToolTip("Select a calibrated power level for PL measurements")
        table_toolbar.addWidget(self.meas_power_combo)
        table_toolbar.addStretch()
        layout.addLayout(table_toolbar)

        # Bulk Insertion
        bulk_group = QGroupBox("Bulk Step Insertion")
        bulk_group.setStyleSheet("QGroupBox { font-weight: normal; }")
        bulk_layout = QHBoxLayout()
        bulk_group.setLayout(bulk_layout)

        bulk_layout.addWidget(QLabel("Insert"))
        self.bulk_n_spin = QSpinBox()
        self.bulk_n_spin.setRange(1, 1000)
        self.bulk_n_spin.setValue(5)
        self.bulk_n_spin.setFixedWidth(60)
        bulk_layout.addWidget(self.bulk_n_spin)
        bulk_layout.addWidget(QLabel("steps at"))

        self.bulk_power_combo = QComboBox()
        self.bulk_power_combo.setFixedWidth(120)
        bulk_layout.addWidget(self.bulk_power_combo)

        bulk_layout.addWidget(QLabel("for"))
        self.bulk_dur_spin = QDoubleSpinBox()
        self.bulk_dur_spin.setRange(0.1, 3600)
        self.bulk_dur_spin.setValue(1.0)
        self.bulk_dur_spin.setSuffix(" s")
        self.bulk_dur_spin.setFixedWidth(80)
        bulk_layout.addWidget(self.bulk_dur_spin)
        bulk_layout.addWidget(QLabel("each"))

        insert_bulk_btn = QPushButton("Insert Steps")
        insert_bulk_btn.setFixedWidth(100)
        insert_bulk_btn.clicked.connect(self._on_insert_bulk_steps)
        bulk_layout.addWidget(insert_bulk_btn)
        bulk_layout.addStretch()
        layout.addWidget(bulk_group)

        # Table
        self.heating_table.setColumnCount(3)
        self.heating_table.setHorizontalHeaderLabels(["Step #", "Heat Power", "Duration (s)"])
        self.heating_table.order_changed.connect(self._reindex_heating_steps)
        heating_header = self.heating_table.horizontalHeader()
        if heating_header is not None:
            heating_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.heating_table)

        # Controls
        ctrl_layout = QHBoxLayout()

        ctrl_layout.addWidget(QLabel("Start at Step:"))
        self.start_step_spin = QSpinBox()
        self.start_step_spin.setRange(0, 1000)
        self.start_step_spin.setValue(0)
        self.start_step_spin.setToolTip("0 = include baseline, 1+ = start at specific step index")
        self.start_step_spin.valueChanged.connect(self._reindex_heating_steps)
        ctrl_layout.addWidget(self.start_step_spin)

        ctrl_layout.addSpacing(20)

        ctrl_layout.addWidget(QLabel("Cooling Delay:"))
        self.cooling_delay_spin = QDoubleSpinBox()
        self.cooling_delay_spin.setRange(0, 60)
        self.cooling_delay_spin.setValue(1.0)
        self.cooling_delay_spin.setSuffix(" s")
        self.cooling_delay_spin.setToolTip("Wait time after heating pulse to return to cryostat temperature")
        ctrl_layout.addWidget(self.cooling_delay_spin)
        ctrl_layout.addSpacing(12)
        self.heating_wide_chk = QCheckBox("Wide Spectrum")
        self.heating_wide_chk.setToolTip("Acquire a stitched wide-range spectrum (from Wide Spectrum tab) at each PL step")
        ctrl_layout.addWidget(self.heating_wide_chk)
        ctrl_layout.addStretch()

        self.heating_import_btn, self.heating_export_btn = add_import_export_buttons(
            ctrl_layout,
            self._on_import_sequence,
            self._on_export_sequence,
        )

        self.heating_run_btn = QPushButton("START SEQUENCE")
        self.heating_run_btn.setFixedWidth(160)
        self.heating_run_btn.clicked.connect(self._on_toggle_run)
        self.heating_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.heating_run_btn.hide()
        ctrl_layout.addWidget(self.heating_run_btn)

        layout.addLayout(ctrl_layout)

    def refresh_power_combos(self, select_min: bool = False) -> None:
        cal = self.hw.polarizer_calibration
        populate_power_combo(self.meas_power_combo, cal)
        populate_power_combo(self.bulk_power_combo, cal)
        if select_min and self.meas_power_combo.count() > 0:
            self.meas_power_combo.setCurrentIndex(0)

        for r in range(self.heating_table.rowCount()):
            p_combo = self.heating_table.cellWidget(r, 1)
            if isinstance(p_combo, QComboBox):
                populate_power_combo(p_combo, cal)

    def get_sequence_steps(self) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = []
        for r in range(self.heating_table.rowCount()):
            p_combo = self.heating_table.cellWidget(r, 1)
            d_spin = self.heating_table.cellWidget(r, 2)
            if not isinstance(p_combo, QComboBox) or not isinstance(d_spin, QDoubleSpinBox):
                continue
            target_w = p_combo.currentData()
            if target_w is None:
                continue
            steps.append({"target_w": float(target_w), "duration": float(d_spin.value())})
        return steps

    def get_measurement_power(self) -> float:
        val = self.meas_power_combo.currentData()
        return float(val) if val is not None else 0.0

    def get_cooling_delay(self) -> float:
        return float(self.cooling_delay_spin.value())

    def _on_add_heating_step(self) -> None:
        row = self.heating_table.currentRow()
        row = self.heating_table.rowCount() if row < 0 else row + 1
        self._insert_heating_row(row, duration=1.0)
        self._reindex_heating_steps()

    def _insert_heating_row(
        self,
        row: int,
        duration: float = 1.0,
        target_w: Optional[float] = None,
        power_text: Optional[str] = None,
    ) -> None:
        was_sorting = self.heating_table.isSortingEnabled()
        self.heating_table.setSortingEnabled(False)
        self.heating_table.insertRow(row)

        item = QTableWidgetItem()
        item.setData(2, row + 1)  # Qt.ItemDataRole.EditRole == 2
        self.heating_table.setItem(row, 0, item)

        p_combo = QComboBox()
        populate_power_combo(p_combo, self.hw.polarizer_calibration)
        if target_w is not None:
            select_nearest_power_in_combo(p_combo, target_w)
        elif power_text:
            p_combo.setCurrentText(power_text)
        self.heating_table.setCellWidget(row, 1, p_combo)

        d_spin = QDoubleSpinBox()
        d_spin.setRange(0.1, 3600)
        d_spin.setValue(duration)
        self.heating_table.setCellWidget(row, 2, d_spin)

        self.heating_table.setSortingEnabled(was_sorting)

    def _on_remove_heating_step(self) -> None:
        remove_selected_table_rows(self.heating_table, reindex_fn=self._reindex_heating_steps, fallback_last=True)

    def _on_insert_bulk_steps(self) -> None:
        n = self.bulk_n_spin.value()
        target_power_text = self.bulk_power_combo.currentText()
        duration = self.bulk_dur_spin.value()

        row = self.heating_table.currentRow()
        row = self.heating_table.rowCount() if row < 0 else row + 1

        self.heating_table.setSortingEnabled(False)
        for _ in range(n):
            self._insert_heating_row(row, duration=duration, power_text=target_power_text)
            row += 1
        self.heating_table.setSortingEnabled(True)
        self._reindex_heating_steps()

    def _reindex_heating_steps(self) -> None:
        offset = self.start_step_spin.value() if self.start_step_spin.value() > 0 else 1
        reindex_step_column(self.heating_table, offset=offset, editable=True)

    def import_sequence(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Sequence", "", "CSV Files (*.csv)")
        if not path:
            return

        try:
            with open(path, "r") as f:
                reader = csv.reader(f)
                next(reader, None)
                self.heating_table.setRowCount(0)
                for row_data in reader:
                    if len(row_data) < 2:
                        continue
                    r = self.heating_table.rowCount()
                    target_w: Optional[float] = None
                    try:
                        target_w = float(row_data[1]) if len(row_data) >= 3 else float(row_data[0]) * 1e-3
                    except (ValueError, TypeError):
                        pass
                    try:
                        d_val = float(row_data[-1])
                    except (ValueError, IndexError):
                        d_val = 1.0
                    self._insert_heating_row(r, duration=d_val, target_w=target_w)

            self._reindex_heating_steps()
            QMessageBox.information(self, "Success", f"Imported {self.heating_table.rowCount()} steps.")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to import sequence: {e}")

    def export_sequence(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Export Sequence", "", "CSV Files (*.csv)")
        if not path:
            return

        try:
            with open(path, "w", newline="") as f:
                writer = csv.writer(f)
                writer.writerow(["Power (label)", "Power (W)", "Duration (s)"])
                for r in range(self.heating_table.rowCount()):
                    p_combo = self.heating_table.cellWidget(r, 1)
                    d_spin = self.heating_table.cellWidget(r, 2)
                    if isinstance(p_combo, QComboBox) and isinstance(d_spin, QDoubleSpinBox):
                        writer.writerow([p_combo.currentText(), p_combo.currentData(), d_spin.value()])
            QMessageBox.information(self, "Success", f"Sequence exported to {path}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to export sequence: {e}")

    def _on_export_sequence(self) -> None:
        export_json_sequence(self, "Export Laser Heating Sequence", self.export_state())

    def _on_import_sequence(self) -> None:
        state = import_json_sequence(self, "Import Laser Heating Sequence")
        if state is None:
            return
        if self._ensure_powers_cb is not None:
            needed: List[float] = []
            for key in ("meas_power_w", "bulk_power_w"):
                val = state.get(key)
                if isinstance(val, (int, float)):
                    needed.append(float(val))
            for step in state.get("steps", []):
                if isinstance(step, dict) and isinstance(step.get("target_w"), (int, float)):
                    needed.append(float(step["target_w"]))
            if needed:
                self._ensure_powers_cb(needed)
        self.import_state(state)

    def export_state(self) -> Dict[str, Any]:
        steps_state: List[Dict[str, Any]] = []
        for r in range(self.heating_table.rowCount()):
            p_combo = self.heating_table.cellWidget(r, 1)
            d_spin = self.heating_table.cellWidget(r, 2)
            if isinstance(p_combo, QComboBox) and isinstance(d_spin, QDoubleSpinBox):
                steps_state.append(
                    {
                        "target_w": p_combo.currentData(),
                        "label": p_combo.currentText(),
                        "duration": float(d_spin.value()),
                    }
                )
        return {
            "meas_power_w": self.meas_power_combo.currentData(),
            "start_step": int(self.start_step_spin.value()),
            "cooling_delay": float(self.cooling_delay_spin.value()),
            "bulk_count": int(self.bulk_n_spin.value()),
            "bulk_power_w": self.bulk_power_combo.currentData(),
            "bulk_duration": float(self.bulk_dur_spin.value()),
            "wide_spectrum": bool(self.heating_wide_chk.isChecked()),
            "steps": steps_state,
        }

    def import_state(self, state: Dict[str, Any]) -> None:
        self.refresh_power_combos(select_min=False)
        if "meas_power_w" in state and state["meas_power_w"] is not None:
            select_nearest_power_in_combo(self.meas_power_combo, float(state["meas_power_w"]))
        if "start_step" in state:
            self.start_step_spin.setValue(int(state["start_step"]))
        if "cooling_delay" in state:
            self.cooling_delay_spin.setValue(float(state["cooling_delay"]))
        if "bulk_count" in state:
            self.bulk_n_spin.setValue(int(state["bulk_count"]))
        if "bulk_power_w" in state and state["bulk_power_w"] is not None:
            select_nearest_power_in_combo(self.bulk_power_combo, float(state["bulk_power_w"]))
        if "bulk_duration" in state:
            self.bulk_dur_spin.setValue(float(state["bulk_duration"]))
        if "wide_spectrum" in state:
            self.heating_wide_chk.setChecked(bool(state["wide_spectrum"]))

        if "steps" in state:
            self.heating_table.setRowCount(0)
            for idx, step in enumerate(state["steps"]):
                target_w = step.get("target_w")
                self._insert_heating_row(
                    idx,
                    duration=float(step.get("duration", 1.0)),
                    target_w=float(target_w) if target_w is not None else None,
                    power_text=step.get("label"),
                )
            self._reindex_heating_steps()
