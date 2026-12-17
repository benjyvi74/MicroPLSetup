from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

import numpy as np
import pytest

from micropl.core.calibration import SpectrometerCalibration
from micropl.core.stitching import (
    StitchWindowData,
    StitchWindowSpec,
    acquire_stitched_spectrum,
    plan_stitch_windows,
    stitch_spectra,
)
from micropl.hardware.manager import HardwareManager


def _fresh_manager() -> HardwareManager:
    HardwareManager._instance = None
    return HardwareManager()


def test_plan_stitch_windows_and_grating_limit():
    cal = SpectrometerCalibration(
        focal_length_mm=639.23,
        deviation_deg=18.23,
        sensor_tilt_deg=0.0,
        pixel_stride_um=-26.0,
    )
    windows = plan_stitch_windows(
        start_nm=800.0,
        end_nm=950.0,
        overlap_pct=15.0,
        edge_trim_pct=2.0,
        calibration=cal,
        grating_g_mm=600.0,
        center_pixel=512.0,
        num_pixels=1024,
        deviation_deg=18.23,
    )
    assert len(windows) >= 2
    assert windows[0].min_nm <= 800.0 + 1.0
    assert windows[-1].max_nm >= 950.0
    # Adjacent windows overlap
    for i in range(1, len(windows)):
        assert windows[i].min_nm < windows[i - 1].max_nm

    # Beyond grating limit raises ValueError
    with pytest.raises(ValueError, match="grating limit"):
        plan_stitch_windows(
            start_nm=800.0,
            end_nm=3000.0,
            overlap_pct=15.0,
            edge_trim_pct=2.0,
            calibration=cal,
            grating_g_mm=1200.0,
            center_pixel=512.0,
            num_pixels=1024,
            deviation_deg=18.23,
        )


def test_stitch_spectra_reconstructs_multi_peak_smoothly():
    def true_spectrum(wl: np.ndarray) -> np.ndarray:
        return (
            100.0
            + 1200.0 * np.exp(-0.5 * ((wl - 830.0) / 3.0) ** 2)
            + 900.0 * np.exp(-0.5 * ((wl - 880.0) / 4.0) ** 2)
            + 1500.0 * np.exp(-0.5 * ((wl - 925.0) / 2.5) ** 2)
        )

    centers = [830.0, 880.0, 930.0]
    windows = []
    for idx, c in enumerate(centers):
        wl = np.linspace(c - 32.0, c + 32.0, 400)
        windows.append(
            StitchWindowData(
                spec=StitchWindowSpec(index=idx, center_nm=c, min_nm=float(wl[0]), max_nm=float(wl[-1])),
                wavelengths_nm=wl,
                intensities=true_spectrum(wl),
            )
        )

    out_wl, out_y = stitch_spectra(windows, start_nm=805.0, end_nm=955.0, edge_trim_pct=2.0)
    assert out_wl[0] <= 805.5
    assert out_wl[-1] >= 954.5
    assert np.all(np.diff(out_wl) > 0)
    expected = true_spectrum(out_wl)
    assert np.max(np.abs(out_y - expected)) < 2.0


def test_acquire_stitched_spectrum_shutter_per_window_and_raw_save(tmp_path: Path):
    hw = _fresh_manager()
    cam = MagicMock()
    cam.is_connected.return_value = True
    cam.is_acquiring.return_value = False
    cam.get_exposure.return_value = 0.05
    cam.get_roi.return_value = (1, 1024, 1, 256, 1, 1)
    cam.acquire_spectrum.return_value = np.full(1024, 250.0)

    mono = MagicMock()
    mono.is_connected.return_value = True
    mono.gratings = [600, 1200, 1800]
    mono.get_grating.return_value = 0
    mono.get_spectral_position.side_effect = lambda: getattr(mono, "_pos", 850.0)
    mono.set_spectral_position.side_effect = lambda pos, _unit="nm": setattr(mono, "_pos", float(pos))

    shutter = MagicMock()
    shutter.is_connected.return_value = False

    hw.cameras["camera_1"] = cam
    hw.instruments["mono_0"] = mono
    hw.instruments["polarizer"] = shutter
    hw.active_camera_id = "camera_1"
    hw.active_monochromator_id = "mono_0"

    # Disconnected shutter rejects per_window mode
    with pytest.raises(RuntimeError, match="automated shutter"):
        acquire_stitched_spectrum(
            hw=hw,
            start_nm=820.0,
            end_nm=880.0,
            background_mode="per_window",
            settle_s=0.0,
        )

    # Connected shutter toggles False->True per window and saves individual files
    shutter.is_connected.return_value = True
    # Alternate bg (50) and signal (250) per window -> net 200
    frames = []
    for _ in range(10):
        frames.append(np.full(1024, 50.0))
        frames.append(np.full(1024, 250.0))
    cam.acquire_spectrum.side_effect = frames

    res = acquire_stitched_spectrum(
        hw=hw,
        start_nm=820.0,
        end_nm=880.0,
        overlap_pct=15.0,
        edge_trim_pct=2.0,
        background_mode="per_window",
        settle_s=0.0,
        data_dir=str(tmp_path),
        save_individual=True,
        individual_prefix="test_wide",
    )
    assert res.metadata["Wide_Spectrum"] is True
    assert res.metadata["Wide_Spectrum_Background"] == "per_window"
    assert np.allclose(res.intensities, 200.0, atol=1e-3)
    assert shutter.set_shutter.call_count == 2 * len(res.windows)
    raw_files = list(tmp_path.glob("test_wide_w*.csv"))
    assert len(raw_files) == len(res.windows)


