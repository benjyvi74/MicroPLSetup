from unittest.mock import MagicMock, patch
import numpy as np

from micropl.hardware.manager import HardwareManager
from micropl.core.hardware_service import HardwareWorker
from micropl.gui.automation_panel import PolarizationSeriesWorker


def _fresh_manager() -> HardwareManager:
    HardwareManager._instance = None
    return HardwareManager()


def test_default_yaml_contains_hwp_accessories():
    hw = _fresh_manager()
    accessories = {acc["id"]: acc for acc in hw.config["hardware"]["accessories"]}

    for acc_id, expected_name in [("hwp1", "Half-Wave Plate 1"), ("hwp2", "Half-Wave Plate 2")]:
        assert acc_id in accessories
        acc = accessories[acc_id]
        assert acc["name"] == expected_name
        assert acc["driver"] == "kdc101"
        assert acc["scale"] == "PRM1-Z8"
        assert acc["enabled"] is True
        assert acc["serial_number"]

    panel_order = hw.config["hardware"]["ui"]["panel_order"]
    assert "hwp1" in panel_order
    assert "hwp2" in panel_order


def test_hardware_manager_hwp_properties_and_presets():
    hw = _fresh_manager()
    mock_hwp1 = MagicMock()
    mock_hwp2 = MagicMock()
    hw.instruments["hwp1"] = mock_hwp1
    hw.instruments["hwp2"] = mock_hwp2

    assert hw.hwp1 is mock_hwp1
    assert hw.hwp2 is mock_hwp2

    hw.apply_preset_by_name("Macro PL")
    accessories = {acc["id"]: acc for acc in hw.config["hardware"]["accessories"]}
    assert set(accessories.keys()) == {"stage_x", "stage_y"}
    assert accessories["stage_x"]["enabled"] is True
    assert accessories["stage_y"]["enabled"] is True
    assert [c["id"] for c in hw.config["hardware"]["cameras"]] == ["camera_1"]
    assert [m["id"] for m in hw.config["hardware"]["monochromators"]] == ["mono_1"]

    hw.apply_preset_by_name("IR micro PL - iDus Si")
    accessories = {acc["id"]: acc for acc in hw.config["hardware"]["accessories"]}
    assert accessories["hwp1"]["enabled"] is True
    assert accessories["hwp2"]["enabled"] is True
    assert "stage_x" not in accessories
    assert "stage_y" not in accessories
    assert [m["id"] for m in hw.config["hardware"]["monochromators"]] == ["mono_0"]
    assert len(hw.config["hardware"]["cameras"]) == 4

    # Switching back to Macro PL restores stage_x, stage_y, mono_1, and keeps only camera_1
    hw.apply_preset_by_name("Macro PL - iDus Si")
    accessories = {acc["id"]: acc for acc in hw.config["hardware"]["accessories"]}
    assert set(accessories.keys()) == {"stage_x", "stage_y"}
    assert accessories["stage_x"]["enabled"] is True
    assert accessories["stage_y"]["enabled"] is True
    assert [c["id"] for c in hw.config["hardware"]["cameras"]] == ["camera_1"]
    assert [m["id"] for m in hw.config["hardware"]["monochromators"]] == ["mono_1"]


def test_hardware_worker_polls_hwp1_and_hwp2():
    hw = _fresh_manager()
    mock_hwp1 = MagicMock()
    mock_hwp1._lock = MagicMock()
    mock_hwp1._lock.acquire.return_value = True
    mock_hwp1.is_connected.return_value = True
    mock_hwp1.get_position.return_value = 45.0
    mock_hwp1.is_moving.return_value = False

    mock_hwp2 = MagicMock()
    mock_hwp2._lock = MagicMock()
    mock_hwp2._lock.acquire.return_value = True
    mock_hwp2.is_connected.return_value = True
    mock_hwp2.get_position.return_value = 22.5
    mock_hwp2.is_moving.return_value = True

    hw.instruments["hwp1"] = mock_hwp1
    hw.instruments["hwp2"] = mock_hwp2

    worker = HardwareWorker(hw)
    hwp1_positions = []
    hwp1_statuses = []
    hwp2_positions = []
    hwp2_statuses = []

    worker.hwp1_pos_changed.connect(hwp1_positions.append)
    worker.hwp1_status_changed.connect(lambda c, m: hwp1_statuses.append((c, m)))
    worker.hwp2_pos_changed.connect(hwp2_positions.append)
    worker.hwp2_status_changed.connect(lambda c, m: hwp2_statuses.append((c, m)))

    worker._poll_hwp()

    assert hwp1_positions == [45.0]
    assert hwp1_statuses == [(True, False)]
    assert hwp2_positions == [22.5]
    assert hwp2_statuses == [(True, True)]


