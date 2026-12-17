"""
Shared utilities for automation sequences, power formatting, and UI tables.
"""

from __future__ import annotations

import copy
import json
import logging
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple, cast

import numpy as np

from ...qt import (
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
    Qt,
)
from ...core.calibration import PolarizerCalibration
from ...core.profile import DEFAULT_PROFILES_DIR

logger = logging.getLogger(__name__)

DEFAULT_SEQUENCES_DIR = DEFAULT_PROFILES_DIR.parent / "sequences"


def ensure_sequences_dir() -> str:
    """Return (and create if needed) the default sequences directory next to profiles."""
    DEFAULT_SEQUENCES_DIR.mkdir(parents=True, exist_ok=True)
    return str(DEFAULT_SEQUENCES_DIR)

POWER_UNIT_MULTIPLIERS: Dict[str, float] = {
    "nW": 1e-9,
    "µW": 1e-6,
    "mW": 1e-3,
}

CUSTOM_SEQUENCE_ACTIONS: List[str] = [
    "Wait",
    "Shutter (linked)",
    "Polarizer Angle",
    "Polarizer Power (calibrated)",
    "HWP1 Angle",
    "HWP2 Angle",
    "Move Stage X",
    "Move Stage Y",
    "Collect Spectrum",
    "Wide Spectrum",
    "Repeat / Loop",
]


def format_power_w(p_w: float) -> str:
    """Format power in Watts to a human-readable string with units and precision."""
    abs_p = abs(p_w)
    if abs_p < 1e-9:  # < 1nW
        return f"{p_w * 1e12:.2f} pW"
    elif abs_p < 1e-6:  # < 1µW
        return f"{p_w * 1e9:.2f} nW"
    elif abs_p < 1e-3:  # < 1mW
        return f"{p_w * 1e6:.2f} µW"
    elif abs_p < 1:  # < 1W
        return f"{p_w * 1e3:.2f} mW"
    else:
        return f"{p_w:.3f} W"


def format_power_for_filename(power_w: float, m_decimals: int = 2) -> str:
    """Format optical power in Watts into a filename-safe comma-decimal string."""
    if power_w < 1e-6:
        raw = f"{power_w * 1e9:.1f}nW"
    elif power_w < 1e-3:
        raw = f"{power_w * 1e6:.1f}uW"
    else:
        raw = f"{power_w * 1e3:.{m_decimals}f}mW"
    return raw.replace(".", ",")


def populate_power_combo(
    combo: QComboBox,
    calibration: Optional[PolarizerCalibration],
    preserve_data: Optional[float] = None,
) -> None:
    """Populate a combo box with calibrated power points sorted in ascending order."""
    current_text = combo.currentText()
    current_data = combo.currentData() if preserve_data is None else preserve_data
    combo.clear()
    if not calibration or not calibration.points:
        combo.addItem("None (Calibrate first)")
        return

    sorted_points = sorted(
        calibration.points,
        key=lambda p: float(p["power"]) * POWER_UNIT_MULTIPLIERS.get(str(p["unit"]), 1.0),
    )
    for p in sorted_points:
        label = f"{p['power']} {p['unit']}"
        p_w = float(p["power"]) * POWER_UNIT_MULTIPLIERS.get(str(p["unit"]), 1.0)
        combo.addItem(label, p_w)

    if isinstance(current_data, (int, float)):
        for i in range(combo.count()):
            data = combo.itemData(i)
            if isinstance(data, (int, float)) and np.isclose(float(data), float(current_data), rtol=1e-6, atol=1e-12):
                combo.setCurrentIndex(i)
                return

    index = combo.findText(current_text)
    if index >= 0:
        combo.setCurrentIndex(index)


def select_nearest_power_in_combo(combo: QComboBox, target_w: Optional[float]) -> bool:
    """Select the calibrated combo item closest to ``target_w`` (in Watts)."""
    if target_w is None:
        return False
    best_idx = -1
    min_diff = float("inf")
    for i in range(combo.count()):
        val = combo.itemData(i)
        if isinstance(val, (int, float)):
            diff = abs(float(val) - float(target_w))
            if diff < min_diff:
                min_diff = diff
                best_idx = i
    if best_idx >= 0:
        combo.setCurrentIndex(best_idx)
        return True
    return False