def test_wide_spectrum_tab_shutter_gating_and_state():
    import gc
    from micropl.qt import QApplication, Qt
    from micropl.gui.automation.stitching_tab import WideSpectrumTab

    app = QApplication.instance() or QApplication([])
    hw = _fresh_manager()
    shutter = MagicMock()
    shutter.is_connected.return_value = False
    hw.instruments["polarizer"] = shutter

    tab = WideSpectrumTab(hw)
    try:
        assert not hasattr(tab, "summary_label")
        assert not hasattr(tab, "filename_edit")
        assert tab.overlap_spin.value() == 5.0
        assert tab.edge_trim_spin.value() == 2.0
        assert tab.get_config()["filename"].startswith("wide_spectrum_")

        per_win_idx = tab.bg_combo.findData("per_window")
        item = tab.bg_combo.model().item(per_win_idx)
        assert not bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)
        assert "shutter" in item.toolTip().lower()

        shutter.is_connected.return_value = True
        tab.refresh_shutter_availability()
        assert bool(item.flags() & Qt.ItemFlag.ItemIsEnabled)

        tab.start_nm_spin.setValue(810.0)
        tab.end_nm_spin.setValue(960.0)
        tab.save_individual_chk.setChecked(True)
        state = tab.export_state()
        assert state["start_nm"] == 810.0
        assert state["end_nm"] == 960.0
        assert state["save_individual"] is True

        # Switching spectrometer unit to meV inverts min/max so start <= end in meV,
        # while get_config() still returns canonical start_nm < end_nm
        tab.on_spectral_unit_changed("meV")
        assert tab.start_nm_spin.suffix() == " meV"
        assert tab.end_nm_spin.suffix() == " meV"
        assert tab.start_nm_spin.value() < tab.end_nm_spin.value()
        cfg_mev = tab.get_config()
        assert abs(cfg_mev["start_nm"] - 810.0) < 0.05
        assert abs(cfg_mev["end_nm"] - 960.0) < 0.05

        tab.on_spectral_unit_changed("cm⁻¹")
        assert tab.start_nm_spin.suffix() == " cm⁻¹"
        assert tab.start_nm_spin.value() < tab.end_nm_spin.value()
        cfg_cm = tab.get_config()
        assert abs(cfg_cm["start_nm"] - 810.0) < 0.1
        assert abs(cfg_cm["end_nm"] - 960.0) < 0.1
    finally:
        tab.close()
        tab.deleteLater()
        app.processEvents()
        HardwareManager._instance = None
        gc.collect()