def test_polarization_series_worker_executes_sweep(tmp_path):
    hw = _fresh_manager()
    mock_hwp1 = MagicMock()
    mock_hwp1.is_connected.return_value = True
    mock_hwp1.is_moving.return_value = False

    mock_shutter = MagicMock()
    mock_cam = MagicMock()
    mock_cam.is_connected.return_value = True
    mock_cam.get_exposure.return_value = 0.01

    hw.instruments["hwp1"] = mock_hwp1
    hw.instruments["polarizer"] = mock_shutter
    hw.get_spectroscopy_camera = MagicMock(return_value=mock_cam)
    hw.get_wavelength_axis = MagicMock(return_value=np.array([800.0, 801.0, 802.0]))

    worker = PolarizationSeriesWorker(
        hw,
        device_id="hwp1",
        angles=[0.0, 45.0],
        data_dir=str(tmp_path),
        metadata={},
        stabilization_delay=0.0,
    )

    measurements = []
    finished_events = []
    worker.measurement_ready.connect(lambda x, y, lbl: measurements.append((lbl, y.tolist())))
    worker.finished.connect(lambda ok, msg: finished_events.append((ok, msg)))

    with patch("micropl.gui.automation.workers.acquire_spectrum_synchronized", return_value=np.array([10.0, 20.0, 30.0])), \
         patch("micropl.gui.automation.workers.time.sleep"):
        worker._execute_sequence()

    assert [call.args[0] for call in mock_hwp1.move_to.call_args_list] == [0.0, 45.0]
    assert len(measurements) == 2
    assert measurements[0][0] == "pol_001_hwp1_0,00deg"
    assert measurements[1][0] == "pol_002_hwp1_45,00deg"
    assert finished_events[0][0] is True
    assert (tmp_path / "pol_001_hwp1_0,00deg.csv").exists()
    assert (tmp_path / "pol_002_hwp1_45,00deg.csv").exists()


