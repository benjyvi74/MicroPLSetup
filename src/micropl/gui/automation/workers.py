"""
Background QThread workers for automated sequences and calibration sweeps.
"""

from __future__ import annotations

import csv
import logging
import os
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ...qt import QThread, pyqtSignal
from ...core.data_manager import DataManager
from ...core.measurement import MeasurementResult
from ...core.stitching import acquire_stitched_spectrum, format_window_stem
from ...utils import conversions
from .helpers import (
    acquire_spectrum_synchronized,
    format_power_for_filename,
    format_power_w,
    unroll_custom_sequence,
)

logger = logging.getLogger(__name__)


class CalibrationSweepWorker(QThread):
    """
    Background worker to sequentially calibrate multiple power target points.
    """

    # row_index, success, angle, power, message
    point_finished = pyqtSignal(int, bool, float, float, str)
    finished = pyqtSignal(bool, str)

    def __init__(self, hardware_manager: Any, points_to_calibrate: List[Tuple[int, float]]) -> None:
        super().__init__()
        self.hw = hardware_manager
        self.points = points_to_calibrate  # List of (index, target_w)
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        polarizer = self.hw.polarizer
        pm = self.hw.get_instrument("pm100")

        if not polarizer or not polarizer.is_connected():
            self.finished.emit(False, "Polarizer not connected")
            return
        if not pm or not pm.is_connected():
            self.finished.emit(False, "Power meter not connected")
            return

        logger.info(f"Starting polarizer calibration sweep for {len(self.points)} points")

        for idx, target_w in self.points:
            if not self._running:
                break

            try:
                success, angle, measured_p = self._seek_single(target_w)
                self.point_finished.emit(idx, success, angle, measured_p, "" if success else "Failed")
            except Exception as e:
                logger.error(f"Error calibrating point {idx}: {e}")
                self.point_finished.emit(idx, False, 0.0, 0.0, str(e))

        if not self._running:
            self.finished.emit(False, "Calibration stopped by user")
        else:
            self.finished.emit(True, "Calibration sweep complete")

    def _seek_single(self, target_w: float) -> Tuple[bool, float, float]:
        """Internal seek logic similar to PowerSeeker."""
        polarizer = self.hw.polarizer
        pm = self.hw.get_instrument("pm100")

        tolerance = 0.015
        min_step = 0.05

        current_p = float(pm.read_power())
        error = abs(current_p - target_w)
        direction = 1
        step_size = 3.0

        max_iters = 50
        iters = 0

        while self._running and error > (target_w * tolerance) and iters < max_iters:
            iters += 1
            polarizer.move_by(direction * step_size)

            time.sleep(0.3)
            while polarizer.is_moving() and self._running:
                time.sleep(0.1)

            new_p = float(pm.read_power())
            new_error = abs(new_p - target_w)

            if new_error > error:
                direction *= -1
                step_size *= 0.6

            error = new_error
            if step_size < min_step:
                break

        return True, float(polarizer.get_position()), float(pm.read_power())