def test_mapping_and_custom_sequence_with_wide_spectrum(tmp_path: Path):
    from micropl.gui.automation.workers import CustomSequenceWorker, MappingWorker

    hw = _fresh_manager()
    cam = MagicMock()
    cam.is_connected.return_value = True
    cam.is_acquiring.return_value = False
    cam.get_exposure.return_value = 0.05
    cam.get_roi.return_value = (1, 1024, 1, 256, 1, 1)
    cam.acquire_spectrum.return_value = np.full(1024, 123.0)

    mono = MagicMock()
    mono.is_connected.return_value = True
    mono.gratings = [600, 1200, 1800]
    mono.get_grating.return_value = 0
    mono.get_spectral_position.side_effect = lambda: getattr(mono, "_pos", 850.0)
    mono.set_spectral_position.side_effect = lambda pos, _unit="nm": setattr(mono, "_pos", float(pos))

    sx = MagicMock()
    sx.is_connected.return_value = True
    sx.is_moving.return_value = False
    sy = MagicMock()
    sy.is_connected.return_value = True
    sy.is_moving.return_value = False

    hw.cameras["camera_1"] = cam
    hw.instruments["mono_0"] = mono
    hw.instruments["stage_x"] = sx
    hw.instruments["stage_y"] = sy
    hw.active_camera_id = "camera_1"
    hw.active_monochromator_id = "mono_0"

    stitch_cfg = {
        "start_nm": 820.0,
        "end_nm": 870.0,
        "overlap_pct": 15.0,
        "edge_trim_pct": 2.0,
        "background_mode": "none",
        "save_merged": True,
        "save_individual": False,
    }

    map_dir = tmp_path / "map"
    map_dir.mkdir()
    mw = MappingWorker(
        hw,
        points=[(1.0, 2.0)],
        data_dir=str(map_dir),
        metadata={"Laser": {"Wavelength (nm)": 750.0}},
        stabilization_delay=0.0,
        stitch_config=stitch_cfg,
    )
    mw.run()
    csv_files = list(map_dir.glob("*.csv"))
    assert len(csv_files) == 1
    content = csv_files[0].read_text()
    assert "# Wide_Spectrum,True" in content
    assert "# Wide_Spectrum_Start_nm,820.0" in content

    custom_dir = tmp_path / "custom"
    custom_dir.mkdir()
    cw = CustomSequenceWorker(
        hw,
        steps=[{"action": "Wide Spectrum", "params": {"start_nm": 820.0, "end_nm": 870.0, "prefix": "wide_pl"}}],
        data_dir=str(custom_dir),
        metadata={},
        default_stitch_config=stitch_cfg,
    )
    cw.run()
    assert (custom_dir / "wide_pl.csv").exists()

    # StitchWorker emits only merged file when save_individual=False, and individual+merged when True
    from micropl.gui.automation.workers import StitchWorker

    merged_only_dir = tmp_path / "stitch_merged_only"
    merged_only_dir.mkdir()
    emitted_merged_only = []
    sw1 = StitchWorker(
        hw,
        stitch_config={
            "start_nm": 820.0,
            "end_nm": 900.0,
            "overlap_pct": 15.0,
            "edge_trim_pct": 5.0,
            "background_mode": "none",
            "filename": "wide_test_only_merged",
            "save_merged": True,
            "save_individual": False,
        },
        data_dir=str(merged_only_dir),
        metadata={},
    )
    sw1.measurement_ready.connect(lambda x, y, lbl: emitted_merged_only.append(lbl))
    sw1.run()
    # Emits merged-in-progress per window + final merged, all with base_name
    assert len(emitted_merged_only) >= 2
    assert set(emitted_merged_only) == {"wide_test_only_merged"}
    assert len(list(merged_only_dir.glob("*.csv"))) == 1

    both_dir = tmp_path / "stitch_both"
    both_dir.mkdir()
    emitted_both = []
    sw2 = StitchWorker(
        hw,
        stitch_config={
            "start_nm": 820.0,
            "end_nm": 900.0,
            "overlap_pct": 15.0,
            "edge_trim_pct": 5.0,
            "background_mode": "none",
            "filename": "wide_test_both",
            "save_merged": True,
            "save_individual": True,
        },
        data_dir=str(both_dir),
        metadata={},
    )
    hw.spectral_unit = "meV"
    emitted_progress_mev = []
    sw2.progress.connect(lambda _idx, status, _pct: emitted_progress_mev.append(status))
    sw2.measurement_ready.connect(lambda x, y, lbl: emitted_both.append(lbl))
    sw2.run()
    assert emitted_both[-1] == "wide_test_both"
    assert len(emitted_both) > 1
    assert all("_progress" not in lbl for lbl in emitted_both)
    assert any("meV)" in msg for msg in emitted_progress_mev)
    assert any("meV" in p.name for p in both_dir.glob("wide_test_both_w*.csv"))
    assert any("meV" in lbl for lbl in emitted_both if "_w" in lbl)

    # MeasurementPanel Step X / Y updates to total windows when Wide Spectrum runs
    from pyqtgraph.graphicsItems.ViewBox.ViewBox import ViewBox
    from micropl.qt import QApplication
    from micropl.gui.measurement_panel import MeasurementPanel

    ViewBox.AllViews.clear()
    _app = QApplication.instance() or QApplication([])
    panel = MeasurementPanel()
    try:
        panel.on_sequence_started([stitch_cfg], 0.0, 1, data_dir=str(merged_only_dir))
        panel.on_step_progress(2, "Window 2/4 (850.0 nm)", 50)
        assert panel.step_label.text() == "Step: 2 / 4"
        assert panel.steps_left_label.text() == "Steps Left: 2"
        # Repeated merged-in-progress updates keep a single HistoryTree item
        panel.on_measurement_ready(np.array([820.0, 840.0]), np.array([1.0, 2.0]), "wide_test_only_merged")
        panel.on_measurement_ready(np.array([820.0, 840.0, 860.0]), np.array([1.0, 2.0, 3.0]), "wide_test_only_merged")
        assert panel.history_list.count() == 1
        assert len(panel._history_data) == 1
        assert len(panel._history_data[0][0]) == 3

        # save_merged=False, save_individual=True emits only individual window files
        indiv_only_dir = tmp_path / "stitch_indiv_only"
        indiv_only_dir.mkdir()
        emitted_indiv_only = []
        sw3 = StitchWorker(
            hw,
            stitch_config={
                "start_nm": 820.0,
                "end_nm": 900.0,
                "overlap_pct": 5.0,
                "edge_trim_pct": 2.0,
                "background_mode": "none",
                "filename": "wide_test_indiv_only",
                "save_merged": False,
                "save_individual": True,
            },
            data_dir=str(indiv_only_dir),
            metadata={},
        )
        sw3.measurement_ready.connect(lambda x, y, lbl: emitted_indiv_only.append(lbl))
        sw3.run()
        assert len(emitted_indiv_only) >= 1
        assert all("_w" in lbl for lbl in emitted_indiv_only)
        assert "wide_test_indiv_only" not in emitted_indiv_only
    finally:
        panel.close()
        panel.deleteLater()
        ViewBox.AllViews.clear()