def test_setup_tab_add_remove_standardized_accessories_and_live_shutter_rename(monkeypatch):
    import gc
    from micropl.qt import QApplication, QDialog
    from micropl.gui.setup_tab import AddAccessoryDialog, SetupTab
    from micropl.gui.equipment_sidebar import EquipmentSidebar

    app = QApplication.instance() or QApplication([])
    hw = _fresh_manager()
    assert hw.config["acquisition"]["objective_lenses"] == ["20x", "40x", "63x", "None"]

    tab = SetupTab(hw)
    sidebar = EquipmentSidebar(hw)
    try:
        assert not hasattr(tab, "acc_type_combo")
        initial_rows = tab.acc_table.rowCount()

        # 1. Verify AddAccessoryDialog auto-ID/Name and custom parameters via _on_add_accessory
        queued_configs = [
            ("Power Meter", {"port": "USB0::PM1", "wavelength": 800}),
            ("Rotation Stage", {"serial_number": "27000123", "velocity": 15.0}),
            ("Translation Stage", {"serial_number": "27000456", "physical_limit": 25.0}),
        ]

        def fake_exec(dlg: AddAccessoryDialog) -> int:
            kind, overrides = queued_configs.pop(0)
            dlg.type_combo.setCurrentText(kind)
            drivers = [dlg.driver_combo.itemText(i) for i in range(dlg.driver_combo.count())]
            if kind == "Power Meter":
                assert drivers == ["pm100"]
            elif kind == "Rotation Stage":
                assert drivers == ["kdc101"]
                assert [dlg.scale_combo.itemText(i) for i in range(dlg.scale_combo.count())] == ["PRM1-Z8"]
                assert dlg.velocity_spin.suffix() == " °/s"
                assert dlg.accel_spin.suffix() == " °/s²"
                assert dlg.zero_offset_spin.suffix() == " °"
            else:
                assert drivers == ["kdc101"]
                assert [dlg.scale_combo.itemText(i) for i in range(dlg.scale_combo.count())] == ["MTS50-Z8"]
                assert dlg.velocity_spin.suffix() == " mm/s"
                assert dlg.accel_spin.suffix() == " mm/s²"
                assert dlg.zero_offset_spin.suffix() == " mm"
            if "port" in overrides:
                dlg.port_edit.setText(overrides["port"])
            if "wavelength" in overrides:
                dlg.wavelength_spin.setValue(overrides["wavelength"])
            if "serial_number" in overrides:
                dlg.serial_edit.setText(overrides["serial_number"])
            if "velocity" in overrides:
                dlg.velocity_spin.setValue(overrides["velocity"])
            if "physical_limit" in overrides:
                dlg.physical_limit_spin.setValue(overrides["physical_limit"])
            dlg._on_accept()
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(AddAccessoryDialog, "exec", fake_exec)

        tab._on_add_accessory()
        tab._on_add_accessory()
        tab._on_add_accessory()

        assert tab.acc_table.rowCount() == initial_rows + 3
        added_ids = [tab.acc_table.item(r, 3).text() for r in range(initial_rows, initial_rows + 3)]
        assert added_ids == ["pm_1", "rot_1", "trans_1"]
        assert tab.acc_table.item(initial_rows, 4).text() == "N/A"  # pm_1 has N/A serial
        assert tab.acc_table.item(initial_rows + 1, 4).text() == "27000123"
        assert tab.acc_table.item(initial_rows + 2, 4).text() == "27000456"

        # 2. Renaming an enabled KDC101 accessory updates shutter_combo immediately
        rot_row = initial_rows + 1
        tab.acc_table.item(rot_row, 1).setText("Custom Rotator")
        idx = tab.shutter_combo.findData("rot_1")
        assert idx >= 0
        assert tab.shutter_combo.itemText(idx) == "Custom Rotator (rot_1)"

        # 3. Collected configs preserve scale/custom dialog fields for newly added accessories
        collected = {a["id"]: a for a in tab._collect_accessories()}
        assert collected["pm_1"]["driver"] == "pm100"
        assert collected["pm_1"]["port"] == "USB0::PM1"
        assert collected["pm_1"]["wavelength"] == 800
        assert collected["rot_1"]["scale"] == "PRM1-Z8"
        assert collected["rot_1"]["velocity"] == 15.0
        assert collected["trans_1"]["scale"] == "MTS50-Z8"
        assert collected["trans_1"]["physical_limit"] == 25.0

        # 4. EquipmentSidebar dynamically renders pm_1, rot_1, trans_1 panels
        hw.config["hardware"]["accessories"] = tab._collect_accessories()
        sidebar.rebuild()
        wrapper_ids = [w.acc_id for w in sidebar._wrappers]
        assert {"pm_1", "rot_1", "trans_1"}.issubset(wrapper_ids)

        # 5. Removing selected row updates table & shutter combo immediately
        tab.acc_table.selectRow(rot_row)
        tab._on_remove_accessory()
        assert tab.shutter_combo.findData("rot_1") == -1
    finally:
        sidebar.close()
        sidebar.deleteLater()
        tab.close()
        tab.deleteLater()
        app.processEvents()
        HardwareManager._instance = None
        gc.collect()


