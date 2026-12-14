"""
Polarizer-Power Calibration section for AutomationPanel.
"""

from __future__ import annotations

import json
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

from ...qt import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    Qt,
    pyqtSignal,
)
from ...hardware.manager import HardwareManager
from .helpers import POWER_UNIT_MULTIPLIERS, ensure_sequences_dir
from .workers import CalibrationSweepWorker

logger = logging.getLogger(__name__)


class PolarizerCalibrationSection(QGroupBox):
    """Controls for mapping optical power targets to polarizer rotation angles."""

    calibration_changed = pyqtSignal(bool)  # select_min hint

    def __init__(self, hw: HardwareManager, parent: Optional[Any] = None) -> None:
        super().__init__("Polarizer-Power Calibration (Angle Mapping)", parent)
        self.hw = hw
        self._worker: Optional[CalibrationSweepWorker] = None
        self._sorting = False
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        btn_layout = QHBoxLayout()

        add_btn = QPushButton("+")
        add_btn.setFixedWidth(30)
        add_btn.clicked.connect(self._on_add_pol_point)
        btn_layout.addWidget(add_btn)

        remove_btn = QPushButton("-")
        remove_btn.setFixedWidth(30)
        remove_btn.clicked.connect(self._on_remove_pol_point)
        btn_layout.addWidget(remove_btn)

        clear_btn = QPushButton("Clear All")
        clear_btn.setFixedWidth(80)
        clear_btn.clicked.connect(self._on_clear_pol_points)
        btn_layout.addWidget(clear_btn)

        btn_layout.addStretch()

        self.pol_run_sel_btn = QPushButton("Calibrate Selected")
        self.pol_run_sel_btn.setFixedWidth(140)
        self.pol_run_sel_btn.clicked.connect(self._on_calibrate_selected)
        self.pol_run_sel_btn.setStyleSheet("background-color: #e8f5e9; font-weight: normal;")
        btn_layout.addWidget(self.pol_run_sel_btn)

        self.pol_run_btn = QPushButton("Calibrate All")
        self.pol_run_btn.setFixedWidth(120)
        self.pol_run_btn.clicked.connect(self._on_calibrate_all)
        self.pol_run_btn.setStyleSheet("background-color: #e3f2fd; font-weight: normal;")
        btn_layout.addWidget(self.pol_run_btn)

        layout.addLayout(btn_layout)

        self.pol_table = QTableWidget()
        self.pol_table.setColumnCount(4)
        self.pol_table.setHorizontalHeaderLabels(["Target Power", "Unit", "Found Angle (°)", "Status"])
        pol_header = self.pol_table.horizontalHeader()
        if pol_header is not None:
            pol_header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.pol_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.pol_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        self.pol_table.setMinimumHeight(250)
        layout.addWidget(self.pol_table)

        io_layout = QHBoxLayout()
        self.pol_import_btn = QPushButton("Import")
        self.pol_import_btn.setFixedWidth(80)
        self.pol_import_btn.clicked.connect(self.load_pol_cal)
        io_layout.addWidget(self.pol_import_btn)

        self.pol_export_btn = QPushButton("Export")
        self.pol_export_btn.setFixedWidth(80)
        self.pol_export_btn.clicked.connect(lambda: self.save_pol_cal())
        io_layout.addWidget(self.pol_export_btn)

        io_layout.addStretch()
        layout.addLayout(io_layout)

    def _power_in_watts(self, power: float, unit: str) -> float:
        return power * POWER_UNIT_MULTIPLIERS.get(unit, 1.0)

    @staticmethod
    def _watts_to_power_unit(power_w: float) -> Tuple[float, str]:
        if power_w < 1e-6:
            return round(power_w * 1e9, 4), "nW"
        if power_w < 1e-3:
            return round(power_w * 1e6, 4), "µW"
        return round(power_w * 1e3, 4), "mW"

    def _insert_pol_row(
        self,
        power: float = 10.0,
        unit: str = "mW",
        angle: str = "---",
        status: str = "Ready",
        lock_inputs: bool = False,
    ) -> None:
        row = self.pol_table.rowCount()
        self.pol_table.insertRow(row)

        spin = QDoubleSpinBox()
        spin.setRange(0, 10000)
        spin.setValue(power)
        spin.setEnabled(not lock_inputs)
        spin.editingFinished.connect(self.sort_table)
        self.pol_table.setCellWidget(row, 0, spin)

        unit_cb = QComboBox()
        unit_cb.addItems(["nW", "µW", "mW"])
        unit_cb.setCurrentText(unit)
        unit_cb.setEnabled(not lock_inputs)
        unit_cb.currentIndexChanged.connect(lambda _: self.sort_table())
        self.pol_table.setCellWidget(row, 1, unit_cb)

        self.pol_table.setItem(row, 2, QTableWidgetItem(angle))
        status_item = QTableWidgetItem(status)
        if status == "Done":
            status_item.setForeground(Qt.GlobalColor.green)
        self.pol_table.setItem(row, 3, status_item)

    def sort_table(self) -> None:
        """Keep the calibration table sorted ascending by physical power (Watts)."""
        if self._sorting or (self._worker and self._worker.isRunning()):
            return
        rows = self.export_state().get("rows", [])
        if len(rows) <= 1:
            return
        watts = [self._power_in_watts(float(r["power"]), str(r["unit"])) for r in rows]
        if watts == sorted(watts):
            return
        self._sorting = True
        try:
            self.import_state({"rows": rows})
        finally:
            self._sorting = False

    def ensure_powers_present(self, powers_w: List[float]) -> int:
        """Add any missing target powers (in Watts) to the calibration table, keeping it sorted."""
        existing_rows = self.export_state().get("rows", [])
        existing_watts = [
            self._power_in_watts(float(r["power"]), str(r["unit"])) for r in existing_rows
        ]
        added = 0
        for p_w in powers_w:
            if p_w <= 0:
                continue
            if any(math.isclose(p_w, ew, rel_tol=1e-6, abs_tol=1e-12) for ew in existing_watts):
                continue
            val, unit = self._watts_to_power_unit(p_w)
            existing_rows.append({"power": val, "unit": unit, "angle": "---", "status": "Ready"})
            existing_watts.append(p_w)
            added += 1

        if added > 0:
            self.import_state({"rows": existing_rows})
            self.calibration_changed.emit(False)
        return added

    def _on_add_pol_point(self) -> None:
        self._insert_pol_row()
        self.sort_table()
        self.calibration_changed.emit(True)

    def _on_clear_pol_points(self) -> None:
        self.pol_table.setRowCount(0)
        self.hw.polarizer_calibration.clear()
        self.calibration_changed.emit(True)

    def _on_remove_pol_point(self) -> None:
        sel_model = self.pol_table.selectionModel()
        selected_rows = [r.row() for r in sel_model.selectedRows()] if sel_model is not None else []
        if not selected_rows:
            curr = self.pol_table.rowCount() - 1
            if curr >= 0:
                selected_rows = [curr]

        if selected_rows:
            for r in sorted(selected_rows, reverse=True):
                self.pol_table.removeRow(r)
            self.calibration_changed.emit(True)

    def _on_calibrate_selected(self) -> None:
        sel_model = self.pol_table.selectionModel()
        selected_rows = [r.row() for r in sel_model.selectedRows()] if sel_model is not None else []
        if not selected_rows:
            curr = self.pol_table.currentRow()
            if curr >= 0:
                selected_rows = [curr]

        if not selected_rows:
            QMessageBox.warning(self, "No Selection", "Please select one or more rows in the table to calibrate.")
            return

        self._start_calibration_sweep(sorted(selected_rows), is_all=False)

    def _on_calibrate_all(self) -> None:
        rows_to_calibrate = []
        for r in range(self.pol_table.rowCount()):
            status_item = self.pol_table.item(r, 3)
            if status_item and status_item.text() not in ["Done", "Loaded"]:
                rows_to_calibrate.append(r)

        if not rows_to_calibrate:
            QMessageBox.information(
                self,
                "Calibration Skip",
                "All rows are already calibrated (Status: Done/Loaded).\n"
                "To recalibrate, clear the table or add new points.",
            )
            return

        self._start_calibration_sweep(rows_to_calibrate, is_all=True)

    def _start_calibration_sweep(self, rows_to_calibrate: List[int], is_all: bool) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.stop()
            if self.pol_run_btn.text() == "Stop":
                self.pol_run_btn.setText("Stopping...")
            if self.pol_run_sel_btn.text() == "Stop":
                self.pol_run_sel_btn.setText("Stopping...")
            return

        polarizer = self.hw.polarizer
        pm = self.hw.get_instrument("pm100")

        missing: List[str] = []
        if not polarizer or not polarizer.is_connected():
            missing.append("Polarizer (KDC101)")
        if not pm or not pm.is_connected():
            missing.append("Power Meter (Thorlabs PM100)")

        if missing:
            msg = "Calibration cannot start. The following hardware is not connected:\n\n"
            msg += "\n".join([f" - {m}" for m in missing])
            msg += "\n\nPlease connect them first using the 'Connect All' button or individual panels."
            QMessageBox.warning(self, "Hardware Not Connected", msg)
            return

        points: List[Tuple[int, float]] = []
        for r in rows_to_calibrate:
            spin = self.pol_table.cellWidget(r, 0)
            unit_cb = self.pol_table.cellWidget(r, 1)
            if isinstance(spin, QDoubleSpinBox) and isinstance(unit_cb, QComboBox):
                val = spin.value()
                unit = unit_cb.currentText()
                target_w = val * POWER_UNIT_MULTIPLIERS[unit]
                points.append((r, target_w))
                status_item = self.pol_table.item(r, 3)
                if status_item is not None:
                    status_item.setText("Queued")

        if not points:
            return

        if is_all:
            self.pol_run_btn.setText("Stop")
            self.pol_run_btn.setStyleSheet("background-color: #ffebee; color: red;")
            self.pol_run_sel_btn.setEnabled(False)
        else:
            self.pol_run_sel_btn.setText("Stop")
            self.pol_run_sel_btn.setStyleSheet("background-color: #ffebee; color: red;")
            self.pol_run_btn.setEnabled(False)

        self._worker = CalibrationSweepWorker(self.hw, points)
        self._worker.point_finished.connect(self._on_point_finished)
        self._worker.finished.connect(self._on_sweep_finished)
        self._worker.start()

    def _on_point_finished(self, row: int, success: bool, angle: float, power: float, message: str) -> None:
        del power
        angle_item = self.pol_table.item(row, 2)
        status_item = self.pol_table.item(row, 3)
        if success:
            if angle_item is not None:
                angle_item.setText(f"{angle:.3f}")
            if status_item is not None:
                status_item.setText("Done")
                status_item.setForeground(Qt.GlobalColor.green)

            p_spin = self.pol_table.cellWidget(row, 0)
            u_combo = self.pol_table.cellWidget(row, 1)
            if p_spin is not None:
                p_spin.setEnabled(False)
            if u_combo is not None:
                u_combo.setEnabled(False)
        else:
            if status_item is not None:
                status_item.setText(f"Error: {message}")
                status_item.setForeground(Qt.GlobalColor.red)

    def _on_sweep_finished(self, success: bool, message: str) -> None:
        self.pol_run_btn.setText("Calibrate All")
        self.pol_run_btn.setEnabled(True)
        self.pol_run_btn.setStyleSheet("background-color: #e3f2fd; color: black; font-weight: bold;")

        self.pol_run_sel_btn.setText("Calibrate Selected")
        self.pol_run_sel_btn.setEnabled(True)
        self.pol_run_sel_btn.setStyleSheet("background-color: #e8f5e9; color: black; font-weight: normal;")

        self.save_pol_cal(silent=True)
        self.calibration_changed.emit(True)

        if not success:
            logger.warning(f"Calibration sweep ended: {message}")

    def sync_table_to_calibration(self) -> None:
        """Push calibrated rows from the UI table into ``hw.polarizer_calibration``."""
        cal = self.hw.polarizer_calibration
        cal.clear()
        for r in range(self.pol_table.rowCount()):
            spin = self.pol_table.cellWidget(r, 0)
            unit_cb = self.pol_table.cellWidget(r, 1)
            angle_item = self.pol_table.item(r, 2)
            if isinstance(spin, QDoubleSpinBox) and isinstance(unit_cb, QComboBox) and angle_item:
                angle_text = angle_item.text()
                if angle_text != "---":
                    try:
                        cal.add_point(spin.value(), unit_cb.currentText(), float(angle_text))
                    except ValueError:
                        pass

    def populate_table_from_calibration(self) -> None:
        """Populate the calibration table from ``hw.polarizer_calibration.points``."""
        self.pol_table.setRowCount(0)
        sorted_points = sorted(
            self.hw.polarizer_calibration.points,
            key=lambda p: self._power_in_watts(float(p["power"]), str(p["unit"])),
        )
        for p in sorted_points:
            self._insert_pol_row(
                power=float(p["power"]),
                unit=str(p["unit"]),
                angle=f"{float(p['angle']):.3f}",
                status="Loaded",
                lock_inputs=True,
            )

    def save_pol_cal(self, silent: bool = False) -> None:
        if not silent:
            path, _ = QFileDialog.getSaveFileName(
                self, "Save Polarizer Calibration", ensure_sequences_dir(), "JSON Files (*.json)"
            )
            if not path:
                return
        else:
            path = ""

        self.sync_table_to_calibration()
        if path:
            try:
                rows = self.export_state().get("rows", [])
                targets: List[Dict[str, Any]] = sorted(
                    [{"power": float(r["power"]), "unit": str(r["unit"])} for r in rows],
                    key=lambda r: self._power_in_watts(float(r["power"]), str(r["unit"])),
                )
                with open(path, "w", encoding="utf-8") as f:
                    json.dump(targets, f, indent=4)
                QMessageBox.information(self, "Success", f"Saved {len(targets)} power targets to {path}")
            except Exception as e:
                QMessageBox.critical(self, "Error", f"Failed to save calibration: {e}")

        self.calibration_changed.emit(False)

    def load_pol_cal(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Polarizer Calibration", ensure_sequences_dir(), "JSON Files (*.json)"
        )
        if not path:
            return

        try:
            with open(path, "r", encoding="utf-8") as f:
                imported = json.load(f)
            if not isinstance(imported, list):
                raise ValueError("Calibration file must contain a JSON list of power targets.")

            existing_rows = self.export_state().get("rows", [])
            calibrated_rows: List[Dict[str, Any]] = []
            seen_watts: List[float] = []

            for r in existing_rows:
                angle_str = str(r.get("angle", "---"))
                if angle_str != "---":
                    try:
                        float(angle_str)
                        calibrated_rows.append(r)
                        seen_watts.append(self._power_in_watts(float(r["power"]), str(r["unit"])))
                    except ValueError:
                        pass

            merged_rows: List[Dict[str, Any]] = list(calibrated_rows)
            added_count = 0
            for item in imported:
                if not isinstance(item, dict) or "power" not in item:
                    continue
                power = float(item["power"])
                unit = str(item.get("unit", "mW"))
                if unit not in POWER_UNIT_MULTIPLIERS:
                    unit = "mW"
                w = self._power_in_watts(power, unit)
                if any(math.isclose(w, sw, rel_tol=1e-6, abs_tol=1e-12) for sw in seen_watts):
                    continue
                seen_watts.append(w)
                merged_rows.append({"power": power, "unit": unit, "angle": "---", "status": "Ready"})
                added_count += 1

            merged_rows.sort(key=lambda r: self._power_in_watts(float(r["power"]), str(r["unit"])))
            self.import_state({"rows": merged_rows})
            self.calibration_changed.emit(True)
            QMessageBox.information(
                self,
                "Success",
                f"Imported {added_count} target(s); kept {len(calibrated_rows)} calibrated row(s).",
            )
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to load calibration: {e}")

    def stop_worker(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.stop()

    def export_state(self) -> Dict[str, Any]:
        """Export calibration table rows (including uncalibrated pending points)."""
        rows: List[Dict[str, Any]] = []
        for r in range(self.pol_table.rowCount()):
            spin = self.pol_table.cellWidget(r, 0)
            unit_cb = self.pol_table.cellWidget(r, 1)
            angle_item = self.pol_table.item(r, 2)
            status_item = self.pol_table.item(r, 3)
            if isinstance(spin, QDoubleSpinBox) and isinstance(unit_cb, QComboBox):
                rows.append(
                    {
                        "power": float(spin.value()),
                        "unit": unit_cb.currentText(),
                        "angle": angle_item.text() if angle_item else "---",
                        "status": status_item.text() if status_item else "Ready",
                    }
                )
        return {"rows": rows}

    def import_state(self, state: Dict[str, Any]) -> None:
        """Restore calibration table rows and sync ``hw.polarizer_calibration``."""
        rows = state.get("rows")
        if rows is None:
            # Fallback to hw.polarizer_calibration points if already populated
            self.populate_table_from_calibration()
            return

        sorted_rows = sorted(
            rows,
            key=lambda r: self._power_in_watts(float(r.get("power", 10.0)), str(r.get("unit", "mW"))),
        )
        self.pol_table.setRowCount(0)
        for row_data in sorted_rows:
            angle_str = str(row_data.get("angle", "---"))
            status_str = str(row_data.get("status", "Ready"))
            is_calibrated = angle_str != "---" and status_str in ("Done", "Loaded")
            self._insert_pol_row(
                power=float(row_data.get("power", 10.0)),
                unit=str(row_data.get("unit", "mW")),
                angle=angle_str,
                status=status_str,
                lock_inputs=is_calibrated,
            )

        self.sync_table_to_calibration()
