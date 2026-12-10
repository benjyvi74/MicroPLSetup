"""Tests for experiment profile persistence and hardware-conflict protection."""

import gc
from unittest.mock import MagicMock, patch

from micropl.qt import QApplication
from micropl.core.profile import ProfileManager, sanitize_profile_name
from micropl.gui.main import MainWindow
from micropl.hardware.manager import HardwareManager


def _fresh_manager() -> HardwareManager:
    HardwareManager._instance = None
    return HardwareManager()


def test_sanitize_profile_name():
    assert sanitize_profile_name("WSe2 / Cryo:5K?") == "WSe2 _ Cryo_5K_"
    assert sanitize_profile_name("  macro_map_1  ") == "macro_map_1"


def test_profile_save_load_yaml_and_json_roundtrip(tmp_path):
    profiles_dir = tmp_path / "profiles"
    pm = ProfileManager(profiles_dir=profiles_dir)
    sample = {"hardware": {"default_setup": "Macro PL"}, "custom": [1, 2, 3]}

    yaml_path = pm.save_named_profile("My Experiment", sample)
    assert yaml_path.exists()
    assert yaml_path.suffix == ".yaml"
    assert [p.stem for p in pm.list_profiles()] == ["My Experiment"]

    loaded_yaml = pm.load_file(yaml_path)
    assert loaded_yaml["hardware"]["default_setup"] == "Macro PL"
    assert loaded_yaml["custom"] == [1, 2, 3]
    assert loaded_yaml["profile_version"] == 1

    json_path = tmp_path / "export.json"
    pm.save_file(json_path, sample)
    loaded_json = pm.load_file(json_path)
    assert loaded_json["hardware"]["default_setup"] == "Macro PL"

    assert pm.delete_named_profile(yaml_path) is True
    assert pm.list_profiles() == []


def test_hardware_conflict_detection_and_selective_disconnect():
    hw = _fresh_manager()

    cam_keep = MagicMock()
    cam_keep.is_connected.return_value = True
    cam_conflict = MagicMock()
    cam_conflict.is_connected.return_value = True
    acc_conflict = MagicMock()
    acc_conflict.is_connected.return_value = True
    mono_stale = MagicMock()
    mono_stale.is_connected.return_value = False

    hw.cameras["camera_1"] = cam_keep
    hw.instruments["camera_1"] = cam_keep
    hw.cameras["camera_0"] = cam_conflict
    hw.instruments["camera_0"] = cam_conflict
    hw.instruments["stage_x"] = acc_conflict
    hw.monochromators["mono_1"] = mono_stale
    hw.instruments["mono_1"] = mono_stale

    profile = ProfileManager.build_profile_payload(hw)
    # Disable camera_0, change serial on stage_x, change unique_id on disconnected mono_1, keep camera_1 matching
    for c in profile["hardware"]["cameras"]:
        if c["id"] == "camera_0":
            c["enabled"] = False
    for a in profile["hardware"]["accessories"]:
        if a["id"] == "stage_x":
            a["serial_number"] = "99999999"
    for m in profile["hardware"]["monochromators"]:
        if m["id"] == "mono_1":
            m["unique_id"] = "MonoUpdated"

    conflicts = ProfileManager.detect_hardware_conflicts(hw, profile)
    conflict_ids = {c.instrument_id for c in conflicts}
    assert conflict_ids == {"camera_0", "stage_x"}

    disconnected = ProfileManager.apply_hardware_config(hw, profile, disconnect_conflicts=True)
    assert set(disconnected) == {"camera_0", "stage_x"}
    cam_conflict.disconnect.assert_called_once()
    acc_conflict.disconnect.assert_called_once()
    # Matching connected camera stays alive!
    cam_keep.disconnect.assert_not_called()
    assert hw.cameras["camera_1"] is cam_keep
    # Stale disconnected mono with changed unique_id is purged so reconnect uses new config
    assert "mono_1" not in hw.monochromators


