"""Tests for modular automation package structure and backwards-compatible facade."""

from unittest.mock import MagicMock, patch
import numpy as np

import micropl.gui.automation_panel as legacy_facade
from micropl.gui.automation import (
    AutomationPanel,
    CalibrationSweepWorker,
    CustomSequenceWorker,
    LaserHeatingWorker,
    MappingWorker,
    PolarizationSeriesWorker,
    PowerSeriesWorker,
    format_power_for_filename,
)
from micropl.hardware.manager import HardwareManager
from micropl.qt import QApplication, QComboBox


def test_legacy_facade_reexports():
    assert legacy_facade.AutomationPanel is AutomationPanel
    assert legacy_facade.CalibrationSweepWorker is CalibrationSweepWorker
    assert legacy_facade.LaserHeatingWorker is LaserHeatingWorker
    assert legacy_facade.MappingWorker is MappingWorker
    assert legacy_facade.PolarizationSeriesWorker is PolarizationSeriesWorker
    assert legacy_facade.PowerSeriesWorker is PowerSeriesWorker
    assert legacy_facade.CustomSequenceWorker is CustomSequenceWorker


def test_format_power_for_filename():
    assert format_power_for_filename(5e-7) == "500,0nW"
    assert format_power_for_filename(2.5e-5) == "25,0uW"
    assert format_power_for_filename(1.5e-3) == "1,50mW"


def test_mapping_worker_executes_points(tmp_path):
    HardwareManager._instance = None
    hw = HardwareManager()

    sx = MagicMock()
    sx.is_connected.return_value = True
    sx.is_moving.return_value = False
    sy = MagicMock()
    sy.is_connected.return_value = True
    sy.is_moving.return_value = False
    shutter = MagicMock()
    shutter.is_connected.return_value = True
    cam = MagicMock()
    cam.is_connected.return_value = True
    cam.get_exposure.return_value = 0.01

    hw.instruments["stage_x"] = sx
    hw.instruments["stage_y"] = sy
    hw.instruments["polarizer"] = shutter
    hw.get_spectroscopy_camera = MagicMock(return_value=cam)
    hw.get_wavelength_axis = MagicMock(return_value=np.array([700.0, 701.0, 702.0]))

    worker = MappingWorker(
        hw,
        points=[(0.0, 0.0), (-1.5, 2.0)],
        data_dir=str(tmp_path),
        metadata={},
        stabilization_delay=0.0,
    )
    emitted = []
    worker.measurement_ready.connect(lambda x, y, lbl: emitted.append(lbl))

    with patch("micropl.gui.automation.workers.acquire_spectrum_synchronized", return_value=np.array([5.0, 6.0, 7.0])), \
         patch("micropl.gui.automation.workers.time.sleep"):
        worker._execute_mapping()

    assert emitted == ["map_idx_001_X_0,000_Y_0,000", "map_idx_002_X_-1,500_Y_2,000"]
    assert (tmp_path / "map_idx_001_X_0,000_Y_0,000.csv").exists()
    assert (tmp_path / "map_idx_002_X_-1,500_Y_2,000.csv").exists()


def test_custom_sequence_reorder_keeps_action_combo_reconnect():
    app = QApplication.instance() or QApplication([])
    panel = AutomationPanel()
    try:
        panel._on_add_custom_step()
        panel._on_add_custom_step()
        act_combo = panel.custom_seq_table.cellWidget(1, 1)
        assert isinstance(act_combo, QComboBox)
        act_combo.setCurrentText("Collect Spectrum")

        # Drag row 1 above row 0; cloned combo must still update col 2 when action changes
        panel.custom_seq_table.move_rows([1], 0)
        cloned_combo = panel.custom_seq_table.cellWidget(0, 1)
        assert isinstance(cloned_combo, QComboBox)
        cloned_combo.setCurrentText("Shutter (linked)")
        cloned_param = panel.custom_seq_table.cellWidget(0, 2)
        assert isinstance(cloned_param, QComboBox)
        assert cloned_param.itemText(0) == "Open"
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