def build_table_toolbar_buttons(
    on_add: Any,
    on_remove: Any,
    on_clear: Any,
) -> QHBoxLayout:
    """Create the standard ``+``, ``-``, and ``Clear All`` toolbar row."""
    toolbar = QHBoxLayout()

    add_btn = QPushButton("+")
    add_btn.setFixedWidth(30)
    add_btn.clicked.connect(on_add)
    toolbar.addWidget(add_btn)

    remove_btn = QPushButton("-")
    remove_btn.setFixedWidth(30)
    remove_btn.clicked.connect(on_remove)
    toolbar.addWidget(remove_btn)

    clear_btn = QPushButton("Clear All")
    clear_btn.setFixedWidth(80)
    clear_btn.clicked.connect(on_clear)
    toolbar.addWidget(clear_btn)

    return toolbar


def remove_selected_table_rows(
    table: QTableWidget,
    reindex_fn: Optional[Any] = None,
    fallback_last: bool = True,
) -> None:
    """Remove selected (or current/last) rows from a QTableWidget safely."""
    sel_model = table.selectionModel()
    selected_rows = [r.row() for r in sel_model.selectedRows()] if sel_model is not None else []
    if not selected_rows:
        curr = table.currentRow()
        if curr >= 0:
            selected_rows = [curr]
        elif fallback_last:
            last = table.rowCount() - 1
            if last >= 0:
                selected_rows = [last]

    if selected_rows:
        was_sorting = table.isSortingEnabled()
        table.setSortingEnabled(False)
        table.blockSignals(True)
        try:
            for r in sorted(set(selected_rows), reverse=True):
                table.removeRow(r)
        finally:
            table.blockSignals(False)
        if reindex_fn is not None:
            reindex_fn()
        table.setSortingEnabled(was_sorting)


def reindex_step_column(
    table: QTableWidget,
    offset: int = 1,
    editable: bool = False,
) -> None:
    """Update column 0 with sequential 1-based (or offset-based) step numbers."""
    was_sorting = table.isSortingEnabled()
    table.setSortingEnabled(False)
    table.blockSignals(True)
    try:
        for r in range(table.rowCount()):
            item = table.item(r, 0)
            if item is None:
                item = QTableWidgetItem()
                if not editable:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(r, 0, item)
            val = r + offset
            item.setData(Qt.ItemDataRole.EditRole, val)
            item.setText(str(val))
    finally:
        table.blockSignals(False)
    table.setSortingEnabled(was_sorting)


def unroll_custom_sequence(
    steps: List[Dict[str, Any]],
    max_total_steps: int = 10000,
) -> List[Dict[str, Any]]:
    """
    Unroll / expand a custom sequence containing 'Repeat / Loop' steps into a
    flat list of executable steps.

    Each step in the unrolled list contains:
      - 'action': action string
      - 'params': action parameters dict
      - 'params_desc': formatted description
      - 'comment': label/comment
      - 'orig_step_num': 1-based original index from the table
      - 'loop_iteration': 1-based loop iteration number for this step
      - 'total_iterations': total executions configured for the loop (1 if not in a loop)
    """
    if not steps:
        return []

    step_total_iters: Dict[int, int] = {i + 1: 1 for i in range(len(steps))}
    for idx, s in enumerate(steps):
        if s.get("action") == "Repeat / Loop":
            params = s.get("params", {})
            cnt = max(1, int(params.get("count", 1)))
            f_s = min(int(params.get("from_step", 1)), int(params.get("to_step", 1)))
            t_s = max(int(params.get("from_step", 1)), int(params.get("to_step", 1)))
            f_s = max(1, min(f_s, len(steps)))
            t_s = max(f_s, min(t_s, idx + 1))
            for st in range(f_s, t_s + 1):
                step_total_iters[st] = max(step_total_iters.get(st, 1), cnt)

    unrolled: List[Dict[str, Any]] = []
    current_iter: Dict[int, int] = {i + 1: 1 for i in range(len(steps))}
    loop_triggered: Dict[int, int] = {i + 1: 0 for i in range(len(steps))}

    pc = 0
    total_executed = 0

    while pc < len(steps) and total_executed < max_total_steps:
        s = steps[pc]
        step_num = pc + 1
        action = s.get("action", "")

        if action == "Repeat / Loop":
            params = s.get("params", {})
            target_count = max(1, int(params.get("count", 1)))
            f_s = min(int(params.get("from_step", 1)), int(params.get("to_step", 1)))
            t_s = max(int(params.get("from_step", 1)), int(params.get("to_step", 1)))
            f_s = max(1, min(f_s, len(steps)))
            t_s = max(f_s, min(t_s, step_num))

            if loop_triggered[step_num] < (target_count - 1):
                loop_triggered[step_num] += 1
                for inner_idx in range(f_s, t_s + 1):
                    if steps[inner_idx - 1].get("action") == "Repeat / Loop" and inner_idx != step_num:
                        loop_triggered[inner_idx] = 0
                pc = f_s - 1
                continue
            else:
                pc += 1
                continue
        else:
            iter_num = current_iter[step_num]
            total_iters = step_total_iters.get(step_num, 1)

            step_copy = copy.deepcopy(s)
            step_copy["orig_step_num"] = step_num
            step_copy["loop_iteration"] = iter_num
            step_copy["total_iterations"] = total_iters

            unrolled.append(step_copy)
            current_iter[step_num] += 1
            total_executed += 1
            pc += 1

    return unrolled