class BaseSequenceWorker(QThread):
    """
    Shared base worker for pausable, cancellable spectroscopy automation sequences.
    Centralizes lifecycle signaling, motion polling, spectrum capture, processing,
    and DataManager persistence so sequence workers never duplicate I/O boilerplate.
    """

    # step_index, status_text, progress_percent
    progress = pyqtSignal(int, str, int)
    # x_axis, y_axis, label (for plotting and history)
    measurement_ready = pyqtSignal(np.ndarray, np.ndarray, str)
    finished = pyqtSignal(bool, str)
    _failure_log_label = "Sequence execution failed"

    def __init__(
        self,
        hardware_manager: Any,
        data_dir: str,
        metadata: Dict[str, Any],
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
        stitch_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__()
        self.hw = hardware_manager
        self.data_dir = data_dir
        self.metadata = metadata
        self.background = background
        self.background_exposure = background_exposure
        self.processing_mode = processing_mode
        self.stitch_config = stitch_config
        self._running = True
        self._pause_event = threading.Event()
        self._pause_event.set()

    def stop(self) -> None:
        self._running = False
        self._pause_event.set()

    def pause(self) -> None:
        self._pause_event.clear()

    def resume(self) -> None:
        self._pause_event.set()

    def run(self) -> None:
        try:
            self._execute_sequence()
        except Exception as e:
            logger.error(f"{self._failure_log_label}: {e}")
            self.finished.emit(False, str(e))

    def _execute_sequence(self) -> None:
        raise NotImplementedError

    def _sleep_interruptible(self, duration_s: float, step_s: float = 0.1) -> bool:
        """Sleep for ``duration_s`` while honoring pause and stop requests."""
        if duration_s <= 0:
            return self._running
        end_time = time.time() + duration_s
        while time.time() < end_time and self._running:
            self._pause_event.wait()
            time.sleep(step_s)
        return self._running

    def _wait_for_devices(self, devices: List[Any], poll_interval: float = 0.1) -> bool:
        """Wait until all moving devices stop or the sequence is aborted."""
        while any(dev.is_moving() for dev in devices) and self._running:
            self._pause_event.wait()
            time.sleep(poll_interval)
        return self._running

    def _get_spectral_axis(self, cam: Any) -> np.ndarray:
        """Resolve wavelength axis from HardwareManager or fall back to detector pixels."""
        x_axis = self.hw.get_wavelength_axis()
        if x_axis is None:
            det_size = cam.get_info().get("detector_size", (1024, 256))
            x_axis = np.arange(det_size[0])
        return np.asarray(x_axis)

    def _copy_run_metadata(self) -> Dict[str, Any]:
        meta = self.metadata.copy()
        if isinstance(meta.get("Laser"), dict):
            meta["Laser"] = meta["Laser"].copy()
        return meta

    def _save_and_emit_spectrum(
        self,
        cam: Any,
        step_name: str,
        step_meta: Optional[Dict[str, Any]] = None,
        shutter: Any = None,
        close_shutter_after: bool = True,
        allow_filename_collision_suffix: bool = False,
        stitch_override: Optional[Dict[str, Any]] = None,
        save_merged: bool = True,
    ) -> Tuple[np.ndarray, np.ndarray]:
        """Acquire 1D or wide-stitched spectrum, apply background/normalization, save CSV, and emit signal."""
        exposure_time = float(cam.get_exposure())
        active_stitch = stitch_override if stitch_override is not None else self.stitch_config
        meta = self._copy_run_metadata()

        if active_stitch:
            if step_meta:
                if "Step" in step_meta:
                    meta["Step"] = step_meta["Step"]
                if "Laser" in step_meta and isinstance(meta.get("Laser"), dict):
                    meta["Laser"].update(step_meta["Laser"])

            stitch_res = acquire_stitched_spectrum(
                hw=self.hw,
                start_nm=float(active_stitch.get("start_nm", 800.0)),
                end_nm=float(active_stitch.get("end_nm", 1050.0)),
                overlap_pct=float(active_stitch.get("overlap_pct", 5.0)),
                edge_trim_pct=float(active_stitch.get("edge_trim_pct", 2.0)),
                background_mode=str(active_stitch.get("background_mode", "current")),
                background=self.background,
                background_exposure_ms=self.background_exposure,
                processing_mode=self.processing_mode,
                data_dir=self.data_dir,
                save_individual=bool(active_stitch.get("save_individual", False)),
                individual_prefix=step_name,
                base_metadata=meta,
                stop_check=lambda: self._running,
            )
            if close_shutter_after and shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)

            x_axis = stitch_res.wavelengths_nm
            processed_data = stitch_res.intensities
            meta.update(stitch_res.metadata)
            result = MeasurementResult(
                timestamp=datetime.now(),
                integration_time=exposure_time,
                metadata=meta,
                wavelengths=x_axis,
                intensities=processed_data,
            )
        else:
            x_axis = self._get_spectral_axis(cam)

            raw_data = acquire_spectrum_synchronized(cam, self.hw)
            if raw_data.ndim == 2:
                logger.debug(f"Collapsing 2D frame {raw_data.shape} to 1D spectrum")
                raw_data = np.sum(raw_data, axis=0)

            if close_shutter_after and shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)

            result = MeasurementResult(
                timestamp=datetime.now(),
                integration_time=exposure_time,
                metadata=meta,
                wavelengths=x_axis,
                intensities=raw_data,
                background=self.background,
                background_exposure=(self.background_exposure / 1000.0) if self.background_exposure else None,
            )
            result.process(self.processing_mode)
            processed_data = result.intensities if result.intensities is not None else raw_data

            if step_meta:
                if "Step" in step_meta:
                    result.metadata["Step"] = step_meta["Step"]
                if "Laser" in step_meta:
                    laser_dict = result.metadata.setdefault("Laser", {})
                    if isinstance(laser_dict, dict):
                        laser_dict.update(step_meta["Laser"])

        if save_merged:
            dm = DataManager(data_root=self.data_dir)
            fname = f"{step_name}.csv"
            save_path = os.path.join(self.data_dir, fname)
            if allow_filename_collision_suffix:
                collision_idx = 1
                while os.path.exists(save_path):
                    fname = f"{step_name}_{collision_idx}.csv"
                    save_path = os.path.join(self.data_dir, fname)
                    collision_idx += 1
            dm.save_spectrum(result, save_path)

        self.measurement_ready.emit(x_axis, processed_data, step_name)
        return x_axis, processed_data


