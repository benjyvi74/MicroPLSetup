"""
Step-and-glue spectral stitching planner, resampler, and acquisition engine.
"""

from __future__ import annotations

import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

import numpy as np

from .calibration import SpectrometerCalibration
from .data_manager import DataManager
from .measurement import MeasurementResult
from ..utils import conversions

logger = logging.getLogger(__name__)


def format_window_stem(
    individual_prefix: str,
    window_index: int,
    center_nm: float,
    spectral_unit: str = "nm",
) -> str:
    """Build the filename stem for an individual stitch window in the active spectral unit."""
    if spectral_unit == "meV":
        val_str = f"{float(conversions.nm_to_meV(center_nm)):.1f}meV"
    elif spectral_unit in ("cm⁻¹", "cm-1"):
        val_str = f"{float(conversions.nm_to_inv_cm(center_nm)):.1f}cm-1"
    else:
        val_str = f"{center_nm:.1f}nm"
    return f"{individual_prefix}_w{window_index + 1:02d}_{val_str}"


@dataclass(frozen=True)
class StitchWindowSpec:
    """Planned monochromator window for wide-range spectral stitching."""

    index: int
    center_nm: float
    min_nm: float
    max_nm: float


@dataclass
class StitchWindowData:
    """Acquired spectrum for a single monochromator center wavelength."""

    spec: StitchWindowSpec
    wavelengths_nm: np.ndarray
    intensities: np.ndarray


@dataclass
class StitchResult:
    """Final stitched spectrum together with its constituent windows and metadata."""

    wavelengths_nm: np.ndarray
    intensities: np.ndarray
    windows: List[StitchWindowData]
    metadata: Dict[str, Any]