def test_setup_tab_add_remove_camera_dialog(monkeypatch):
    import gc
    from micropl.qt import QApplication, QDialog, QMessageBox
    from micropl.gui.setup_tab import AddCameraDialog, SetupTab

    app = QApplication.instance() or QApplication([])
    hw = _fresh_manager()
    tab = SetupTab(hw)
    try:
        initial_rows = tab.cameras_table.rowCount()
        assert hasattr(tab, "cam_add_btn") and hasattr(tab, "cam_remove_btn")
        warnings: list[str] = []
        monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: warnings.append(f"{title}: {text}"))

        def fake_exec(dlg: AddCameraDialog) -> int:
            assert dlg.id_edit.text() == f"camera_{initial_rows}"
            assert dlg.name_edit.text() == f"Camera {initial_rows}"
            assert dlg.index_spin.value() == initial_rows
            dlg.model_combo.setCurrentText("DU420_BR,DD")
            assert [dlg.role_combo.itemText(i) for i in range(dlg.role_combo.count())] == [
                "spectroscopy",
                "visualisation",
            ]
            assert dlg.role_combo.currentText() == "spectroscopy"
            assert dlg.temp_spin.value() == -70
            assert dlg.det_w_spin.value() == 1024
            assert dlg.det_h_spin.value() == 256
            dlg.serial_edit.setText("99887")
            # Duplicate camera_index=0 should be rejected
            dlg.index_spin.setValue(0)
            dlg._on_accept()
            assert len(warnings) == 1
            assert "Camera index 0" in warnings[0]
            assert dlg.result() != QDialog.DialogCode.Accepted
            # Valid unused index succeeds
            dlg.index_spin.setValue(initial_rows)
            dlg._on_accept()
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(AddCameraDialog, "exec", fake_exec)
        tab._on_add_camera()

        assert tab.cameras_table.rowCount() == initial_rows + 1
        collected = {c["id"]: c for c in tab._collect_cameras()}
        new_cam = collected[f"camera_{initial_rows}"]
        assert new_cam["name"] == f"Camera {initial_rows}"
        assert new_cam["model"] == "DU420_BR,DD"
        assert new_cam["driver"] == "andor_camera"
        assert new_cam["role"] == "spectroscopy"
        assert new_cam["serial_number"] == 99887
        assert new_cam["detector_size"] == [1024, 256]
        assert new_cam["temperature"] == -70
        assert new_cam["fan_mode"] == "full"

        tab.cameras_table.selectRow(initial_rows)
        tab._on_remove_camera()
        assert tab.cameras_table.rowCount() == initial_rows
    finally:
        tab.close()
        tab.deleteLater()
        app.processEvents()
        HardwareManager._instance = None
        gc.collect()


def test_setup_tab_add_remove_monochromator_dialog(monkeypatch):
    import gc
    from micropl.qt import QApplication, QDialog
    from micropl.gui.setup_tab import AddMonochromatorDialog, SetupTab

    app = QApplication.instance() or QApplication([])
    hw = _fresh_manager()
    tab = SetupTab(hw)
    try:
        initial_rows = tab.mono_table.rowCount()
        assert hasattr(tab, "mono_add_btn") and hasattr(tab, "mono_remove_btn")

        def fake_exec(dlg: AddMonochromatorDialog) -> int:
            assert dlg.id_edit.text() == f"mono_{initial_rows}"
            assert dlg.name_edit.text() == f"Spectrometer {initial_rows}"
            dlg.model_combo.setCurrentText("Horiba FHR640")
            assert [dlg.driver_combo.itemText(i) for i in range(dlg.driver_combo.count())] == ["horiba_serial"]
            assert dlg.grating_type_combo.currentText() == "manual"
            assert dlg.gratings_table.rowCount() == 3
            assert dlg.gratings_table.cellWidget(1, 1).value() == 0
            assert dlg.gratings_table.cellWidget(1, 1).specialValueText() == "None"
            dlg.port_edit.setText("COM5")
            dlg._on_accept()
            return QDialog.DialogCode.Accepted

        monkeypatch.setattr(AddMonochromatorDialog, "exec", fake_exec)
        tab._on_add_monochromator()

        assert tab.mono_table.rowCount() == initial_rows + 1
        collected = {m["id"]: m for m in tab._collect_monos()}
        new_mono = collected[f"mono_{initial_rows}"]
        assert new_mono["name"] == f"Spectrometer {initial_rows}"
        assert new_mono["driver"] == "horiba_serial"
        assert new_mono["grating_type"] == "manual"
        assert new_mono["port"] == "COM5"
        assert new_mono["gratings"] == [600, 1200, 1800]
        assert new_mono["grating_blazes"] == [750, None, 500]
        assert new_mono["calibration"]["focal_length_mm"] == 639.23

        tab.mono_table.selectRow(initial_rows)
        tab._on_remove_monochromator()
        assert tab.mono_table.rowCount() == initial_rows
    finally:
        tab.close()
        tab.deleteLater()
        app.processEvents()
        HardwareManager._instance = None
        gc.collect()