class LaserHeatingWorker(BaseSequenceWorker):
    """
    Background worker to execute a laser heating sequence.
    Alternates between heating steps and PL measurements.
    """

    def __init__(
        self,
        hardware_manager: Any,
        meas_power_w: float,
        steps: List[Dict[str, Any]],
        data_dir: str,
        metadata: Dict[str, Any],
        skip_step_0: bool = False,
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
        cooling_delay: float = 1.0,
        start_index: int = 1,
        stitch_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            hardware_manager=hardware_manager,
            data_dir=data_dir,
            metadata=metadata,
            background=background,
            background_exposure=background_exposure,
            processing_mode=processing_mode,
            stitch_config=stitch_config,
        )
        self.meas_power_w = meas_power_w
        self.steps = steps
        self.skip_step_0 = skip_step_0
        self.cooling_delay = cooling_delay
        self.start_index = start_index
        logger.info(f"Worker initialized with cooling_delay={self.cooling_delay}s")

    def _calculate_move_time(self, delta_theta: float, v_c: float = 25.0, a: float = 25.0) -> float:
        """
        Calculate polarizer move time using a trapezoidal/triangular motion kinematics model.
        """
        delta_theta = abs(delta_theta)
        if delta_theta < 1e-3:
            return 0.0

        theta_crit = (v_c**2) / a
        if delta_theta > theta_crit:
            return v_c / a + delta_theta / v_c
        return float(2 * np.sqrt(delta_theta / a))

    def _estimate_remaining_time(self, current_step_idx: int, phase: str, start_time: float) -> str:
        """Estimate time remaining in the sequence."""
        del phase  # Kept for signature compatibility
        polarizer = self.hw.polarizer
        cal = self.hw.polarizer_calibration

        pol_config = self.hw.get_accessory_config("polarizer") or {}
        v_c = float(pol_config.get("velocity", 25.0))
        a = float(pol_config.get("acceleration", 25.0))

        total_remaining = 0.0

        if current_step_idx == 0 and not self.skip_step_0:
            remaining_steps = [(-1, float(self.meas_power_w), 0.0)] + [
                (i, float(s["target_w"]), float(s["duration"])) for i, s in enumerate(self.steps)
            ]
        else:
            offset = self.start_index if self.start_index > 0 else 1
            idx_in_list = max(0, current_step_idx - offset)
            remaining_steps = [
                (i, float(s["target_w"]), float(s["duration"])) for i, s in enumerate(self.steps[idx_in_list:])
            ]

        cam = self.hw.get_spectroscopy_camera()
        exposure_s = float(cam.get_exposure()) if cam else 1.0
        stab_delay = max(3.0, exposure_s)

        base_angle = cal.get_angle_for_power(self.meas_power_w) or 0.0
        current_angle = float(polarizer.get_position()) if polarizer else base_angle

        for i, h_power, h_dur in remaining_steps:
            h_angle = cal.get_angle_for_power(h_power) or base_angle

            if i == -1:
                dt_h = 0.0
                total_remaining += self._calculate_move_time(dt_h, v_c, a) + 1.0
            else:
                dt_h = abs(h_angle - base_angle)
                total_remaining += self._calculate_move_time(dt_h, v_c, a) + 1.0 + h_dur

            dt_m = abs(base_angle - h_angle)
            total_remaining += self._calculate_move_time(dt_m, v_c, a) + 1.0 + self.cooling_delay + stab_delay + exposure_s + 0.5

        elapsed = time.time() - start_time
        etr_s = max(0.0, total_remaining - elapsed)

        mins = int(etr_s // 60)
        secs = int(etr_s % 60)
        return f"{mins:02d}:{secs:02d}"

    def _execute_sequence(self) -> None:
        polarizer = self.hw.polarizer
        shutter = self.hw.shutter
        cam = self.hw.get_spectroscopy_camera()
        cal = self.hw.polarizer_calibration

        if not polarizer or not polarizer.is_connected():
            raise RuntimeError("Polarizer (KDC101) not connected")
        if not cam or not cam.is_connected():
            raise RuntimeError("Spectrometer camera not connected")
        if not cal.points:
            raise RuntimeError("Polarizer calibration is empty. Please calibrate or load one first.")

        os.makedirs(self.data_dir, exist_ok=True)
        total_steps = len(self.steps) + (0 if self.skip_step_0 else 1)
        total_phases = total_steps * 2
        current_phase = 0

        def set_power(target_w: float, label: str) -> bool:
            angle = cal.get_angle_for_power(target_w)
            if angle is None:
                p_str = format_power_w(target_w)
                raise ValueError(f"Target power {p_str} outside calibration range")

            p_str = format_power_w(target_w)
            status = f"Moving for {label} to {p_str} ({angle:.2f}°)" if label else "Moving"
            self.progress.emit(-1, status, 0)

            if shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)
            polarizer.move_to(angle)
            if not self._wait_for_devices([polarizer], poll_interval=0.1):
                return False
            self._pause_event.wait()
            time.sleep(1.0)
            return True

        def measure(step_name: str, step_meta: Dict[str, Any]) -> bool:
            self.progress.emit(-1, "Measuring spectrum", 0)
            if shutter:
                shutter.set_shutter(True, channel=self.hw.shutter_channel)

            exposure_time = float(cam.get_exposure())
            stab_delay = max(3.0, exposure_time)
            time.sleep(stab_delay)

            self._save_and_emit_spectrum(
                cam=cam,
                step_name=step_name,
                step_meta=step_meta,
                shutter=shutter,
                close_shutter_after=True,
            )
            return True

        # --- STEP 0: INITIAL MEASUREMENT ---
        if not self.skip_step_0 and self.start_index <= 0:
            self.progress.emit(0, "Measuring initial baseline", 0)
            if not set_power(self.meas_power_w, "Step 0 (Initial)"):
                return

            meta_0 = {
                "Step": {
                    "Step Type": "Baseline",
                    "Sequence Step Number": 0,
                },
                "Laser": {
                    "Excitation Power (W)": self.meas_power_w,
                },
            }
            if not measure("step_000_P_0,0mW_t_0s", meta_0):
                return
            current_phase += 2

        # --- LOOP STEPS ---
        offset = self.start_index if self.start_index > 0 else 1
        for i, step in enumerate(self.steps):
            self._pause_event.wait()
            if not self._running:
                break

            step_idx = i + offset
            h_power = float(step["target_w"])
            h_duration = float(step["duration"])

            percent = int((current_phase / total_phases) * 100)
            if not set_power(h_power, f"Heating {step_idx}"):
                break

            p_str = format_power_w(h_power)
            self.progress.emit(step_idx, f"Heating at {p_str} for {h_duration}s", percent)

            if shutter:
                shutter.set_shutter(True, channel=self.hw.shutter_channel)
            self._sleep_interruptible(h_duration, step_s=0.1)
            if shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)
            current_phase += 1
            if not self._running:
                break

            percent = int((current_phase / total_phases) * 100)
            if not set_power(self.meas_power_w, f"Measure {step_idx}"):
                break

            # Every 10 steps, capture a fresh background frame with shutter closed
            if step_idx > 0 and step_idx % 10 == 0:
                self.progress.emit(step_idx, f"Updating Background (Step {step_idx})", percent)
                if shutter and shutter.is_connected():
                    shutter.set_shutter(False, channel=self.hw.shutter_channel)
                    time.sleep(0.5)

                exposure_time = float(cam.get_exposure())
                bg_data = acquire_spectrum_synchronized(cam, self.hw)
                if bg_data.ndim == 2:
                    bg_data = np.sum(bg_data, axis=0)

                self.background = bg_data
                self.background_exposure = exposure_time * 1000.0
                logger.info(f"Background dynamically updated at step {step_idx} with exposure {exposure_time}s")

            if shutter:
                shutter.set_shutter(True, channel=self.hw.shutter_channel)

            if self.cooling_delay > 0:
                self.progress.emit(step_idx, f"Cooling for {self.cooling_delay}s", percent)
                self._sleep_interruptible(self.cooling_delay, step_s=0.5)
                if not self._running:
                    break

            meta_step = {
                "Step": {
                    "Step Type": "Laser Heating Cycle",
                    "Sequence Step Number": step_idx,
                    "Heating Power (W)": h_power,
                    "Heating Duration (s)": h_duration,
                },
                "Laser": {
                    "Excitation Power (W)": self.meas_power_w,
                },
            }
            p_file = format_power_for_filename(h_power, m_decimals=2)
            dur_raw = step["duration"]
            dur_str = f"{dur_raw}".replace(".", ",")
            step_name = f"step_{step_idx:03d}_P_{p_file}_t_{dur_str}s"

            if not measure(step_name, meta_step):
                break
            current_phase += 1

        if not self._running:
            if shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)
            self.finished.emit(False, "Sequence aborted by user")
        else:
            if shutter:
                shutter.set_shutter(True, channel=self.hw.shutter_channel)
            offset = self.start_index if self.start_index > 0 else 1
            last_idx = (len(self.steps) - 1) + offset if len(self.steps) > 0 else 0
            self.progress.emit(last_idx, "Status: Complete", 100)
            self.finished.emit(True, f"Successfully completed sequence. Data saved to {self.data_dir}")


