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
    assert accessories["hwp1"]["enabled"] is False
    assert accessories["hwp2"]["enabled"] is False

    hw.apply_preset_by_name("IR micro PL - iDus Si")
    accessories = {acc["id"]: acc for acc in hw.config["hardware"]["accessories"]}
    assert accessories["hwp1"]["enabled"] is True
    assert accessories["hwp2"]["enabled"] is True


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