def test_panel_connection_failure_popups(monkeypatch):
    import gc
    from micropl.qt import QApplication, QMessageBox
    from micropl.gui.monochromator_panel import MonochromatorPanel
    from micropl.gui.polarizer_panel import RotationStagePanel
    from micropl.gui.stage_panel import StagePanel
    from micropl.gui.live_view import LiveView

    app = QApplication.instance() or QApplication([])
    hw = _fresh_manager()
    errors: list[tuple[str, str]] = []
    monkeypatch.setattr(QMessageBox, "critical", lambda _p, title, text: errors.append((title, text)))

    mono_panel = MonochromatorPanel()
    rot_panel = RotationStagePanel("polarizer", "Polarizer")
    stage_panel = StagePanel()
    live_view = LiveView()
    try:
        mono_panel.sig_connect_failed.emit("USB timeout")
        rot_panel.sig_connect_failed.emit("Motor not found")
        stage_panel.sig_connect_failed.emit("Stage X offline")
        live_view.sig_cam_connect_failed.emit("camera_1", "SDK error")
        app.processEvents()

        assert len(errors) == 4
        assert "Monochromator" in errors[0][1] and "USB timeout" in errors[0][1]
        assert "Polarizer" in errors[1][1] and "Motor not found" in errors[1][1]
        assert "Stage X offline" in errors[2][1]
        assert "camera_1" in errors[3][1] and "SDK error" in errors[3][1]
    finally:
        from micropl.gui.plot import _cleanup_plot_host
        _cleanup_plot_host(live_view)
        for w in (mono_panel, rot_panel, stage_panel, live_view):
            w.close()
            w.deleteLater()
        app.processEvents()
        HardwareManager._instance = None
        gc.collect()


def test_connect_all_error_summary_popup(monkeypatch):
    import gc
    from pyqtgraph.graphicsItems.ViewBox.ViewBox import ViewBox
    from micropl.qt import QApplication, QMessageBox
    from micropl.gui.main import MainWindow

    ViewBox.AllViews.clear()
    app = QApplication.instance() or QApplication([])
    _fresh_manager()
    warnings: list[tuple[str, str]] = []
    monkeypatch.setattr(QMessageBox, "warning", lambda _p, title, text: warnings.append((title, text)))

    win = MainWindow()
    try:
        win.connect_action.setEnabled(False)
        win.sig_connect_all_finished.emit("Hardware connected with errors")
        win.sig_connect_all_failed.emit(
            "The following devices failed to connect:\n\n"
            "• Camera Andor iDus Si (camera_1): SDK error\n"
            "• Power Meter (pm100): VISA timeout"
        )
        app.processEvents()

        assert win.connect_action.isEnabled() is True
        assert win.statusbar.currentMessage() == "Hardware connected with errors"
        assert len(warnings) == 1
        assert "Connect All" in warnings[0][0]
        assert "camera_1" in warnings[0][1]
        assert "pm100" in warnings[0][1]
    finally:
        win.close()
        win.deleteLater()
        app.processEvents()
        HardwareManager._instance = None
        gc.collect()