class MappingWorker(BaseSequenceWorker):
    """
    Background worker for XY Stage Mapping.
    Iterates through a list of points, moves stage, and acquires spectra.
    """

    _failure_log_label = "Mapping failed"

    def __init__(
        self,
        hardware_manager: Any,
        points: List[Tuple[float, float]],
        data_dir: str,
        metadata: Dict[str, Any],
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
        stabilization_delay: float = 0.5,
        stitch_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            hardware_manager=hardware_manager,
            data_dir=data_dir,
            metadata=metadata,
            background=background,
            background_exposure=background_exposure,
            processing_mode=processing_mode,
            stitch_config=stitch_config,
        )
        self.points = points
        self.stabilization_delay = stabilization_delay

    def run(self) -> None:
        try:
            self._execute_mapping()
        except Exception as e:
            logger.error(f"Mapping failed: {e}")
            self.finished.emit(False, str(e))

    def _execute_mapping(self) -> None:
        sx = self.hw.stage_x
        sy = self.hw.stage_y
        cam = self.hw.get_spectroscopy_camera()
        shutter = self.hw.shutter

        if not sx or not sx.is_connected():
            raise RuntimeError("Stage X not connected")
        if not sy or not sy.is_connected():
            raise RuntimeError("Stage Y not connected")
        if not cam or not cam.is_connected():
            raise RuntimeError("Camera not connected")

        os.makedirs(self.data_dir, exist_ok=True)
        total_points = len(self.points)
        current_point = 0

        for x, y in self.points:
            self._pause_event.wait()
            if not self._running:
                break
            current_point += 1
            percent = int((current_point / total_points) * 100)

            self.progress.emit(current_point, f"Moving to ({x:.3f}, {y:.3f})", percent)

            sx.move_to(x)
            sy.move_to(y)
            if not self._wait_for_devices([sx, sy], poll_interval=0.05):
                break
            self._pause_event.wait()
            time.sleep(self.stabilization_delay)

            self.progress.emit(current_point, f"Signal ({x:.3f}, {y:.3f})", percent)
            if shutter and shutter.is_connected():
                shutter.set_shutter(True, channel=self.hw.shutter_channel)
                time.sleep(0.5)

            x_str = f"{x:.3f}".replace(".", ",")
            y_str = f"{y:.3f}".replace(".", ",")
            step_name = f"map_idx_{current_point:03d}_X_{x_str}_Y_{y_str}"
            step_meta = {
                "Step": {
                    "Step Type": "XY Mapping",
                    "X Position (mm)": x,
                    "Y Position (mm)": y,
                    "Point Index": current_point,
                }
            }
            close_shutter = bool(shutter and shutter.is_connected())
            self._save_and_emit_spectrum(
                cam=cam,
                step_name=step_name,
                step_meta=step_meta,
                shutter=shutter,
                close_shutter_after=close_shutter,
            )

        if not self._running:
            self.finished.emit(False, "Mapping aborted")
        else:
            self.progress.emit(total_points, "Complete", 100)
            self.finished.emit(True, f"Mapping complete. Data saved to {self.data_dir}")


