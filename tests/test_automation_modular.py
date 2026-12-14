"""Tests for modular automation package structure and backwards-compatible facade."""

import gc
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

        # Verify updated UI titles/button labels
        assert panel.calibration_section.pol_import_btn.text() == "Import"
        assert panel.calibration_section.pol_export_btn.text() == "Export"
        assert panel.custom_section.title() == "Custom Sequence Editor"
        assert not any(btn.text() == "Repeat / Loop..." for btn in panel.custom_section.findChildren(type(panel.calibration_section.pol_import_btn)))

        # Switching to Repeat / Loop clears Label/Comment and keeps Wait renamed to Wait
        panel.custom_seq_table.item(0, 3).setText("old label")
        cloned_combo.setCurrentText("Repeat / Loop")
        assert panel.custom_seq_table.item(0, 3).text() == ""
        assert cloned_combo.itemText(0) == "Wait"
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
        del panel
        HardwareManager._instance = None
        gc.collect()


def test_polarizer_calibration_export_and_import(tmp_path):
    import json

    app = QApplication.instance() or QApplication([])
    HardwareManager._instance = None
    panel = AutomationPanel()
    cal = panel.calibration_section
    try:
        # Row 0: calibrated 1.0 mW, Row 1: uncalibrated 500 uW, Row 2: uncalibrated 5.0 mW
        cal.import_state(
            {
                "rows": [
                    {"power": 1.0, "unit": "mW", "angle": "22.500", "status": "Done"},
                    {"power": 5.0, "unit": "mW", "angle": "---", "status": "Ready"},
                    {"power": 500.0, "unit": "µW", "angle": "---", "status": "Ready"},
                ]
            }
        )

        export_path = tmp_path / "power_targets.json"
        with patch("micropl.gui.automation.calibration_section.QFileDialog.getSaveFileName", return_value=(str(export_path), "JSON Files (*.json)")), \
             patch("micropl.gui.automation.calibration_section.QMessageBox.information"):
            cal.save_pol_cal()

        exported = json.loads(export_path.read_text(encoding="utf-8"))
        # Export includes all rows (even uncalibrated), sorted by physical power, with no angle key
        assert exported == [
            {"power": 500.0, "unit": "µW"},
            {"power": 1.0, "unit": "mW"},
            {"power": 5.0, "unit": "mW"},
        ]

        # Now import [250 uW, 1.0 mW, 2.0 mW] into a table containing calibrated 1.0 mW + uncalibrated 5.0 mW:
        # - Uncalibrated 5.0 mW must be deleted
        # - Calibrated 1.0 mW must be kept with angle 22.500 and NOT duplicated
        # - 250 uW and 2.0 mW are added as Ready/--- and sorted
        cal.import_state(
            {
                "rows": [
                    {"power": 1.0, "unit": "mW", "angle": "22.500", "status": "Done"},
                    {"power": 5.0, "unit": "mW", "angle": "---", "status": "Ready"},
                ]
            }
        )
        import_path = tmp_path / "import_targets.json"
        import_path.write_text(
            json.dumps(
                [
                    {"power": 2.0, "unit": "mW"},
                    {"power": 1.0, "unit": "mW"},
                    {"power": 250.0, "unit": "µW"},
                ]
            ),
            encoding="utf-8",
        )
        with patch("micropl.gui.automation.calibration_section.QFileDialog.getOpenFileName", return_value=(str(import_path), "JSON Files (*.json)")), \
             patch("micropl.gui.automation.calibration_section.QMessageBox.information"):
            cal.load_pol_cal()

        rows = cal.export_state()["rows"]
        assert rows == [
            {"power": 250.0, "unit": "µW", "angle": "---", "status": "Ready"},
            {"power": 1.0, "unit": "mW", "angle": "22.500", "status": "Done"},
            {"power": 2.0, "unit": "mW", "angle": "---", "status": "Ready"},
        ]
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
        del panel
        HardwareManager._instance = None
        gc.collect()


def test_sequence_tabs_import_export_and_calibration_autosort(tmp_path):
    import json

    app = QApplication.instance() or QApplication([])
    HardwareManager._instance = None
    panel = AutomationPanel()
    cal = panel.calibration_section
    try:
        # Verify Import/Export buttons exist on all 4 sequence tabs
        assert panel.heating_tab.heating_import_btn.text() == "Import"
        assert panel.heating_tab.heating_export_btn.text() == "Export"
        assert panel.power_tab.power_import_btn.text() == "Import"
        assert panel.power_tab.power_export_btn.text() == "Export"
        assert panel.polarization_tab.pol_import_btn.text() == "Import"
        assert panel.polarization_tab.pol_export_btn.text() == "Export"
        assert panel.mapping_tab.map_import_btn.text() == "Import"
        assert panel.mapping_tab.map_export_btn.text() == "Export"

        # 1. Calibration table keeps itself sorted when unsorted points are edited/added
        cal.import_state(
            {
                "rows": [
                    {"power": 5.0, "unit": "mW", "angle": "30.000", "status": "Done"},
                    {"power": 500.0, "unit": "µW", "angle": "---", "status": "Ready"},
                ]
            }
        )
        assert [r["power"] for r in cal.export_state()["rows"]] == [500.0, 5.0]

        # 2. Importing a Power Series sequence adds missing uncalibrated powers to cal table (sorted)
        power_seq_path = tmp_path / "power_seq.json"
        power_seq_path.write_text(
            json.dumps(
                {
                    "start_power_w": 1e-4,   # 100 uW (missing)
                    "end_power_w": 5e-3,     # 5 mW (already calibrated)
                    "steps": [1e-4, 2e-3, 5e-3],  # 2 mW is missing
                }
            ),
            encoding="utf-8",
        )
        with patch("micropl.gui.automation.helpers.QFileDialog.getOpenFileName", return_value=(str(power_seq_path), "JSON Files (*.json)")):
            panel.power_tab._on_import_sequence()

        cal_rows = cal.export_state()["rows"]
        assert [(r["power"], r["unit"], r["angle"]) for r in cal_rows] == [
            (100.0, "µW", "---"),
            (500.0, "µW", "---"),
            (2.0, "mW", "---"),
            (5.0, "mW", "30.000"),
        ]

        # 3. Importing a Laser Heating sequence adds missing step/meas powers to cal table (sorted)
        heating_seq_path = tmp_path / "heating_seq.json"
        heating_seq_path.write_text(
            json.dumps(
                {
                    "meas_power_w": 5e-5,  # 50 uW (missing)
                    "bulk_power_w": 5e-3,
                    "steps": [{"target_w": 1e-2, "label": "10 mW", "duration": 2.0}],  # 10 mW (missing)
                }
            ),
            encoding="utf-8",
        )
        with patch("micropl.gui.automation.helpers.QFileDialog.getOpenFileName", return_value=(str(heating_seq_path), "JSON Files (*.json)")):
            panel.heating_tab._on_import_sequence()

        cal_rows = cal.export_state()["rows"]
        assert [(r["power"], r["unit"], r["angle"]) for r in cal_rows] == [
            (50.0, "µW", "---"),
            (100.0, "µW", "---"),
            (500.0, "µW", "---"),
            (2.0, "mW", "---"),
            (5.0, "mW", "30.000"),
            (10.0, "mW", "---"),
        ]
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
        del panel
        HardwareManager._instance = None
        gc.collect()