def test_measurement_panel_polar_plot():
    import gc
    from pyqtgraph.graphicsItems.ViewBox.ViewBox import ViewBox
    from micropl.qt import QApplication
    from micropl.gui.measurement_panel import MeasurementPanel

    ViewBox.AllViews.clear()
    app = QApplication.instance() or QApplication([])
    _fresh_manager()
    panel = MeasurementPanel()
    try:
        angles = [0.0, 45.0, 90.0, 135.0, 180.0]
        panel.on_sequence_started(angles, 0.0, start_index=1)
        assert panel.monitor_tabs.tabText(panel.monitor_tabs.currentIndex()) == "Polar Plot"

        wl = np.linspace(880.0, 920.0, 64)
        for i, ang in enumerate(angles, start=1):
            amp = 100.0 + 400.0 * np.cos(np.deg2rad(2.0 * ang)) ** 2
            y = np.full_like(wl, amp)
            label = f"pol_{i:03d}_hwp1_{ang:.2f}deg".replace(".", ",")
            panel.on_measurement_ready(wl, y, label)

        assert hasattr(panel, "polar_angle_scale_combo")
        assert panel.polar_angle_scale_combo.currentData() == 2.0
        assert not hasattr(panel, "polar_metric_combo")
        assert len(panel._polar_data) == len(angles)
        assert len(panel.polar_plot.scatter.points()) == len(angles)

        # Switching to 1x (Polarizer) updates plotted angles without changing stored data
        idx_1x = panel.polar_angle_scale_combo.findData(1.0)
        assert idx_1x >= 0
        panel.polar_angle_scale_combo.setCurrentIndex(idx_1x)
        # 45 deg at 1x -> (x, y) = (val * cos(45°), val * sin(45°)) with x > 0, y > 0
        pt_1x = panel.polar_plot.scatter.points()[1].pos()
        assert pt_1x.x() > 0 and pt_1x.y() > 0

        # Switching back to 2x (HWP) -> 45 deg becomes 90 deg -> x ~ 0, y > 0
        idx_2x = panel.polar_angle_scale_combo.findData(2.0)
        panel.polar_angle_scale_combo.setCurrentIndex(idx_2x)
        pt_2x = panel.polar_plot.scatter.points()[1].pos()
        assert pt_2x.x() > 0 and abs(pt_2x.y()) < 1e-6

        # Offset presets & custom spinbox
        assert hasattr(panel, "polar_offset_combo")
        assert hasattr(panel, "polar_offset_spin")
        assert panel.polar_offset_spin.value() == 0.0
        tisaph_idx = panel.polar_offset_combo.findText("Ti:Sapphire Laser Polarizer")
        assert tisaph_idx >= 0
        panel.polar_offset_combo.setCurrentIndex(tisaph_idx)
        assert panel.polar_offset_spin.value() == 90.0
        # With 1x scale and 90 deg offset, stage angle 90 deg (index 2) plots at 0 deg -> x > 0, y ~ 0
        panel.polar_angle_scale_combo.setCurrentIndex(idx_1x)
        pt_90_zeroed = next(
            p.pos() for p in panel.polar_plot.scatter.points() if p.data()["index"] == 2
        )
        assert pt_90_zeroed.x() > 0 and abs(pt_90_zeroed.y()) < 1e-6
        # Custom numeric offset switches combo to "Custom"
        panel.polar_offset_spin.setValue(30.0)
        assert panel.polar_offset_combo.currentText() == "Custom"
        panel.polar_offset_spin.setValue(0.0)
        assert panel.polar_offset_combo.currentData() == 0.0

        # Clicking a polar point or clicking away preserves user zoom
        panel.polar_plot.pw.setXRange(-100.0, 100.0, padding=0.0)
        panel.polar_plot.pw.setYRange(-100.0, 100.0, padding=0.0)
        zoomed_xr = panel.polar_plot.pw.getViewBox().viewRange()[0]

        panel._on_polar_point_clicked(1)
        assert panel._selected_polar_idx == 1
        assert "45.00°" in panel.live_plot_group.title()
        assert panel.polar_plot.pw.getViewBox().viewRange()[0] == zoomed_xr

        # Clicking away (empty space) clears selection and yellow highlight without resetting zoom
        panel._on_polar_point_clicked(-1)
        assert panel._selected_polar_idx == -1
        assert panel.polar_plot._selected_index == -1
        assert panel.polar_plot.pw.getViewBox().viewRange()[0] == zoomed_xr
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
        ViewBox.AllViews.clear()
        HardwareManager._instance = None
        gc.collect()