class PolarizationSeriesWorker(BaseSequenceWorker):
    """
    Background worker to execute a polarization angle sweep sequence.
    Rotates the selected KDC101 stage (HWP1, HWP2, or Polarizer) to each target angle and acquires a spectrum.
    """

    _failure_log_label = "Polarization sequence execution failed"

    DEVICE_LABELS: Dict[str, str] = {
        "hwp1": "Half-Wave Plate 1",
        "hwp2": "Half-Wave Plate 2",
        "polarizer": "Polarizer",
    }

    def __init__(
        self,
        hardware_manager: Any,
        device_id: str,
        angles: List[float],
        data_dir: str,
        metadata: Dict[str, Any],
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
        stabilization_delay: float = 1.0,
        stitch_config: Optional[Dict[str, Any]] = None,
        detector_type: str = "camera",
        detector_id: Optional[str] = None,
    ) -> None:
        super().__init__(
            hardware_manager=hardware_manager,
            data_dir=data_dir,
            metadata=metadata,
            background=background,
            background_exposure=background_exposure,
            processing_mode=processing_mode,
            stitch_config=stitch_config,
        )
        self.device_id = device_id
        self.angles = angles
        self.stabilization_delay = stabilization_delay
        self.detector_type = detector_type
        self.detector_id = detector_id

    def _execute_sequence(self) -> None:
        rotator = self.hw.get_instrument(self.device_id)
        shutter = self.hw.shutter
        acc_cfg = self.hw.get_accessory_config(self.device_id) or {}
        device_label = str(acc_cfg.get("name") or self.DEVICE_LABELS.get(self.device_id, self.device_id))

        if not rotator or not rotator.is_connected():
            raise RuntimeError(f"{device_label} (KDC101) not connected")

        is_pm = self.detector_type == "power_meter"
        cam = None
        pm = None
        if is_pm:
            pm = self.hw.get_instrument(self.detector_id or "pm100")
            if not pm or not pm.is_connected():
                raise RuntimeError(f"Power meter ({self.detector_id or 'pm100'}) not connected")
        else:
            cam = self.hw.get_camera(self.detector_id) if self.detector_id else self.hw.get_spectroscopy_camera()
            if not cam or not cam.is_connected():
                raise RuntimeError("Spectrometer camera not connected")

        os.makedirs(self.data_dir, exist_ok=True)
        total_steps = len(self.angles)
        pm_rows: List[Tuple[int, float, float]] = []

        for i, target_angle in enumerate(self.angles):
            self._pause_event.wait()
            if not self._running:
                break

            step_idx = i + 1
            percent = int((i / total_steps) * 100)
            a_str = f"{target_angle:.2f}°"
            self.progress.emit(step_idx, f"Moving {device_label} to {a_str}", percent)

            if shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)
            rotator.move_to(target_angle)
            if not self._wait_for_devices([rotator], poll_interval=0.1):
                break
            self._pause_event.wait()
            time.sleep(self.stabilization_delay)

            self.progress.emit(step_idx, f"Acquiring {a_str}", percent)
            if shutter:
                shutter.set_shutter(True, channel=self.hw.shutter_channel)

            a_file = f"{target_angle:.2f}deg".replace(".", ",")
            step_name = f"pol_{step_idx:03d}_{self.device_id}_{a_file}"

            if is_pm:
                assert pm is not None
                time.sleep(1.0)
                power_w = float(pm.read_power())
                if shutter:
                    shutter.set_shutter(False, channel=self.hw.shutter_channel)
                pm_rows.append((step_idx, float(target_angle), power_w))
                self.measurement_ready.emit(np.array([0.0]), np.array([power_w]), step_name)
            else:
                assert cam is not None
                exposure_time = float(cam.get_exposure())
                time.sleep(max(1.0, exposure_time))
                step_meta = {
                    "Step": {
                        "Step Type": "Polarization Series",
                        "Device": device_label,
                        "Device ID": self.device_id,
                        "Sequence Step Number": step_idx,
                        "Target Angle (°)": target_angle,
                    }
                }
                self._save_and_emit_spectrum(
                    cam=cam,
                    step_name=step_name,
                    step_meta=step_meta,
                    shutter=shutter,
                    close_shutter_after=True,
                )

        if is_pm and pm_rows:
            summary_path = os.path.join(self.data_dir, f"polarization_power_{self.device_id}.csv")
            with open(summary_path, "w", newline="", encoding="utf-8") as f:
                writer = csv.writer(f)
                writer.writerow(["# MicroPL Polarization Power Data"])
                writer.writerow(["# Stage", f"{device_label} ({self.device_id})"])
                writer.writerow(["# Detector", self.detector_id or "pm100"])
                writer.writerow([])
                writer.writerow(["Step", "Stage Angle (deg)", "Power (W)"])
                for r_step, r_ang, r_pw in pm_rows:
                    writer.writerow([r_step, f"{r_ang:.4f}", f"{r_pw:.6e}"])

        if not self._running:
            self.finished.emit(False, "Polarization series aborted by user")
        else:
            self.progress.emit(total_steps, "Complete", 100)
            self.finished.emit(True, f"Polarization series complete. Data saved to {self.data_dir}")


