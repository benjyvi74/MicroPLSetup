"""
General Custom Sequence Editor section for AutomationPanel.
"""

from __future__ import annotations

import json
from typing import Any, Callable, Dict, List, Optional

from ...qt import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHeaderView,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
    Qt,
)
from ...hardware.manager import HardwareManager
from .helpers import (
    CUSTOM_SEQUENCE_ACTIONS,
    build_table_toolbar_buttons,
    ensure_sequences_dir,
    populate_power_combo,
    reindex_step_column,
    remove_selected_table_rows,
    select_nearest_power_in_combo,
)
from .widgets import LoopParamWidget, ReorderableTableWidget, WideSpectrumParamWidget


class CustomSequenceSection(QGroupBox):
    """Controls for creating, looping, importing/exporting, and running custom sequences."""

    def __init__(
        self,
        hw: HardwareManager,
        get_stage_limit: Callable[[], float],
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__("Custom Sequence Editor", parent)
        self.hw = hw
        self._get_stage_limit = get_stage_limit
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        self.custom_seq_table = ReorderableTableWidget()
        toolbar = build_table_toolbar_buttons(
            on_add=self.on_add_custom_step,
            on_remove=self._on_remove_custom_step,
            on_clear=lambda: self.custom_seq_table.setRowCount(0),
        )
        toolbar.addSpacing(6)

        sep = QFrame()
        sep.setFrameShape(QFrame.Shape.VLine)
        sep.setFrameShadow(QFrame.Shadow.Sunken)
        toolbar.addWidget(sep)
        toolbar.addSpacing(6)

        import_btn = QPushButton("Import")
        import_btn.setFixedWidth(80)
        import_btn.clicked.connect(self._on_import_custom_sequence)
        toolbar.addWidget(import_btn)

        export_btn = QPushButton("Export")
        export_btn.setFixedWidth(80)
        export_btn.clicked.connect(self._on_export_custom_sequence)
        toolbar.addWidget(export_btn)

        toolbar.addStretch()
        layout.addLayout(toolbar)

        self.custom_seq_table.setColumnCount(4)
        self.custom_seq_table.setHorizontalHeaderLabels(["Step #", "Action", "Parameters", "Label/Comment"])
        self.custom_seq_table.set_combo_reconnect_callback(1, self._on_custom_action_changed)
        self.custom_seq_table.order_changed.connect(self._reindex_custom_steps)
        self.custom_seq_table.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
        self.custom_seq_table.setSelectionMode(QTableWidget.SelectionMode.ExtendedSelection)
        header = self.custom_seq_table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.custom_seq_table.setMinimumHeight(200)
        layout.addWidget(self.custom_seq_table)

        self.custom_run_btn = QPushButton("START CUSTOM SEQUENCE")
        self.custom_run_btn.setFixedWidth(160)
        self.custom_run_btn.setStyleSheet("background-color: #27ae60; color: white; font-weight: bold;")
        self.custom_run_btn.hide()
        layout.addWidget(self.custom_run_btn)

    def _create_action_combo(self, selected_action: str = "Wait") -> QComboBox:
        act_combo = QComboBox()
        act_combo.addItems(CUSTOM_SEQUENCE_ACTIONS)
        act_combo.setCurrentText(selected_action)
        act_combo.currentIndexChanged.connect(self._on_custom_action_changed)
        return act_combo

    def on_add_custom_step(self) -> None:
        row = self.custom_seq_table.currentRow()
        row = self.custom_seq_table.rowCount() if row < 0 else row + 1

        self.custom_seq_table.insertRow(row)

        step_item = QTableWidgetItem()
        step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.custom_seq_table.setItem(row, 0, step_item)

        self.custom_seq_table.setCellWidget(row, 1, self._create_action_combo("Wait"))
        self._update_row_parameter_widget(row, "Wait")
        self.custom_seq_table.setItem(row, 3, QTableWidgetItem(""))
        self._reindex_custom_steps()

    def _on_custom_action_changed(self) -> None:
        combo = self.sender()
        if not isinstance(combo, QComboBox):
            return

        row = -1
        for r in range(self.custom_seq_table.rowCount()):
            if self.custom_seq_table.cellWidget(r, 1) == combo:
                row = r
                break

        if row >= 0:
            action = combo.currentText()
            self._update_row_parameter_widget(row, action)
            if action == "Repeat / Loop":
                self.custom_seq_table.setItem(row, 3, QTableWidgetItem(""))

    def _update_row_parameter_widget(self, row: int, action: str) -> None:
        max_limit = self._get_stage_limit() - 5.0

        if action == "Wait":
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 3600.0)
            spin.setValue(1.0)
            spin.setSuffix(" s")
            self.custom_seq_table.setCellWidget(row, 2, spin)
        elif action == "Shutter (linked)":
            combo = QComboBox()
            combo.addItem("Open", True)
            combo.addItem("Close", False)
            self.custom_seq_table.setCellWidget(row, 2, combo)
        elif action in ("Polarizer Angle", "HWP1 Angle", "HWP2 Angle"):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, 360.0)
            spin.setValue(0.0)
            spin.setSuffix(" °")
            self.custom_seq_table.setCellWidget(row, 2, spin)
        elif action == "Polarizer Power (calibrated)":
            combo = QComboBox()
            populate_power_combo(combo, self.hw.polarizer_calibration)
            self.custom_seq_table.setCellWidget(row, 2, combo)
        elif action in ("Move Stage X", "Move Stage Y"):
            spin = QDoubleSpinBox()
            spin.setRange(0.0, max_limit)
            spin.setValue(0.0)
            spin.setSuffix(" mm")
            self.custom_seq_table.setCellWidget(row, 2, spin)
        elif action == "Collect Spectrum":
            edit = QLineEdit()
            edit.setPlaceholderText(f"Prefix (default: step_{row + 1:03d})")
            self.custom_seq_table.setCellWidget(row, 2, edit)
        elif action == "Wide Spectrum":
            wide_widget = WideSpectrumParamWidget()
            self.custom_seq_table.setCellWidget(row, 2, wide_widget)
        elif action == "Repeat / Loop":
            default_to = max(1, row)
            total_rows = max(1, self.custom_seq_table.rowCount())
            loop_widget = LoopParamWidget(from_step=1, to_step=default_to, count=2, max_steps=total_rows)
            self.custom_seq_table.setCellWidget(row, 2, loop_widget)

    def _reindex_custom_steps(self) -> None:
        reindex_step_column(self.custom_seq_table, offset=1, editable=False)
        total_rows = self.custom_seq_table.rowCount()
        for r in range(total_rows):
            param_widget = self.custom_seq_table.cellWidget(r, 2)
            if isinstance(param_widget, LoopParamWidget):
                param_widget.set_max_steps(total_rows)
            elif isinstance(param_widget, QLineEdit):
                param_widget.setPlaceholderText(f"Prefix (default: step_{r + 1:03d})")

    def _on_remove_custom_step(self) -> None:
        remove_selected_table_rows(self.custom_seq_table, reindex_fn=self._reindex_custom_steps, fallback_last=True)

    def refresh_power_combos(self) -> None:
        for r in range(self.custom_seq_table.rowCount()):
            p_combo = self.custom_seq_table.cellWidget(r, 2)
            act_combo = self.custom_seq_table.cellWidget(r, 1)
            if isinstance(p_combo, QComboBox) and isinstance(act_combo, QComboBox):
                if act_combo.currentText() == "Polarizer Power (calibrated)":
                    populate_power_combo(p_combo, self.hw.polarizer_calibration)

    def serialize_custom_row(self, row: int) -> Dict[str, Any]:
        act_combo = self.custom_seq_table.cellWidget(row, 1)
        action = act_combo.currentText() if isinstance(act_combo, QComboBox) else "Wait"

        param_widget = self.custom_seq_table.cellWidget(row, 2)
        params: Dict[str, Any] = {}
        if action == "Wait" and isinstance(param_widget, QDoubleSpinBox):
            params["duration"] = param_widget.value()
        elif action == "Shutter (linked)" and isinstance(param_widget, QComboBox):
            params["open"] = param_widget.currentData()
        elif action in ("Polarizer Angle", "HWP1 Angle", "HWP2 Angle") and isinstance(param_widget, QDoubleSpinBox):
            params["angle"] = param_widget.value()
        elif action == "Polarizer Power (calibrated)" and isinstance(param_widget, QComboBox):
            params["power_w"] = param_widget.currentData()
        elif action in ("Move Stage X", "Move Stage Y") and isinstance(param_widget, QDoubleSpinBox):
            params["position"] = param_widget.value()
        elif action == "Repeat / Loop" and isinstance(param_widget, LoopParamWidget):
            from_s, to_s, cnt = param_widget.get_values()
            params["from_step"] = from_s
            params["to_step"] = to_s
            params["count"] = cnt
        elif action == "Collect Spectrum" and isinstance(param_widget, QLineEdit):
            prefix = param_widget.text().strip()
            if prefix:
                params["prefix"] = prefix
        elif action == "Wide Spectrum" and isinstance(param_widget, WideSpectrumParamWidget):
            params.update(param_widget.get_values())

        c_item = self.custom_seq_table.item(row, 3)
        comment = c_item.text() if c_item is not None else ""
        return {"action": action, "params": params, "comment": comment}

    def deserialize_custom_row(self, row: int, data: Dict[str, Any]) -> None:
        self.custom_seq_table.blockSignals(True)
        try:
            step_item = QTableWidgetItem(str(row + 1))
            step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.custom_seq_table.setItem(row, 0, step_item)

            action = str(data.get("action", "Wait"))
            if action == "Wait / Stabilize":
                action = "Wait"
            self.custom_seq_table.setCellWidget(row, 1, self._create_action_combo(action))

            self._update_row_parameter_widget(row, action)
            param_widget = self.custom_seq_table.cellWidget(row, 2)
            params: Dict[str, Any] = data.get("params", {})

            if action == "Wait" and isinstance(param_widget, QDoubleSpinBox):
                if "duration" in params:
                    param_widget.setValue(float(params["duration"]))
            elif action == "Shutter (linked)" and isinstance(param_widget, QComboBox):
                if "open" in params:
                    idx = param_widget.findData(params["open"])
                    if idx >= 0:
                        param_widget.setCurrentIndex(idx)
            elif action in ("Polarizer Angle", "HWP1 Angle", "HWP2 Angle") and isinstance(param_widget, QDoubleSpinBox):
                if "angle" in params:
                    param_widget.setValue(float(params["angle"]))
            elif action == "Polarizer Power (calibrated)" and isinstance(param_widget, QComboBox):
                if "power_w" in params and params["power_w"] is not None:
                    if not select_nearest_power_in_combo(param_widget, float(params["power_w"])):
                        idx = param_widget.findData(params["power_w"])
                        if idx >= 0:
                            param_widget.setCurrentIndex(idx)
            elif action in ("Move Stage X", "Move Stage Y") and isinstance(param_widget, QDoubleSpinBox):
                if "position" in params:
                    param_widget.setValue(float(params["position"]))
            elif action == "Repeat / Loop" and isinstance(param_widget, LoopParamWidget):
                param_widget.set_values(
                    int(params.get("from_step", 1)),
                    int(params.get("to_step", 1)),
                    int(params.get("count", 2)),
                )
            elif action == "Collect Spectrum" and isinstance(param_widget, QLineEdit):
                if "prefix" in params:
                    param_widget.setText(str(params["prefix"]))
            elif action == "Wide Spectrum" and isinstance(param_widget, WideSpectrumParamWidget):
                param_widget.set_values(params)

            self.custom_seq_table.setItem(row, 3, QTableWidgetItem(str(data.get("comment", ""))))
        finally:
            self.custom_seq_table.blockSignals(False)

    def _on_export_custom_sequence(self) -> None:
        path, _ = QFileDialog.getSaveFileName(
            self, "Export Custom Sequence", ensure_sequences_dir(), "JSON Files (*.json)"
        )
        if not path:
            return
        steps = [self.serialize_custom_row(r) for r in range(self.custom_seq_table.rowCount())]
        try:
            with open(path, "w") as f:
                json.dump(steps, f, indent=4)
            QMessageBox.information(self, "Success", f"Custom sequence saved to {path}")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to save custom sequence: {e}")

    def _on_import_custom_sequence(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Import Custom Sequence", ensure_sequences_dir(), "JSON Files (*.json)"
        )
        if not path:
            return
        try:
            with open(path, "r") as f:
                steps = json.load(f)
            if not isinstance(steps, list):
                raise ValueError("JSON must contain a list of steps.")
            self.import_state({"steps": steps})
            QMessageBox.information(self, "Success", f"Imported {len(steps)} steps.")
        except Exception as e:
            QMessageBox.critical(self, "Error", f"Failed to import custom sequence: {e}")

    def _on_repeat_custom_steps_dialog(self) -> None:
        from ..sequence_dialog import RepeatCustomStepsDialog

        total_rows = self.custom_seq_table.rowCount()
        if total_rows == 0:
            QMessageBox.information(
                self, "No Steps", "Please add at least one step to the sequence before configuring a loop."
            )
            return

        sel_model = self.custom_seq_table.selectionModel()
        selected_rows = [r.row() for r in sel_model.selectedRows()] if sel_model is not None else []
        if selected_rows:
            sel_from = min(selected_rows) + 1
            sel_to = max(selected_rows) + 1
        else:
            curr = self.custom_seq_table.currentRow()
            sel_from = 1
            sel_to = curr + 1 if curr >= 0 else total_rows

        dlg = RepeatCustomStepsDialog(total_rows, sel_from=sel_from, sel_to=sel_to, parent=self)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        f_step, t_step, count, action_mode = dlg.get_values()
        if action_mode == "loop_step":
            insert_row = t_step
            self.custom_seq_table.insertRow(insert_row)

            step_item = QTableWidgetItem()
            step_item.setFlags(step_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self.custom_seq_table.setItem(insert_row, 0, step_item)
            self.custom_seq_table.setCellWidget(insert_row, 1, self._create_action_combo("Repeat / Loop"))

            loop_widget = LoopParamWidget(f_step, t_step, count, max_steps=self.custom_seq_table.rowCount())
            self.custom_seq_table.setCellWidget(insert_row, 2, loop_widget)
            self.custom_seq_table.setItem(insert_row, 3, QTableWidgetItem(""))
            self._reindex_custom_steps()

        elif action_mode == "duplicate":
            if count <= 1:
                return
            rows_to_dup = [self.serialize_custom_row(r) for r in range(f_step - 1, t_step)]
            insert_pos = t_step
            for _ in range(count - 1):
                for row_data in rows_to_dup:
                    self.custom_seq_table.insertRow(insert_pos)
                    self.deserialize_custom_row(insert_pos, row_data)
                    insert_pos += 1
            self._reindex_custom_steps()

    def get_custom_sequence_steps(self) -> List[Dict[str, Any]]:
        steps: List[Dict[str, Any]] = []
        for r in range(self.custom_seq_table.rowCount()):
            act_combo = self.custom_seq_table.cellWidget(r, 1)
            if not isinstance(act_combo, QComboBox):
                continue
            action = act_combo.currentText()
            param_widget = self.custom_seq_table.cellWidget(r, 2)
            params: Dict[str, Any] = {}
            params_desc = ""

            if action == "Wait" and isinstance(param_widget, QDoubleSpinBox):
                duration = param_widget.value()
                params["duration"] = duration
                params_desc = f"{duration:.2f} s"
            elif action == "Shutter (linked)" and isinstance(param_widget, QComboBox):
                state = param_widget.currentData()
                params["open"] = state
                params_desc = "Open" if state else "Close"
            elif action in ("Polarizer Angle", "HWP1 Angle", "HWP2 Angle") and isinstance(param_widget, QDoubleSpinBox):
                angle = param_widget.value()
                params["angle"] = angle
                params_desc = f"{angle:.2f}°"
            elif action == "Polarizer Power (calibrated)" and isinstance(param_widget, QComboBox):
                p_w = param_widget.currentData()
                params["power_w"] = p_w
                params_desc = param_widget.currentText()
            elif action in ("Move Stage X", "Move Stage Y") and isinstance(param_widget, QDoubleSpinBox):
                pos = param_widget.value()
                params["position"] = pos
                params_desc = f"{pos:.3f} mm"
            elif action == "Collect Spectrum":
                if isinstance(param_widget, QLineEdit):
                    prefix = param_widget.text().strip()
                    if prefix:
                        params["prefix"] = prefix
                        params_desc = f"Prefix: {prefix}"
            elif action == "Repeat / Loop":
                if isinstance(param_widget, LoopParamWidget):
                    from_s, to_s, cnt = param_widget.get_values()
                else:
                    from_s, to_s, cnt = 1, 1, 2
                params["from_step"] = from_s
                params["to_step"] = to_s
                params["count"] = cnt
                params_desc = f"Steps {from_s} to {to_s} ({cnt}x total)"

            comment_item = self.custom_seq_table.item(r, 3)
            comment = comment_item.text() if comment_item is not None else ""
            steps.append(
                {
                    "action": action,
                    "params": params,
                    "params_desc": params_desc,
                    "comment": comment,
                }
            )
        return steps

    def export_state(self) -> Dict[str, Any]:
        return {
            "steps": [self.serialize_custom_row(r) for r in range(self.custom_seq_table.rowCount())],
        }

    def import_state(self, state: Dict[str, Any]) -> None:
        steps = state.get("steps", [])
        self.custom_seq_table.setRowCount(0)
        for r, step_data in enumerate(steps):
            self.custom_seq_table.insertRow(r)
            self.deserialize_custom_row(r, step_data)
        self._reindex_custom_steps()