def test_polarization_with_power_meter_detector(tmp_path):
    import gc
    from micropl.qt import QApplication
    from micropl.gui.automation.polarization_tab import PolarizationSeriesTab
    from micropl.gui.automation.workers import PolarizationSeriesWorker

    app = QApplication.instance() or QApplication([])
    hw = _fresh_manager()
    tab = PolarizationSeriesTab(hw, on_run_clicked=lambda: None)
    try:
        items = [tab.pol_detector_combo.itemData(i) for i in range(tab.pol_detector_combo.count())]
        assert "camera:camera_1" in items
        assert "power_meter:pm100" in items

        pm_idx = tab.pol_detector_combo.findData("power_meter:pm100")
        assert pm_idx >= 0
        tab.pol_detector_combo.setCurrentIndex(pm_idx)
        assert not tab.pol_wide_chk.isEnabled()
        assert tab.get_polarization_detector() == ("power_meter", "pm100")

        state = tab.export_state()
        assert state["detector_type"] == "power_meter"
        assert state["detector_id"] == "pm100"
    finally:
        tab.close()
        tab.deleteLater()
        app.processEvents()

    # Worker execution with power meter detector
    rotator = MagicMock()
    rotator.is_connected.return_value = True
    rotator.is_moving.return_value = False
    pm = MagicMock()
    pm.is_connected.return_value = True
    pm.read_power.side_effect = [1.0e-4, 2.5e-4, 4.0e-4]

    hw.instruments["hwp1"] = rotator
    hw.instruments["pm100"] = pm

    emitted = []
    worker = PolarizationSeriesWorker(
        hw,
        device_id="hwp1",
        angles=[0.0, 22.5, 45.0],
        data_dir=str(tmp_path),
        metadata={},
        stabilization_delay=0.0,
        detector_type="power_meter",
        detector_id="pm100",
    )
    worker.measurement_ready.connect(lambda x, y, lbl: emitted.append((float(y[0]), lbl)))
    with patch("micropl.gui.automation.workers.time.sleep", return_value=None):
        worker._execute_sequence()

    assert [e[0] for e in emitted] == [1.0e-4, 2.5e-4, 4.0e-4]
    summary_csv = tmp_path / "polarization_power_hwp1.csv"
    assert summary_csv.exists()
    text = summary_csv.read_text()
    assert "Stage Angle (deg)" in text
    assert "Polarization Angle (deg)" not in text
    assert "2.500000e-04" in text

    # Importing polarization_power_*.csv in MeasurementPanel recovers Polar Plot without adding to Spectrum/History
    from pyqtgraph.graphicsItems.ViewBox.ViewBox import ViewBox
    from micropl.gui.measurement_panel import MeasurementPanel

    ViewBox.AllViews.clear()
    panel = MeasurementPanel()
    try:
        with patch("micropl.gui.measurement_panel.QFileDialog.getOpenFileNames", return_value=([str(summary_csv)], "")):
            panel._on_import_spectra()
        assert len(panel._polar_data) == 3
        assert len(panel.polar_plot.scatter.points()) == 3
        assert len(panel._history_data) == 0
        assert panel.history_list.count() == 1
        assert panel.history_list.topLevelItemCount() == 1
        folder_item = panel.history_list.topLevelItem(0)
        assert folder_item.text(0) == tmp_path.name
        assert folder_item.child(0).text(0) == "polarization_power_hwp1.csv"
        assert panel.monitor_tabs.tabText(panel.monitor_tabs.currentIndex()) == "Polar Plot"
        panel._on_polar_point_clicked(1)
        assert panel._selected_polar_idx == 1

        # Importing a second polarization power CSV and selecting both overlays them in different colors
        second_csv = tmp_path / "polarization_power_polarizer.csv"
        second_csv.write_text(
            "# MicroPL Polarization Power Data\n"
            "Step,Stage Angle (deg),Power (W)\n"
            "1,0.0,5.0e-5\n"
            "2,45.0,1.5e-4\n"
            "3,90.0,3.0e-4\n",
            encoding="utf-8",
        )
        with patch("micropl.gui.measurement_panel.QFileDialog.getOpenFileNames", return_value=([str(second_csv)], "")):
            panel._on_import_spectra()
        assert folder_item.childCount() == 2
        # Set 90 deg offset on first file, keep 0 deg on second file
        folder_item.child(0).setSelected(True)
        panel.polar_offset_spin.setValue(90.0)
        folder_item.child(1).setSelected(True)
        assert not hasattr(panel, "polar_series_combo")
        assert len(panel._polar_series) == 2
        assert panel._polar_series[0]["offset"] == 90.0
        assert panel._polar_series[1]["offset"] == 0.0
        assert not panel.polar_offset_combo.isEnabled()
        assert not panel.polar_offset_spin.isEnabled()
        assert len(panel.polar_plot._extra_curves) == 1
        assert len(panel.polar_plot.scatter.points()) == 6
        assert panel.polar_plot._legend is not None
        legend_ref = panel.polar_plot._legend
        panel.reset_monitor()
        assert panel.polar_plot._legend is None
        assert legend_ref.scene() is None
        assert panel.polar_offset_spin.isEnabled()

        # Live acquisition uses actual data_dir folder name and saved filename
        panel.on_sequence_started([0.0], 0.0, start_index=1, data_dir=str(tmp_path / "pol_run_live"))
        panel.on_measurement_ready(np.array([0.0]), np.array([1.0e-4]), "pol_001_hwp1_0,00deg")
        live_folder = panel.history_list.topLevelItem(0)
        assert live_folder.text(0) == "pol_run_live"
        assert live_folder.child(0).text(0) == "polarization_power_hwp1.csv"
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
        ViewBox.AllViews.clear()

    HardwareManager._instance = None
    gc.collect()