class PowerSeriesWorker(BaseSequenceWorker):
    """
    Background worker to execute a power sweep sequence.
    Sets the polarizer to each target power and acquires a spectrum.
    """

    _failure_log_label = "Power sequence execution failed"

    def __init__(
        self,
        hardware_manager: Any,
        powers_w: List[float],
        data_dir: str,
        metadata: Dict[str, Any],
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
        stabilization_delay: float = 2.0,
        stitch_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            hardware_manager=hardware_manager,
            data_dir=data_dir,
            metadata=metadata,
            background=background,
            background_exposure=background_exposure,
            processing_mode=processing_mode,
            stitch_config=stitch_config,
        )
        self.powers_w = powers_w
        self.stabilization_delay = stabilization_delay

    def _execute_sequence(self) -> None:
        polarizer = self.hw.polarizer
        shutter = self.hw.shutter
        cam = self.hw.get_spectroscopy_camera()
        cal = self.hw.polarizer_calibration

        if not polarizer or not polarizer.is_connected():
            raise RuntimeError("Polarizer (KDC101) not connected")
        if not cam or not cam.is_connected():
            raise RuntimeError("Spectrometer camera not connected")
        if not cal.points:
            raise RuntimeError("Polarizer calibration is empty.")

        os.makedirs(self.data_dir, exist_ok=True)
        total_steps = len(self.powers_w)

        for i, target_w in enumerate(self.powers_w):
            self._pause_event.wait()
            if not self._running:
                break

            step_idx = i + 1
            percent = int((i / total_steps) * 100)

            angle = cal.get_angle_for_power(target_w)
            if angle is None:
                raise ValueError(f"Power {format_power_w(target_w)} outside calibration range")

            p_str = format_power_w(target_w)
            self.progress.emit(step_idx, f"Moving to {p_str}", percent)

            if shutter:
                shutter.set_shutter(False, channel=self.hw.shutter_channel)
            polarizer.move_to(angle)
            if not self._wait_for_devices([polarizer], poll_interval=0.1):
                break
            self._pause_event.wait()
            time.sleep(self.stabilization_delay)

            self.progress.emit(step_idx, f"Acquiring {p_str}", percent)
            if shutter:
                shutter.set_shutter(True, channel=self.hw.shutter_channel)

            exposure_time = float(cam.get_exposure())
            time.sleep(max(1.0, exposure_time))

            p_file = format_power_for_filename(target_w, m_decimals=2)
            step_name = f"power_{step_idx:03d}_P_{p_file}"
            step_meta = {
                "Step": {
                    "Step Type": "Power Series",
                    "Sequence Step Number": step_idx,
                    "Target Power (W)": target_w,
                },
                "Laser": {
                    "Excitation Power (W)": target_w,
                },
            }
            self._save_and_emit_spectrum(
                cam=cam,
                step_name=step_name,
                step_meta=step_meta,
                shutter=shutter,
                close_shutter_after=True,
            )

        if not self._running:
            self.finished.emit(False, "Sequence aborted")
        else:
            self.progress.emit(total_steps, "Complete", 100)
            self.finished.emit(True, f"Power series complete. Saved to {self.data_dir}")


