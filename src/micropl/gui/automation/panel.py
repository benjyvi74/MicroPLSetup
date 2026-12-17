"""
Composite AutomationPanel assembling calibration, sequence tabs, and custom sequence editor.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ...qt import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QLabel,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableWidget,
    QThread,
    QVBoxLayout,
    QWidget,
    Qt,
    pyqtSignal,
)
from ...hardware.manager import HardwareManager
from .calibration_section import PolarizerCalibrationSection
from .custom_sequence import CustomSequenceSection
from .heating_tab import LaserHeatingTab
from .mapping_tab import XYMappingTab
from .polarization_tab import PolarizationSeriesTab
from .power_tab import PowerSeriesTab
from .stitching_tab import WideSpectrumTab
from .widgets import MapPreviewWidget, ReorderableTableWidget
from .workers import (
    LaserHeatingWorker,
    MappingWorker,
    PolarizationSeriesWorker,
    PowerSeriesWorker,
)

logger = logging.getLogger(__name__)


class AutomationPanel(QWidget):
    """Widget for power calibration and automated sequence procedures."""

    # Coordination signals for Measurement Monitoring
    sequence_started = pyqtSignal(list, float, int, str)
    step_progress = pyqtSignal(int, str, int)
    measurement_ready = pyqtSignal(np.ndarray, np.ndarray, str)
    sequence_finished = pyqtSignal(bool, str)

    def __init__(self) -> None:
        super().__init__()
        self.hw = HardwareManager()
        self._worker: Optional[QThread] = None
        self._init_ui()
        logger.info("Automation panel initialized")

    def _init_ui(self) -> None:
        """Initialize the user interface."""
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(10)
        self.setLayout(layout)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        layout.addWidget(splitter)

        # 1. Polarizer Calibration
        self.calibration_section = PolarizerCalibrationSection(self.hw, self)
        self.calibration_section.calibration_changed.connect(self._update_power_selections)
        splitter.addWidget(self.calibration_section)

        # 2. Sequence Tabs
        self.seq_tabs = QTabWidget()

        self.heating_tab = LaserHeatingTab(
            self.hw,
            self._on_toggle_sequence,
            self,
            ensure_powers_cb=self.calibration_section.ensure_powers_present,
        )
        self.seq_tabs.addTab(self.heating_tab, "Laser Heating")

        self.power_tab = PowerSeriesTab(
            self.hw,
            self._on_run_power_series,
            self,
            ensure_powers_cb=self.calibration_section.ensure_powers_present,
        )
        self.seq_tabs.addTab(self.power_tab, "Power Series")

        self.polarization_tab = PolarizationSeriesTab(self.hw, self._on_run_polarization_series, self)
        self.seq_tabs.addTab(self.polarization_tab, "Polarization")

        self.mapping_tab = XYMappingTab(self.hw, self._on_run_mapping, self)
        self.seq_tabs.addTab(self.mapping_tab, "XY Mapping")

        self.stitching_tab = WideSpectrumTab(self.hw, self)
        self.seq_tabs.addTab(self.stitching_tab, "Wide Spectrum")

        splitter.addWidget(self.seq_tabs)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)

        # 3. Custom Sequence Editor
        self.custom_section = CustomSequenceSection(
            self.hw,
            get_stage_limit=self.mapping_tab.get_stage_physical_limit,
            parent=self,
        )
        layout.addWidget(self.custom_section)
        layout.addStretch(1)

        self._update_power_selections()

    # ------------------------------------------------------------------
    # Backwards-compatible property proxies for widgets & controls
    # ------------------------------------------------------------------
    @property
    def pol_table(self) -> QTableWidget:
        return self.calibration_section.pol_table

    @property
    def pol_run_sel_btn(self) -> QPushButton:
        return self.calibration_section.pol_run_sel_btn

    @property
    def pol_run_btn(self) -> QPushButton:
        return self.calibration_section.pol_run_btn

    @property
    def heating_table(self) -> ReorderableTableWidget:
        return self.heating_tab.heating_table

    @property
    def meas_power_combo(self) -> QComboBox:
        return self.heating_tab.meas_power_combo

    @property
    def bulk_n_spin(self) -> QSpinBox:
        return self.heating_tab.bulk_n_spin

    @property
    def bulk_power_combo(self) -> QComboBox:
        return self.heating_tab.bulk_power_combo

    @property
    def bulk_dur_spin(self) -> QDoubleSpinBox:
        return self.heating_tab.bulk_dur_spin

    @property
    def start_step_spin(self) -> QSpinBox:
        return self.heating_tab.start_step_spin

    @property
    def cooling_delay_spin(self) -> QDoubleSpinBox:
        return self.heating_tab.cooling_delay_spin

    @property
    def heating_run_btn(self) -> QPushButton:
        return self.heating_tab.heating_run_btn

    @property
    def power_table(self) -> ReorderableTableWidget:
        return self.power_tab.power_table

    @property
    def ps_start_combo(self) -> QComboBox:
        return self.power_tab.ps_start_combo

    @property
    def ps_end_combo(self) -> QComboBox:
        return self.power_tab.ps_end_combo

    @property
    def ps_mode_count_radio(self) -> QRadioButton:
        return self.power_tab.ps_mode_count_radio

    @property
    def ps_steps_spin(self) -> QSpinBox:
        return self.power_tab.ps_steps_spin

    @property
    def ps_mode_step_radio(self) -> QRadioButton:
        return self.power_tab.ps_mode_step_radio

    @property
    def ps_step_size_spin(self) -> QDoubleSpinBox:
        return self.power_tab.ps_step_size_spin

    @property
    def ps_step_unit_combo(self) -> QComboBox:
        return self.power_tab.ps_step_unit_combo

    @property
    def ps_log_check(self) -> QCheckBox:
        return self.power_tab.ps_log_check

    @property
    def ps_stab_spin(self) -> QDoubleSpinBox:
        return self.power_tab.ps_stab_spin

    @property
    def power_run_btn(self) -> QPushButton:
        return self.power_tab.power_run_btn

    @property
    def pol_device_combo(self) -> QComboBox:
        return self.polarization_tab.pol_device_combo

    @property
    def pol_start_spin(self) -> QDoubleSpinBox:
        return self.polarization_tab.pol_start_spin

    @property
    def pol_end_spin(self) -> QDoubleSpinBox:
        return self.polarization_tab.pol_end_spin

    @property
    def pol_mode_count_radio(self) -> QRadioButton:
        return self.polarization_tab.pol_mode_count_radio

    @property
    def pol_steps_spin(self) -> QSpinBox:
        return self.polarization_tab.pol_steps_spin

    @property
    def pol_mode_step_radio(self) -> QRadioButton:
        return self.polarization_tab.pol_mode_step_radio

    @property
    def pol_step_size_spin(self) -> QDoubleSpinBox:
        return self.polarization_tab.pol_step_size_spin

    @property
    def pol_seq_table(self) -> ReorderableTableWidget:
        return self.polarization_tab.pol_seq_table

    @property
    def pol_stab_spin(self) -> QDoubleSpinBox:
        return self.polarization_tab.pol_stab_spin

    @property
    def map_shape_combo(self) -> QComboBox:
        return self.mapping_tab.map_shape_combo

    @property
    def map_diameter_label(self) -> QLabel:
        return self.mapping_tab.map_diameter_label

    @property
    def map_diameter_spin(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_diameter_spin

    @property
    def map_x_start(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_x_start

    @property
    def map_x_end(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_x_end

    @property
    def map_x_step(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_x_step

    @property
    def map_y_start(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_y_start

    @property
    def map_y_end(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_y_end

    @property
    def map_y_step(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_y_step

    @property
    def map_table(self) -> QTableWidget:
        return self.mapping_tab.map_table

    @property
    def map_preview(self) -> MapPreviewWidget:
        return self.mapping_tab.map_preview

    @property
    def map_stab_spin(self) -> QDoubleSpinBox:
        return self.mapping_tab.map_stab_spin

    @property
    def map_run_btn(self) -> QPushButton:
        return self.mapping_tab.map_run_btn

    @property
    def custom_seq_table(self) -> ReorderableTableWidget:
        return self.custom_section.custom_seq_table

    @property
    def custom_run_btn(self) -> QPushButton:
        return self.custom_section.custom_run_btn

    # ------------------------------------------------------------------
    # Public accessors & cross-section coordination
    # ------------------------------------------------------------------
    def _update_power_selections(self, select_min: bool = True) -> None:
        self.heating_tab.refresh_power_combos(select_min=select_min)
        self.power_tab.refresh_power_combos(select_min=select_min)
        self.custom_section.refresh_power_combos()

    def _on_save_pol_cal(self, silent: bool = False) -> None:
        self.calibration_section.save_pol_cal(silent=silent)

    def _on_load_pol_cal(self) -> None:
        self.calibration_section.load_pol_cal()

    def get_sequence_steps(self) -> List[Dict[str, Any]]:
        return self.heating_tab.get_sequence_steps()

    def get_measurement_power(self) -> float:
        return self.heating_tab.get_measurement_power()

    def get_cooling_delay(self) -> float:
        return self.heating_tab.get_cooling_delay()

    def get_power_series_steps(self) -> List[float]:
        return self.power_tab.get_power_series_steps()

    def get_ps_stabilization_delay(self) -> float:
        return self.power_tab.get_ps_stabilization_delay()

    def get_polarization_series_steps(self) -> List[float]:
        return self.polarization_tab.get_polarization_series_steps()

    def get_polarization_device_id(self) -> str:
        return self.polarization_tab.get_polarization_device_id()

    def get_polarization_device_name(self) -> str:
        return self.polarization_tab.get_polarization_device_name()

    def get_polarization_detector(self) -> Tuple[str, str]:
        return self.polarization_tab.get_polarization_detector()

    def get_polarization_detector_name(self) -> str:
        return self.polarization_tab.get_polarization_detector_name()

    def get_pol_stabilization_delay(self) -> float:
        return self.polarization_tab.get_pol_stabilization_delay()

    def get_custom_sequence_steps(self) -> List[Dict[str, Any]]:
        return self.custom_section.get_custom_sequence_steps()

    def get_wide_spectrum_config(self) -> Dict[str, Any]:
        return self.stitching_tab.get_config()

    def _on_generate_map(self) -> None:
        self.mapping_tab.on_generate_map()

    def _on_add_custom_step(self) -> None:
        self.custom_section.on_add_custom_step()

    def _serialize_custom_row(self, row: int) -> Dict[str, Any]:
        return self.custom_section.serialize_custom_row(row)

    def _deserialize_custom_row(self, row: int, data: Dict[str, Any]) -> None:
        self.custom_section.deserialize_custom_row(row, data)

    def _on_import_sequence(self) -> None:
        self.heating_tab.import_sequence()

    def _on_export_sequence(self) -> None:
        self.heating_tab.export_sequence()

    # ------------------------------------------------------------------
    # Direct sequence execution handlers
    # ------------------------------------------------------------------
    def _get_live_view_background(self) -> Tuple[Optional[np.ndarray], Optional[float]]:
        main_win = self.window()
        if main_win is not None and hasattr(main_win, "live_view"):
            live_view = getattr(main_win, "live_view")
            return getattr(live_view, "background_frame", None), getattr(live_view, "_background_exposure", None)
        return None, None

    def _on_run_polarization_series(self) -> None:
        if self._worker and self._worker.isRunning():
            self.stop_sequence()
            return

        angles = self.get_polarization_series_steps()
        if not angles:
            QMessageBox.warning(self, "Empty Sequence", "Please generate a polarization sweep first.")
            return

        device_id = self.get_polarization_device_id()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        data_dir = os.path.join(self.hw.config.get("paths", {}).get("data_root", "./data"), f"polarization_series_{timestamp}")
        metadata = self.hw.collect_metadata()
        processing_mode = self.hw.data_processing_mode
        stab_delay = self.get_pol_stabilization_delay()
        background, bg_exp = self._get_live_view_background()

        det_type, det_id = self.get_polarization_detector()
        worker = PolarizationSeriesWorker(
            self.hw,
            device_id,
            angles,
            data_dir,
            metadata,
            background=background,
            background_exposure=bg_exp,
            processing_mode=processing_mode,
            stabilization_delay=stab_delay,
            detector_type=det_type,
            detector_id=det_id,
        )
        worker.progress.connect(self._on_pol_progress)
        worker.finished.connect(self._on_pol_finished)
        worker.measurement_ready.connect(self.measurement_ready.emit)
        self._worker = worker

        self.sequence_started.emit(angles, angles[0], 1, data_dir)

        self.polarization_tab.pol_run_btn.setText("STOP POLARIZATION SERIES")
        self.polarization_tab.pol_run_btn.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold;")
        self.polarization_tab.pol_run_btn.setEnabled(True)
        self.heating_run_btn.setEnabled(False)
        self.power_run_btn.setEnabled(False)
        worker.start()

    def _on_pol_progress(self, step_idx: int, status: str, percent: int) -> None:
        if 0 < step_idx <= self.pol_seq_table.rowCount():
            item = self.pol_seq_table.item(step_idx - 1, 0)
            if item is not None:
                self.pol_seq_table.scrollToItem(item)
        self.step_progress.emit(step_idx, status, percent)

    def _on_pol_finished(self, success: bool, message: str) -> None:
        self.polarization_tab.pol_run_btn.setText("START POLARIZATION SERIES")
        self.polarization_tab.pol_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.polarization_tab.pol_run_btn.setEnabled(True)
        self.heating_run_btn.setEnabled(True)
        self.power_run_btn.setEnabled(True)

        if success:
            QMessageBox.information(self, "Polarization Series Complete", message)
        self.sequence_finished.emit(success, message)
        if not success and "aborted" not in message.lower():
            QMessageBox.critical(self, "Polarization Series Failed", message)

    def _on_toggle_sequence(self) -> None:
        if self._worker and self._worker.isRunning():
            self.stop_sequence()
            return

        steps = self.get_sequence_steps()
        if not steps:
            QMessageBox.warning(self, "Empty Sequence", "Please add at least one heating step.")
            return

        processing_mode = self.hw.data_processing_mode
        background, bg_exp = self._get_live_view_background()
        if "Background" in processing_mode and background is None:
            ret = QMessageBox.question(
                self,
                "No Background",
                "Background correction is ENABLED, but no background frame has been captured.\n\n"
                "Continue anyway (using Raw Data)?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if ret == QMessageBox.StandardButton.No:
                return

        meas_p_w = self.meas_power_combo.currentData()
        if meas_p_w is None:
            QMessageBox.warning(self, "Uncalibrated Power", "Measurement (PL) power is not calibrated.")
            return
        meas_p = float(meas_p_w)

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        data_dir = os.path.join(self.hw.config.get("paths", {}).get("data_root", "./data"), f"heating_{timestamp}")
        metadata = self.hw.collect_metadata(manual_power_w=meas_p)
        cooling_delay = self.get_cooling_delay()

        worker = LaserHeatingWorker(
            self.hw,
            meas_p,
            steps,
            data_dir,
            metadata=metadata,
            background=background,
            background_exposure=bg_exp,
            processing_mode=processing_mode,
            cooling_delay=cooling_delay,
            skip_step_0=(self.start_step_spin.value() > 1),
            start_index=self.start_step_spin.value(),
            stitch_config=(
                self.get_wide_spectrum_config()
                if self.heating_tab.heating_wide_chk.isChecked()
                else None
            ),
        )
        worker.progress.connect(self._on_sequence_progress)
        worker.finished.connect(self._on_sequence_finished)
        worker.measurement_ready.connect(self.measurement_ready.emit)
        self._worker = worker

        self.sequence_started.emit(steps, meas_p, max(0, self.start_step_spin.value()), data_dir)

        self.heating_run_btn.setText("STOP SEQUENCE")
        self.heating_run_btn.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold;")
        self.heating_run_btn.setEnabled(True)
        worker.start()

    def _on_sequence_progress(self, step_idx: int, status: str, percent: int) -> None:
        if 0 < step_idx <= self.heating_table.rowCount():
            item = self.heating_table.item(step_idx - 1, 0)
            if item is not None:
                self.heating_table.scrollToItem(item)
        self.step_progress.emit(step_idx, status, percent)

    def _on_sequence_finished(self, success: bool, message: str) -> None:
        self.heating_run_btn.setText("START SEQUENCE")
        self.heating_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.heating_run_btn.setEnabled(True)

        if success:
            QMessageBox.information(self, "Sequence Complete", message)
        self.sequence_finished.emit(success, message)
        if not success and "aborted" not in message.lower():
            QMessageBox.critical(self, "Sequence Failed", message)

    def _on_run_power_series(self) -> None:
        if self._worker and self._worker.isRunning():
            self.stop_sequence()
            return

        powers = self.get_power_series_steps()
        if not powers:
            QMessageBox.warning(self, "Empty Sequence", "Please generate a power sweep first.")
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        data_dir = os.path.join(self.hw.config.get("paths", {}).get("data_root", "./data"), f"power_series_{timestamp}")
        metadata = self.hw.collect_metadata(manual_power_w=powers[0])
        processing_mode = self.hw.data_processing_mode
        stab_delay = self.get_ps_stabilization_delay()
        background, bg_exp = self._get_live_view_background()

        worker = PowerSeriesWorker(
            self.hw,
            powers,
            data_dir,
            metadata,
            background=background,
            background_exposure=bg_exp,
            processing_mode=processing_mode,
            stabilization_delay=stab_delay,
        )
        worker.progress.connect(self._on_ps_progress)
        worker.finished.connect(self._on_ps_finished)
        worker.measurement_ready.connect(self.measurement_ready.emit)
        self._worker = worker

        self.sequence_started.emit(powers, powers[0], 1, data_dir)

        self.power_run_btn.setText("STOP POWER SERIES")
        self.power_run_btn.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold;")
        self.power_run_btn.setEnabled(True)
        self.heating_run_btn.setEnabled(False)
        worker.start()

    def _on_ps_progress(self, step_idx: int, status: str, percent: int) -> None:
        if 0 < step_idx <= self.power_table.rowCount():
            item = self.power_table.item(step_idx - 1, 0)
            if item is not None:
                self.power_table.scrollToItem(item)
        self.step_progress.emit(step_idx, status, percent)

    def _on_ps_finished(self, success: bool, message: str) -> None:
        self.power_run_btn.setText("START POWER SERIES")
        self.power_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.power_run_btn.setEnabled(True)
        self.heating_run_btn.setEnabled(True)

        if success:
            QMessageBox.information(self, "Power Series Complete", message)
        self.sequence_finished.emit(success, message)
        if not success and "aborted" not in message.lower():
            QMessageBox.critical(self, "Power Series Failed", message)

    def _on_run_mapping(self) -> None:
        if self._worker and self._worker.isRunning():
            self.stop_sequence()
            return

        if self.map_table.rowCount() == 0:
            self._on_generate_map()
        if self.map_table.rowCount() == 0:
            return

        points = self.mapping_tab.get_mapping_points()
        if not points:
            QMessageBox.warning(self, "Empty Map", "No valid coordinate points found in the grid table.")
            return

        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        data_dir = os.path.join(self.hw.config.get("paths", {}).get("data_root", "./data"), f"map_{timestamp}")
        metadata = self.hw.collect_metadata()
        processing_mode = self.hw.data_processing_mode
        stab_delay = self.map_stab_spin.value()
        background, bg_exp = self._get_live_view_background()

        worker = MappingWorker(
            self.hw,
            points,
            data_dir,
            metadata,
            background=background,
            background_exposure=bg_exp,
            processing_mode=processing_mode,
            stabilization_delay=stab_delay,
        )
        worker.progress.connect(self._on_mapping_progress)
        worker.finished.connect(self._on_mapping_finished)
        worker.measurement_ready.connect(self.measurement_ready.emit)
        self._worker = worker

        self.map_run_btn.setText("STOP MAPPING")
        self.map_run_btn.setStyleSheet("background-color: #c0392b; color: white; font-weight: bold;")
        self.map_run_btn.setEnabled(True)
        self.heating_run_btn.setEnabled(False)
        self.power_run_btn.setEnabled(False)

        self.sequence_started.emit(points, 0.0, 1, data_dir)
        worker.start()

    def _on_mapping_progress(self, idx: int, status: str, percent: int) -> None:
        if 0 < idx <= self.map_table.rowCount():
            item = self.map_table.item(idx - 1, 0)
            if item is not None:
                self.map_table.scrollToItem(item)
        self.step_progress.emit(idx, status, percent)

    def _on_mapping_finished(self, success: bool, message: str) -> None:
        self.map_run_btn.setText("START MAPPING")
        self.map_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.map_run_btn.setEnabled(True)
        self.heating_run_btn.setEnabled(True)
        self.power_run_btn.setEnabled(True)

        if success:
            QMessageBox.information(self, "Mapping Complete", message)
        self.sequence_finished.emit(success, message)

    def stop_sequence(self) -> None:
        """Public method to abort an active sequence."""
        self.calibration_section.stop_worker()
        if self._worker and self._worker.isRunning():
            stop_fn = getattr(self._worker, "stop", None)
            if callable(stop_fn):
                stop_fn()
            self.heating_run_btn.setText("STOPPING...")
            self.heating_run_btn.setEnabled(False)
            self.power_run_btn.setText("STOPPING...")
            self.power_run_btn.setEnabled(False)
            self.polarization_tab.pol_run_btn.setText("STOPPING...")
            self.polarization_tab.pol_run_btn.setEnabled(False)
            self.map_run_btn.setText("STOPPING...")
            self.map_run_btn.setEnabled(False)
            self.custom_run_btn.setText("STOPPING...")
            self.custom_run_btn.setEnabled(False)

    # ------------------------------------------------------------------
    # Profile persistence
    # ------------------------------------------------------------------
    def export_state(self) -> Dict[str, Any]:
        """Serialize all automation tabs, calibration table, and custom sequences."""
        return {
            "active_tab_index": int(self.seq_tabs.currentIndex()),
            "polarizer_calibration_table": self.calibration_section.export_state(),
            "heating": self.heating_tab.export_state(),
            "power_series": self.power_tab.export_state(),
            "polarization": self.polarization_tab.export_state(),
            "mapping": self.mapping_tab.export_state(),
            "wide_spectrum": self.stitching_tab.export_state(),
            "custom_sequence": self.custom_section.export_state(),
        }

    def import_state(self, state: Dict[str, Any]) -> None:
        """Restore automation tabs, calibration table, and custom sequences from profile state."""
        if "polarizer_calibration_table" in state:
            self.calibration_section.import_state(state["polarizer_calibration_table"])
        else:
            self.calibration_section.populate_table_from_calibration()

        self._update_power_selections(select_min=False)

        if "heating" in state:
            self.heating_tab.import_state(state["heating"])
        if "power_series" in state:
            self.power_tab.import_state(state["power_series"])
        if "polarization" in state:
            self.polarization_tab.import_state(state["polarization"])
        if "mapping" in state:
            self.mapping_tab.import_state(state["mapping"])
        if "wide_spectrum" in state:
            self.stitching_tab.import_state(state["wide_spectrum"])
        if "custom_sequence" in state:
            self.custom_section.import_state(state["custom_sequence"])
        if "active_tab_index" in state:
            idx = int(state["active_tab_index"])
            if 0 <= idx < self.seq_tabs.count():
                self.seq_tabs.setCurrentIndex(idx)