def test_kdc101_rotary_shortest_path_modulo_360():
    from micropl.hardware.kdc101 import ThorlabsKDC101

    rot = ThorlabsKDC101({"serial_number": "27273101", "scale": "PRM1-Z8"})
    rot._connected = True
    rot._dev = MagicMock()

    # At 360 deg, requesting 90 deg moves forward to 450 deg (not backwards to 90)
    rot._dev.get_position.return_value = 360.0
    rot.move_to(90.0)
    rot._dev.move_to.assert_called_with(450.0)

    # At 350 deg, requesting 10 deg moves forward +20 deg to 370 deg
    rot._dev.get_position.return_value = 350.0
    rot.move_to(10.0)
    rot._dev.move_to.assert_called_with(370.0)

    # At 10 deg, requesting 350 deg moves backward -20 deg to -10 deg
    rot._dev.get_position.return_value = 10.0
    rot.move_to(350.0)
    rot._dev.move_to.assert_called_with(-10.0)

    # get_position wraps modulo 360 for rotary stage
    rot._dev.get_position.return_value = 450.0
    assert abs(rot.get_position() - 90.0) < 1e-6

    # Linear stage (MTS50-Z8) does not wrap
    lin = ThorlabsKDC101({"serial_number": "27272895", "scale": "MTS50-Z8"})
    lin._connected = True
    lin._dev = MagicMock()
    lin._dev.get_position.return_value = 0.030  # 30 mm
    lin.move_to(10.0)
    lin._dev.move_to.assert_called_with(0.010)


def test_live_view_sequence_button_enabled_and_standard_missing_popup():
    import gc
    from pyqtgraph.graphicsItems.ViewBox.ViewBox import ViewBox
    from micropl.qt import QApplication
    from micropl.gui.live_view import LiveView

    ViewBox.AllViews.clear()
    app = QApplication.instance() or QApplication([])
    _fresh_manager()
    lv = LiveView()
    try:
        lv._update_camera_controls_enabled(False)
        assert lv.run_sequence_btn.isEnabled()

        with patch("micropl.gui.live_view.QMessageBox.warning") as mock_warn:
            ok = lv._check_sequence_instruments(
                "Laser Heating",
                [("Spectroscopy Camera", False), ("Polarizer (KDC101)", False)],
            )
        assert ok is False
        mock_warn.assert_called_once()
        title, body = mock_warn.call_args[0][1], mock_warn.call_args[0][2]
        assert "Laser Heating" in title
        assert "Spectroscopy Camera" in body
        assert "Polarizer (KDC101)" in body

        with patch("micropl.gui.live_view.QMessageBox.warning") as mock_warn_ok:
            ok_pm = lv._check_sequence_instruments(
                "Polarization Series",
                [("Half-Wave Plate 1 (KDC101)", True), ("Power Meter (Power Meter)", True)],
            )
        assert ok_pm is True
        mock_warn_ok.assert_not_called()
    finally:
        lv.close()
        lv.deleteLater()
        app.processEvents()
        ViewBox.AllViews.clear()
        HardwareManager._instance = None
        gc.collect()