def acquire_spectrum_synchronized(cam: Any, hw: Any) -> np.ndarray:
    """
    Acquire a spectrum from the camera. If Live View is active, synchronize
    with the background service to fetch a live frame instead of calling
    acquire_spectrum directly (which would fail/conflict).
    """
    exposure_time = float(cam.get_exposure())
    spec_cam_id = hw.get_spectroscopy_camera_id()
    if cam.is_acquiring() and hasattr(hw, "service") and hw.service and spec_cam_id:
        frame_ready_event = threading.Event()
        captured_frame: Optional[np.ndarray] = None

        def on_frame(camera_id: str, data: np.ndarray) -> None:
            if camera_id == spec_cam_id:
                nonlocal captured_frame
                captured_frame = data
                frame_ready_event.set()

        hw.service.camera_frame_ready.connect(on_frame, Qt.ConnectionType.DirectConnection)

        try:
            timeout = (exposure_time * 3.0) + 2.0
            if frame_ready_event.wait(timeout):
                frame_ready_event.clear()
                if frame_ready_event.wait(timeout):
                    assert captured_frame is not None
                    return captured_frame
                else:
                    logger.warning(f"Live capture (2nd frame) timed out after {timeout}s")
            else:
                logger.warning(f"Live capture (1st frame) timed out after {timeout}s")
        finally:
            hw.service.camera_frame_ready.disconnect(on_frame)

    return cast(np.ndarray, cam.acquire_spectrum())


def add_import_export_buttons(
    layout: QHBoxLayout,
    on_import: Callable[[], None],
    on_export: Callable[[], None],
) -> Tuple[QPushButton, QPushButton]:
    """Append Import and Export buttons to an existing horizontal layout."""
    import_btn = QPushButton("Import")
    import_btn.setFixedWidth(80)
    import_btn.clicked.connect(on_import)
    layout.addWidget(import_btn)

    export_btn = QPushButton("Export")
    export_btn.setFixedWidth(80)
    export_btn.clicked.connect(on_export)
    layout.addWidget(export_btn)

    return import_btn, export_btn


def export_json_sequence(parent: QWidget, dialog_title: str, state: Dict[str, Any]) -> bool:
    """Prompt for a JSON file path and export a sequence state dictionary."""
    path, _ = QFileDialog.getSaveFileName(parent, dialog_title, ensure_sequences_dir(), "JSON Files (*.json)")
    if not path:
        return False
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=4)
        QMessageBox.information(parent, "Success", f"Sequence exported to {path}")
        return True
    except Exception as e:
        QMessageBox.critical(parent, "Error", f"Failed to export sequence: {e}")
        return False


def import_json_sequence(parent: QWidget, dialog_title: str) -> Optional[Dict[str, Any]]:
    """Prompt for a JSON file path and return the loaded sequence state dictionary."""
    path, _ = QFileDialog.getOpenFileName(parent, dialog_title, ensure_sequences_dir(), "JSON Files (*.json)")
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("JSON file must contain a sequence object.")
        return data
    except Exception as e:
        QMessageBox.critical(parent, "Error", f"Failed to import sequence: {e}")
        return None