class CustomSequenceWorker(BaseSequenceWorker):
    """
    Background worker to execute a custom sequence step-by-step.
    Supports shutter open/close, polarizer angle/power, HWP1/HWP2 angles, waits,
    stages X/Y, and camera spectrum collection.
    """

    _failure_log_label = "Custom sequence execution failed"

    def __init__(
        self,
        hardware_manager: Any,
        steps: List[Dict[str, Any]],
        data_dir: str,
        metadata: Dict[str, Any],
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
        default_stitch_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(
            hardware_manager=hardware_manager,
            data_dir=data_dir,
            metadata=metadata,
            background=background,
            background_exposure=background_exposure,
            processing_mode=processing_mode,
        )
        self.raw_steps = steps
        self.steps = unroll_custom_sequence(steps)
        self.default_stitch_config = default_stitch_config or {}

    def _execute_sequence(self) -> None:
        polarizer = self.hw.polarizer
        hwp1 = self.hw.hwp1
        hwp2 = self.hw.hwp2
        shutter = self.hw.shutter
        stage_x = self.hw.stage_x
        stage_y = self.hw.stage_y
        cam = self.hw.get_spectroscopy_camera()
        cal = self.hw.polarizer_calibration

        os.makedirs(self.data_dir, exist_ok=True)
        total_steps = len(self.steps)
        if total_steps == 0:
            self.finished.emit(True, "Empty sequence completed.")
            return

        for idx, step in enumerate(self.steps):
            self._pause_event.wait()
            if not self._running:
                break

            step_num = idx + 1
            percent = int((idx / total_steps) * 100)
            action = str(step["action"])
            params: Dict[str, Any] = step["params"]
            comment = str(step.get("comment", ""))
            orig_step_num = int(step.get("orig_step_num", step_num))
            iter_num = int(step.get("loop_iteration", 1))
            total_iters = int(step.get("total_iterations", 1))

            p_desc = str(step.get("params_desc", "")).strip()
            if p_desc and p_desc.lower() not in ("capture spectrum", "collect spectrum", "capture"):
                param_suffix = f" ({p_desc})"
            else:
                param_suffix = ""

            if total_iters > 1:
                status_desc = f"Step {orig_step_num} (Pass {iter_num}/{total_iters}): {action}{param_suffix}"
            else:
                status_desc = f"Step {orig_step_num}: {action}{param_suffix}"

            self.progress.emit(step_num, status_desc, percent)
            logger.info(f"Custom Sequence: Executing {status_desc}")

            if action in ("Wait", "Wait / Stabilize"):
                dur = float(params.get("duration", 0.0))
                self._sleep_interruptible(dur, step_s=0.1)

            elif action == "Shutter (linked)":
                if not shutter:
                    raise RuntimeError("Shutter controller not configured")
                open_state = bool(params.get("open", False))
                shutter.set_shutter(open_state, channel=self.hw.shutter_channel)
                time.sleep(0.5)

            elif action in ("Polarizer Angle", "HWP1 Angle", "HWP2 Angle"):
                rotators = {
                    "Polarizer Angle": (polarizer, "Polarizer"),
                    "HWP1 Angle": (hwp1, "HWP1"),
                    "HWP2 Angle": (hwp2, "HWP2"),
                }
                rotator, label = rotators[action]
                if not rotator or not rotator.is_connected():
                    raise RuntimeError(f"{label} not connected")
                angle = float(params.get("angle", 0.0))
                rotator.move_to(angle)
                self._wait_for_devices([rotator], poll_interval=0.1)
                time.sleep(0.5)

            elif action == "Polarizer Power (calibrated)":
                if not polarizer or not polarizer.is_connected():
                    raise RuntimeError("Polarizer not connected")
                if not cal or not cal.points:
                    raise RuntimeError("Polarizer calibration is empty.")
                p_w = float(params.get("power_w", 0.0))
                angle_target = cal.get_angle_for_power(p_w)
                if angle_target is None:
                    raise ValueError(f"Power {format_power_w(p_w)} outside calibration range")
                polarizer.move_to(angle_target)
                self._wait_for_devices([polarizer], poll_interval=0.1)
                time.sleep(0.5)

            elif action == "Move Stage X":
                if not stage_x or not stage_x.is_connected():
                    raise RuntimeError("Stage X not connected")
                pos = float(params.get("position", 0.0))
                stage_x.move_to(pos)
                self._wait_for_devices([stage_x], poll_interval=0.1)

            elif action == "Move Stage Y":
                if not stage_y or not stage_y.is_connected():
                    raise RuntimeError("Stage Y not connected")
                pos = float(params.get("position", 0.0))
                stage_y.move_to(pos)
                self._wait_for_devices([stage_y], poll_interval=0.1)

            elif action == "Collect Spectrum":
                if not cam or not cam.is_connected():
                    raise RuntimeError("Spectrometer camera not connected")

                if shutter:
                    shutter.set_shutter(True, channel=self.hw.shutter_channel)

                exposure_time = float(cam.get_exposure())
                stab_delay = max(3.0, exposure_time)
                if not self._sleep_interruptible(stab_delay, step_s=0.1):
                    break

                custom_prefix = str(params.get("prefix", "")).strip()
                if custom_prefix:
                    clean_prefix = (
                        "".join(c for c in custom_prefix if c.isalnum() or c in (" ", "_", "-"))
                        .strip()
                        .replace(" ", "_")
                    )
                else:
                    clean_prefix = ""

                base_prefix = clean_prefix if clean_prefix else f"step_{orig_step_num:03d}"
                step_name = f"{base_prefix}_iter{iter_num:02d}" if total_iters > 1 else base_prefix
                if comment:
                    clean_comment = (
                        "".join(c for c in comment if c.isalnum() or c in (" ", "_", "-"))
                        .strip()
                        .replace(" ", "_")
                    )
                    if clean_comment:
                        step_name += f"_{clean_comment}"

                self._save_and_emit_spectrum(
                    cam=cam,
                    step_name=step_name,
                    step_meta=None,
                    shutter=shutter,
                    close_shutter_after=True,
                    allow_filename_collision_suffix=True,
                )

            elif action == "Wide Spectrum":
                if not cam or not cam.is_connected():
                    raise RuntimeError("Spectrometer camera not connected")
                if shutter:
                    shutter.set_shutter(True, channel=self.hw.shutter_channel)

                custom_prefix = str(params.get("prefix", "")).strip()
                clean_prefix = (
                    "".join(c for c in custom_prefix if c.isalnum() or c in (" ", "_", "-"))
                    .strip()
                    .replace(" ", "_")
                ) if custom_prefix else ""
                base_prefix = clean_prefix if clean_prefix else f"wide_step_{orig_step_num:03d}"
                step_name = f"{base_prefix}_iter{iter_num:02d}" if total_iters > 1 else base_prefix

                merged_cfg = dict(self.default_stitch_config)
                merged_cfg.update(params)
                self._save_and_emit_spectrum(
                    cam=cam,
                    step_name=step_name,
                    step_meta=None,
                    shutter=shutter,
                    close_shutter_after=True,
                    allow_filename_collision_suffix=True,
                    stitch_override=merged_cfg,
                )

        if self._running:
            self.progress.emit(total_steps, "Sequence Complete", 100)
            self.finished.emit(True, "Custom sequence executed successfully.")
        else:
            self.finished.emit(False, "Sequence aborted by user.")


class StitchWorker(BaseSequenceWorker):
    """Background worker to execute a standalone Wide Spectrum scan."""

    _failure_log_label = "Wide spectrum scan failed"

    def __init__(
        self,
        hardware_manager: Any,
        stitch_config: Dict[str, Any],
        data_dir: str,
        metadata: Dict[str, Any],
        background: Optional[np.ndarray] = None,
        background_exposure: Optional[float] = None,
        processing_mode: str = "Raw Data",
    ) -> None:
        super().__init__(
            hardware_manager=hardware_manager,
            data_dir=data_dir,
            metadata=metadata,
            background=background,
            background_exposure=background_exposure,
            processing_mode=processing_mode,
            stitch_config=stitch_config,
        )

    def _execute_sequence(self) -> None:
        cfg = self.stitch_config or {}
        cam = self.hw.get_spectroscopy_camera()
        if not cam or not cam.is_connected():
            raise RuntimeError("Spectroscopy camera not connected.")

        shutter = getattr(self.hw, "shutter", None)
        if shutter and shutter.is_connected():
            shutter.set_shutter(True, channel=self.hw.shutter_channel)

        base_name = str(cfg.get("filename", "")).strip() or f"wide_spectrum_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        if base_name.lower().endswith(".csv"):
            base_name = base_name[:-4]
        save_individual = bool(cfg.get("save_individual", False))
        save_merged = bool(cfg.get("save_merged", True))

        def _format_center(center_nm: float) -> str:
            unit = getattr(self.hw, "spectral_unit", "nm")
            if unit == "meV":
                return f"{float(conversions.nm_to_meV(center_nm)):.1f} meV"
            if unit in ("cm⁻¹", "cm-1"):
                return f"{float(conversions.nm_to_inv_cm(center_nm)):.1f} cm⁻¹"
            return f"{center_nm:.1f} nm"

        def _on_win(idx: int, total: int, spec: Any, wx: np.ndarray, wy: np.ndarray) -> None:
            pct = round(100.0 * idx / max(1, total))
            self.progress.emit(idx, f"Window {idx}/{total} ({_format_center(spec.center_nm)})", pct)
            if save_merged:
                self.measurement_ready.emit(wx, wy, base_name)

        def _on_indiv(win_data: Any) -> None:
            if save_individual:
                win_stem = format_window_stem(
                    base_name,
                    win_data.spec.index,
                    win_data.spec.center_nm,
                    getattr(self.hw, "spectral_unit", "nm"),
                )
                self.measurement_ready.emit(win_data.wavelengths_nm, win_data.intensities, win_stem)

        try:
            res = acquire_stitched_spectrum(
                hw=self.hw,
                start_nm=float(cfg.get("start_nm", 800.0)),
                end_nm=float(cfg.get("end_nm", 1050.0)),
                overlap_pct=float(cfg.get("overlap_pct", 5.0)),
                edge_trim_pct=float(cfg.get("edge_trim_pct", 2.0)),
                background_mode=str(cfg.get("background_mode", "current")),
                background=self.background,
                background_exposure_ms=self.background_exposure,
                processing_mode=self.processing_mode,
                data_dir=self.data_dir,
                save_individual=save_individual,
                individual_prefix=base_name,
                base_metadata=self._copy_run_metadata(),
                stop_check=lambda: self._running,
                on_window_ready=_on_win,
                on_individual_window=_on_indiv if save_individual else None,
            )
        except InterruptedError:
            self.finished.emit(False, "Wide spectrum scan aborted by user.")
            return
        finally:
            if shutter and shutter.is_connected():
                shutter.set_shutter(False, channel=self.hw.shutter_channel)

        if save_merged:
            meta = self._copy_run_metadata()
            meta.update(res.metadata)
            result = MeasurementResult(
                timestamp=datetime.now(),
                integration_time=float(cam.get_exposure()),
                metadata=meta,
                wavelengths=res.wavelengths_nm,
                intensities=res.intensities,
            )
            dm = DataManager(data_root=self.data_dir)
            save_path = os.path.join(self.data_dir, f"{base_name}.csv")
            collision_idx = 1
            while os.path.exists(save_path):
                save_path = os.path.join(self.data_dir, f"{base_name}_{collision_idx}.csv")
                collision_idx += 1
            dm.save_spectrum(result, save_path)
            self.measurement_ready.emit(res.wavelengths_nm, res.intensities, os.path.splitext(os.path.basename(save_path))[0])

        self.progress.emit(len(res.windows), "Wide Spectrum Complete", 100)
        self.finished.emit(True, "Wide spectrum acquisition complete.")