def test_mainwindow_full_profile_roundtrip(tmp_path):
    _fresh_manager()
    app = QApplication.instance() or QApplication([])
    assert app is not None

    win = MainWindow()
    try:
        win.profile_manager = ProfileManager(profiles_dir=tmp_path)

        # 1. Populate meaningful state across Calibration, Heating, Power, Polarization, Mapping, Custom, LiveView
        win.hw.polarizer_calibration.clear()
        win.hw.polarizer_calibration.add_point(1.0, "mW", 12.5)
        win.hw.polarizer_calibration.add_point(5.0, "mW", 45.0)
        win.automation_panel.calibration_section.populate_table_from_calibration()
        win.automation_panel._update_power_selections(select_min=True)

        win.automation_panel.cooling_delay_spin.setValue(3.5)
        win.automation_panel.start_step_spin.setValue(2)
        win.automation_panel._on_add_custom_step()
        win.automation_panel.custom_seq_table.cellWidget(0, 1).setCurrentText("Collect Spectrum")
        win.automation_panel.custom_seq_table.cellWidget(0, 2).setText("flakeA")

        win.automation_panel.map_shape_combo.setCurrentText("Quarter Circle")
        win.automation_panel.map_x_start.setValue(0.0)
        win.automation_panel.map_x_end.setValue(-4.0)
        win.automation_panel.map_x_step.setValue(2.0)
        win.automation_panel.map_y_start.setValue(0.0)
        win.automation_panel.map_y_end.setValue(4.0)
        win.automation_panel.map_y_step.setValue(2.0)

        win.live_view.laser_wl_box.setValue(635.0)
        win.live_view.manual_power_spin.setValue(42.5)
        win.live_view.pixel_dev_box.setValue(-2.5)
        win.live_view.save_path_edit.setText("/tmp/custom_pl_dir")

        # 2. Save profile
        saved_path = win.save_configuration(str(tmp_path / "bench_test.yaml"))
        assert saved_path is not None and saved_path.exists()

        # 3. Mutate state in UI
        win.hw.polarizer_calibration.clear()
        win.automation_panel.calibration_section.populate_table_from_calibration()
        win.automation_panel.cooling_delay_spin.setValue(0.5)
        win.automation_panel.custom_seq_table.setRowCount(0)
        win.automation_panel.map_shape_combo.setCurrentText("Rectangle")
        win.live_view.laser_wl_box.setValue(532.0)
        win.live_view.pixel_dev_box.setValue(0.0)
        win.live_view.save_path_edit.setText("/tmp/other")

        # 4. Reload profile and verify complete restoration
        assert win.load_configuration(str(saved_path)) is True
        assert len(win.hw.polarizer_calibration.points) == 2
        assert win.automation_panel.pol_table.rowCount() == 2
        assert win.automation_panel.cooling_delay_spin.value() == 3.5
        assert win.automation_panel.start_step_spin.value() == 2
        assert win.automation_panel.custom_seq_table.rowCount() == 1
        assert win.automation_panel.get_custom_sequence_steps()[0]["params"]["prefix"] == "flakeA"
        assert win.automation_panel.map_shape_combo.currentText() == "Quarter Circle"
        assert win.live_view.laser_wl_box.value() == 635.0
        assert win.live_view.manual_power_spin.value() == 42.5
        assert win.live_view.pixel_dev_box.value() == -2.5
        assert win.live_view.save_path_edit.text() == "/tmp/custom_pl_dir"
    finally:
        win.close()
        win.deleteLater()
        QApplication.processEvents()
        del win
        gc.collect()


def test_mainwindow_prompts_on_connected_hardware_conflict(tmp_path):
    _fresh_manager()
    app = QApplication.instance() or QApplication([])
    assert app is not None

    win = MainWindow()
    try:
        profile_data = ProfileManager.build_profile_payload(win.hw)
        for a in profile_data["hardware"]["accessories"]:
            if a["id"] == "stage_x":
                a["enabled"] = False

        mock_stage_x = MagicMock()
        mock_stage_x.is_connected.return_value = True
        win.hw.instruments["stage_x"] = mock_stage_x

        with patch("micropl.gui.main.QMessageBox") as mock_msg_cls:
            mock_msg = mock_msg_cls.return_value
            btn_cancel = MagicMock()
            mock_msg.addButton.side_effect = [MagicMock(), MagicMock(), btn_cancel]
            mock_msg.clickedButton.return_value = btn_cancel

            assert win.apply_profile_data(profile_data, prompt_on_conflict=True) is False
            mock_stage_x.disconnect.assert_not_called()
    finally:
        win.close()
        win.deleteLater()
        QApplication.processEvents()
        del win
        gc.collect()