def _trimmed_bounds(axis: np.ndarray, edge_trim_pct: float) -> Tuple[float, float, int, int]:
    """Return usable (min_nm, max_nm, lo_idx, hi_idx) after trimming outer edge pixels."""
    n = axis.size
    if n < 4:
        lo_val = float(np.min(axis))
        hi_val = float(np.max(axis))
        return lo_val, hi_val, 0, n
    trim = max(0, min(n // 4, round(n * max(0.0, edge_trim_pct) / 100.0)))
    lo = trim
    hi = n - trim
    sub = axis[lo:hi]
    return float(np.min(sub)), float(np.max(sub)), lo, hi


def _window_span_at_center(
    calibration: SpectrometerCalibration,
    center_nm: float,
    grating_g_mm: float,
    center_pixel: float,
    num_pixels: int,
    roi_offset: int,
    hbin: int,
    edge_trim_pct: float,
) -> Tuple[float, float]:
    """Compute usable (min_nm, max_nm) for a candidate monochromator center."""
    calibration.update_params(center_nm, grating_g_mm, center_pixel=center_pixel)
    axis = calibration.get_wavelength_axis(num_pixels, roi_offset=roi_offset, hbin=hbin)
    w_min, w_max, _, _ = _trimmed_bounds(axis, edge_trim_pct)
    return w_min, w_max


def plan_stitch_windows(
    start_nm: float,
    end_nm: float,
    overlap_pct: float,
    edge_trim_pct: float,
    calibration: SpectrometerCalibration,
    grating_g_mm: float,
    center_pixel: float,
    num_pixels: int,
    roi_offset: int = 0,
    hbin: int = 1,
    deviation_deg: Optional[float] = None,
) -> List[StitchWindowSpec]:
    """
    Compute adaptive monochromator centers covering [start_nm, end_nm] with
    at least ``overlap_pct`` overlap between adjacent trimmed windows.
    """
    if start_nm <= 0 or end_nm <= start_nm:
        raise ValueError("Invalid wavelength range: require 0 < start_nm < end_nm.")
    if not (0.0 <= overlap_pct < 90.0):
        raise ValueError("Overlap must be between 0% and 90%.")
    if grating_g_mm <= 0:
        raise ValueError("Grating density must be positive.")

    dev_deg = float(np.rad2deg(calibration.delta) * 2.0) if deviation_deg is None else float(deviation_deg)
    max_wl = calibration.get_max_wavelength_nm(grating_g_mm, deviation_deg=dev_deg)
    if end_nm > max_wl:
        raise ValueError(
            f"End wavelength {end_nm:.1f} nm exceeds the {int(grating_g_mm)} g/mm "
            f"grating limit ({max_wl:.1f} nm)."
        )

    orig_center = calibration.center_wavelength
    orig_grating = calibration.grating_g_mm
    orig_cp = calibration.center_pixel
    orig_order = calibration.order

    try:
        windows: List[StitchWindowSpec] = []
        # Estimate initial center so the first window's left edge covers start_nm
        w0_min, w0_max = _window_span_at_center(
            calibration, start_nm, grating_g_mm, center_pixel, num_pixels, roi_offset, hbin, edge_trim_pct
        )
        half_span = max(0.5, (w0_max - w0_min) * 0.5)
        center = min(max_wl - 0.1, start_nm + half_span * 0.95)

        overlap_frac = overlap_pct / 100.0
        max_windows = 200
        for idx in range(max_windows):
            w_min, w_max = _window_span_at_center(
                calibration, center, grating_g_mm, center_pixel, num_pixels, roi_offset, hbin, edge_trim_pct
            )
            # Nudge first window left if its trimmed edge starts past start_nm
            if idx == 0 and w_min > start_nm:
                center = max(1.0, center - (w_min - start_nm) - 0.5)
                w_min, w_max = _window_span_at_center(
                    calibration, center, grating_g_mm, center_pixel, num_pixels, roi_offset, hbin, edge_trim_pct
                )

            windows.append(
                StitchWindowSpec(
                    index=idx,
                    center_nm=round(float(center), 3),
                    min_nm=float(w_min),
                    max_nm=float(w_max),
                )
            )
            if w_max >= end_nm:
                break

            span = max(0.5, w_max - w_min)
            step = max(0.25, span * (1.0 - overlap_frac))
            next_center = center + step
            if next_center > max_wl:
                # Try placing the final window centered below max_wl if it can still reach end_nm
                if center >= max_wl - 0.1:
                    break
                next_center = max_wl - 0.05
            center = next_center

        return windows
    finally:
        calibration.update_params(orig_center, orig_grating, center_pixel=orig_cp, order=orig_order)


def _compute_blend_weights(
    grid: np.ndarray,
    bounds: List[Tuple[float, float]],
    idx: int,
) -> np.ndarray:
    """Compute linear cross-fade weights for window ``idx`` over ``grid``."""
    w_min, w_max = bounds[idx]
    weights = np.zeros_like(grid, dtype=np.float64)
    inside = (grid >= w_min) & (grid <= w_max)
    weights[inside] = 1.0

    # Left overlap with previous window
    if idx > 0:
        prev_max = bounds[idx - 1][1]
        if prev_max > w_min:
            ov = (grid >= w_min) & (grid <= prev_max)
            weights[ov] = (grid[ov] - w_min) / max(1e-9, prev_max - w_min)

    # Right overlap with next window
    if idx + 1 < len(bounds):
        next_min = bounds[idx + 1][0]
        if w_max > next_min:
            ov = (grid >= next_min) & (grid <= w_max)
            right_ramp = (w_max - grid[ov]) / max(1e-9, w_max - next_min)
            weights[ov] = np.minimum(weights[ov], right_ramp)

    return np.clip(weights, 0.0, 1.0)


def stitch_spectra(
    windows: List[StitchWindowData],
    start_nm: Optional[float] = None,
    end_nm: Optional[float] = None,
    edge_trim_pct: float = 2.0,
) -> Tuple[np.ndarray, np.ndarray]:
    """
    Resample and blend overlapping spectral windows onto a uniform wavelength grid.
    Uses linear cross-fading across overlap regions to eliminate step seams.
    """
    if not windows:
        raise ValueError("Cannot stitch empty window list.")

    prepared: List[Tuple[np.ndarray, np.ndarray, Tuple[float, float]]] = []
    spacings: List[float] = []
    for win in sorted(windows, key=lambda w: w.spec.center_nm):
        wl = np.asarray(win.wavelengths_nm, dtype=np.float64)
        y = np.asarray(win.intensities, dtype=np.float64)
        if wl.size != y.size or wl.size == 0:
            continue
        order = np.argsort(wl)
        wl = wl[order]
        y = y[order]

        _, _, lo, hi = _trimmed_bounds(wl, edge_trim_pct)
        wl = wl[lo:hi]
        y = y[lo:hi]
        if wl.size < 2:
            continue
        diffs = np.abs(np.diff(wl))
        diffs = diffs[diffs > 0]
        if diffs.size > 0:
            spacings.append(float(np.median(diffs)))
        prepared.append((wl, y, (float(wl[0]), float(wl[-1]))))

    if not prepared:
        raise ValueError("No valid spectral data in windows.")

    d_lambda = float(np.median(spacings)) if spacings else 0.05
    d_lambda = max(d_lambda, 1e-4)

    avail_min = min(b[0] for _, _, b in prepared)
    avail_max = max(b[1] for _, _, b in prepared)
    grid_min = avail_min if start_nm is None else max(avail_min, float(start_nm))
    grid_max = avail_max if end_nm is None else min(avail_max, float(end_nm))
    if grid_max <= grid_min:
        grid_min, grid_max = avail_min, avail_max

    n_pts = max(2, round((grid_max - grid_min) / d_lambda) + 1)
    grid = np.linspace(grid_min, grid_max, n_pts, dtype=np.float64)

    bounds = [b for _, _, b in prepared]
    num = np.zeros_like(grid, dtype=np.float64)
    den = np.zeros_like(grid, dtype=np.float64)

    for idx, (wl, y, (b_lo, b_hi)) in enumerate(prepared):
        mask = (grid >= b_lo) & (grid <= b_hi)
        if not np.any(mask):
            continue
        y_interp = np.interp(grid[mask], wl, y)
        w_full = _compute_blend_weights(grid, bounds, idx)
        w_local = w_full[mask]
        # Guarantee positive weight where only one window covers a grid point
        w_local = np.where(w_local <= 0.0, 1e-6, w_local)
        num[mask] += w_local * y_interp
        den[mask] += w_local

    valid = den > 0
    out_y = np.zeros_like(grid, dtype=np.float64)
    out_y[valid] = num[valid] / den[valid]
    return grid[valid], out_y[valid]


def acquire_stitched_spectrum(
    hw: Any,
    start_nm: float,
    end_nm: float,
    overlap_pct: float = 15.0,
    edge_trim_pct: float = 2.0,
    background_mode: str = "current",
    background: Optional[np.ndarray] = None,
    background_exposure_ms: Optional[float] = None,
    processing_mode: str = "Raw Data",
    settle_s: float = 0.15,
    data_dir: Optional[str] = None,
    save_individual: bool = False,
    individual_prefix: str = "wide_window",
    base_metadata: Optional[Dict[str, Any]] = None,
    stop_check: Optional[Callable[[], bool]] = None,
    on_window_ready: Optional[Callable[[int, int, StitchWindowSpec, np.ndarray, np.ndarray], None]] = None,
    on_individual_window: Optional[Callable[[StitchWindowData], None]] = None,
) -> StitchResult:
    """
    Step the monochromator across planned windows, acquire spectra, optionally
    save individual raw files, and return the stitched wide-range spectrum.
    """
    cam_id = hw.get_spectroscopy_camera_id()
    cam = hw.get_camera(cam_id) if cam_id else None
    if not cam or not cam.is_connected():
        raise RuntimeError("Spectroscopy camera not connected.")

    mono_id = hw.active_monochromator_id
    mono = hw.get_instrument(mono_id) if mono_id else None
    if not mono or not mono.is_connected():
        raise RuntimeError("Monochromator not connected.")

    shutter = getattr(hw, "shutter", None)
    if background_mode == "per_window" and (not shutter or not shutter.is_connected()):
        raise RuntimeError("Per-window background requires a connected automated shutter.")

    mono_cfg = hw.get_monochromator_config(mono_id) if mono_id else {}
    gratings = (
        getattr(mono, "gratings", None)
        or getattr(mono, "grating_densities", None)
        or mono_cfg.get("gratings")
    )
    if not gratings:
        raise RuntimeError("Monochromator gratings list is unavailable.")
    g_idx = int(mono.get_grating()) if hasattr(mono, "get_grating") else int(mono_cfg.get("grating_idx", 1))
    if g_idx < 0 or g_idx >= len(gratings):
        raise RuntimeError("Could not determine active monochromator grating.")
    grating_g_mm = float(gratings[g_idx])

    cam_cfg = hw.get_camera_config(cam_id) or {}
    det_w = int(cam_cfg.get("detector_size", [1024, 256])[0])
    roi = cam.get_roi() if hasattr(cam, "get_roi") else (1, det_w, 1, 1, 1, 1)
    x_start, x_end, hbin = int(roi[0]), int(roi[1]), max(1, int(roi[4]))
    num_pixels = max(1, (x_end - x_start + 1) // hbin)
    roi_offset = x_start - 1

    dev_deg = float(mono_cfg.get("calibration", {}).get("deviation_deg", 18.5))

    windows_spec = plan_stitch_windows(
        start_nm=start_nm,
        end_nm=end_nm,
        overlap_pct=overlap_pct,
        edge_trim_pct=edge_trim_pct,
        calibration=hw.calibration,
        grating_g_mm=grating_g_mm,
        center_pixel=det_w / 2.0,
        num_pixels=num_pixels,
        roi_offset=roi_offset,
        hbin=hbin,
        deviation_deg=dev_deg,
    )

    acquired: List[StitchWindowData] = []
    total_windows = len(windows_spec)
    exposure_s = float(cam.get_exposure())
    dm = DataManager(data_root=data_dir) if (save_individual and data_dir) else None
    from ..gui.automation.helpers import acquire_spectrum_synchronized

    for spec in windows_spec:
        if stop_check is not None and not stop_check():
            raise InterruptedError("Wide spectrum acquisition aborted by user.")

        mono.set_spectral_position(spec.center_nm, "nm")
        if settle_s > 0:
            time.sleep(settle_s)
        if stop_check is not None and not stop_check():
            raise InterruptedError("Wide spectrum acquisition aborted by user.")

        win_bg: Optional[np.ndarray] = None
        win_bg_exp_s: Optional[float] = None
        effective_mode = processing_mode

        if background_mode == "per_window":
            assert shutter is not None
            shutter.set_shutter(False, channel=hw.shutter_channel)
            time.sleep(0.05)
            bg_raw = acquire_spectrum_synchronized(cam, hw)
            if bg_raw.ndim == 2:
                bg_raw = np.sum(bg_raw, axis=0)
            win_bg = bg_raw
            win_bg_exp_s = exposure_s
            shutter.set_shutter(True, channel=hw.shutter_channel)
            time.sleep(0.05)
            if "Background" not in effective_mode:
                effective_mode = "Background correction"
        elif background_mode == "current":
            win_bg = background
            win_bg_exp_s = (background_exposure_ms / 1000.0) if background_exposure_ms else None
        else:
            # background_mode == "none"
            if "Time Normalized" in effective_mode:
                effective_mode = "Time Normalized"
            else:
                effective_mode = "Raw Data"

        raw_data = acquire_spectrum_synchronized(cam, hw)
        if raw_data.ndim == 2:
            raw_data = np.sum(raw_data, axis=0)

        x_axis = hw.get_wavelength_axis(cam_id)
        if x_axis is None:
            hw.calibration.update_params(spec.center_nm, grating_g_mm, center_pixel=det_w / 2.0)
            x_axis = hw.calibration.get_wavelength_axis(num_pixels=num_pixels, roi_offset=roi_offset, hbin=hbin)
        res = MeasurementResult(
            timestamp=datetime.now(),
            integration_time=exposure_s,
            wavelengths=x_axis,
            intensities=raw_data,
            background=win_bg,
            background_exposure=win_bg_exp_s,
            metadata=dict(base_metadata) if base_metadata else {},
        )
        res.process(effective_mode)
        processed_y = res.intensities if res.intensities is not None else raw_data

        win_data = StitchWindowData(spec=spec, wavelengths_nm=x_axis, intensities=processed_y)
        acquired.append(win_data)

        if dm is not None and data_dir is not None:
            res.metadata["Wide_Spectrum_Window"] = f"{spec.index + 1}/{total_windows}"
            res.metadata["Wide_Spectrum_Center_nm"] = spec.center_nm
            win_stem = format_window_stem(
                individual_prefix,
                spec.index,
                spec.center_nm,
                getattr(hw, "spectral_unit", "nm"),
            )
            dm.save_spectrum(res, os.path.join(data_dir, f"{win_stem}.csv"))

        if on_individual_window is not None:
            on_individual_window(win_data)

        if on_window_ready is not None:
            stitched_x, stitched_y = stitch_spectra(
                acquired,
                start_nm=start_nm,
                end_nm=min(end_nm, float(np.max(x_axis))),
                edge_trim_pct=edge_trim_pct,
            )
            on_window_ready(spec.index + 1, total_windows, spec, stitched_x, stitched_y)

    stitched_wl, stitched_y = stitch_spectra(
        acquired,
        start_nm=start_nm,
        end_nm=end_nm,
        edge_trim_pct=edge_trim_pct,
    )
    meta = {
        "Wide_Spectrum": True,
        "Wide_Spectrum_Start_nm": float(start_nm),
        "Wide_Spectrum_End_nm": float(end_nm),
        "Wide_Spectrum_Overlap_pct": float(overlap_pct),
        "Wide_Spectrum_Edge_Trim_pct": float(edge_trim_pct),
        "Wide_Spectrum_Windows": total_windows,
        "Wide_Spectrum_Background": background_mode,
    }
    return StitchResult(
        wavelengths_nm=stitched_wl,
        intensities=stitched_y,
        windows=acquired,
        metadata=meta,
    )
