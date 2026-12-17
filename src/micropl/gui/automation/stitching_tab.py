"""
Wide Spectrum (Step-and-Glue) configuration tab for AutomationPanel.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, Optional

from ...hardware.manager import HardwareManager
from ...utils import conversions
from ...qt import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QStandardItemModel,
    QVBoxLayout,
    QWidget,
    Qt,
)
from .helpers import add_import_export_buttons, export_json_sequence, import_json_sequence

_BG_MODES = [
    ("Use Current Background", "current"),
    ("Per-Window Background (Shutter)", "per_window"),
    ("None", "none"),
]


class WideSpectrumTab(QGroupBox):
    """Configuration editor for wide-range stitched spectral acquisition."""

    def __init__(self, hw: HardwareManager, parent: Optional[QWidget] = None) -> None:
        super().__init__("Wide Spectrum Configuration", parent)
        self.hw = hw
        self._current_unit: str = getattr(self.hw, "spectral_unit", "nm") or "nm"
        self.setStyleSheet("QGroupBox { font-weight: bold; }")
        self._init_ui()
        self._apply_unit_formatting(self._current_unit)
        self._set_nm_bounds_into_spins(800.0, 1050.0)
        self.refresh_shutter_availability()

    def _init_ui(self) -> None:
        layout = QVBoxLayout()
        layout.setContentsMargins(5, 5, 5, 5)
        self.setLayout(layout)

        panels_row = QHBoxLayout()

        # 1. Wavelength Range & Stitching Parameters
        range_group = QGroupBox("Spectral Range && Stitching")
        range_group.setStyleSheet("QGroupBox { font-weight: normal; }")
        grid = QGridLayout(range_group)
        grid.setContentsMargins(10, 8, 10, 8)
        grid.setVerticalSpacing(8)
        grid.setHorizontalSpacing(14)

        grid.addWidget(QLabel("Start:"), 0, 0)
        self.start_nm_spin = QDoubleSpinBox()
        self.start_nm_spin.setRange(100.0, 5000.0)
        self.start_nm_spin.setDecimals(1)
        self.start_nm_spin.setValue(800.0)
        self.start_nm_spin.setSuffix(" nm")
        grid.addWidget(self.start_nm_spin, 0, 1)

        grid.addWidget(QLabel("End:"), 0, 2)
        self.end_nm_spin = QDoubleSpinBox()
        self.end_nm_spin.setRange(100.0, 5000.0)
        self.end_nm_spin.setDecimals(1)
        self.end_nm_spin.setValue(1050.0)
        self.end_nm_spin.setSuffix(" nm")
        grid.addWidget(self.end_nm_spin, 0, 3)

        grid.addWidget(QLabel("Overlap:"), 1, 0)
        self.overlap_spin = QDoubleSpinBox()
        self.overlap_spin.setRange(0.0, 80.0)
        self.overlap_spin.setDecimals(1)
        self.overlap_spin.setValue(5.0)
        self.overlap_spin.setSuffix(" %")
        grid.addWidget(self.overlap_spin, 1, 1)

        grid.addWidget(QLabel("Edge Trim:"), 1, 2)
        self.edge_trim_spin = QDoubleSpinBox()
        self.edge_trim_spin.setRange(0.0, 20.0)
        self.edge_trim_spin.setDecimals(1)
        self.edge_trim_spin.setValue(2.0)
        self.edge_trim_spin.setSuffix(" %")
        grid.addWidget(self.edge_trim_spin, 1, 3)

        panels_row.addWidget(range_group)

        # 2. Background & Saving Options
        opts_group = QGroupBox("Background && Output")
        opts_group.setStyleSheet("QGroupBox { font-weight: normal; }")
        opts_grid = QGridLayout(opts_group)
        opts_grid.setContentsMargins(10, 8, 10, 8)
        opts_grid.setVerticalSpacing(8)
        opts_grid.setHorizontalSpacing(14)

        opts_grid.addWidget(QLabel("Background:"), 0, 0)
        self.bg_combo = QComboBox()
        for label, key in _BG_MODES:
            self.bg_combo.addItem(label, key)
        opts_grid.addWidget(self.bg_combo, 0, 1, 1, 3)

        save_row = QVBoxLayout()
        save_row.setSpacing(4)
        self.save_merged_chk = QCheckBox("Save merged file")
        self.save_merged_chk.setChecked(True)
        save_row.addWidget(self.save_merged_chk)

        self.save_individual_chk = QCheckBox("Save individual files (per center wavelength)")
        self.save_individual_chk.setChecked(False)
        save_row.addWidget(self.save_individual_chk)
        opts_grid.addLayout(save_row, 1, 0, 1, 4)

        panels_row.addWidget(opts_group)
        layout.addLayout(panels_row)
        layout.addStretch()

        # Bottom row: Import / Export on the right
        bottom_row = QHBoxLayout()
        bottom_row.addStretch()
        add_import_export_buttons(
            bottom_row,
            on_import=self.import_config,
            on_export=self.export_config,
        )
        layout.addLayout(bottom_row)

        # Keep shutter gating and spectral units synced with hardware changes
        try:
            service = self.hw.service
            service.shutter_status_changed.connect(lambda *_: self.refresh_shutter_availability())
            service.spectral_unit_changed.connect(self.on_spectral_unit_changed)
        except Exception:
            pass

    @staticmethod
    def _to_nm(val: float, unit: str) -> float:
        if unit == "meV":
            return float(conversions.meV_to_nm(val))
        if unit in ("cm⁻¹", "cm-1"):
            return float(conversions.inv_cm_to_nm(val))
        return float(val)

    @staticmethod
    def _from_nm(val_nm: float, unit: str) -> float:
        if unit == "meV":
            return float(conversions.nm_to_meV(val_nm))
        if unit in ("cm⁻¹", "cm-1"):
            return float(conversions.nm_to_inv_cm(val_nm))
        return float(val_nm)

    def _apply_unit_formatting(self, unit: str) -> None:
        if unit == "meV":
            lo, hi, dec, sfx = 200.0, 15000.0, 2, " meV"
        elif unit in ("cm⁻¹", "cm-1"):
            lo, hi, dec, sfx = 1000.0, 100000.0, 1, " cm⁻¹"
        else:
            lo, hi, dec, sfx = 100.0, 5000.0, 1, " nm"
        for spin in (self.start_nm_spin, self.end_nm_spin):
            spin.setDecimals(dec)
            spin.setRange(lo, hi)
            spin.setSuffix(sfx)

    def _set_nm_bounds_into_spins(self, start_nm: float, end_nm: float) -> None:
        a = self._from_nm(start_nm, self._current_unit)
        b = self._from_nm(end_nm, self._current_unit)
        lo_val, hi_val = min(a, b), max(a, b)
        for spin in (self.start_nm_spin, self.end_nm_spin):
            spin.blockSignals(True)
        try:
            self.start_nm_spin.setValue(lo_val)
            self.end_nm_spin.setValue(hi_val)
        finally:
            for spin in (self.start_nm_spin, self.end_nm_spin):
                spin.blockSignals(False)

    def on_spectral_unit_changed(self, new_unit: str) -> None:
        """Convert Start/End spinboxes when the spectrometer unit changes, keeping Start <= End."""
        if not new_unit or new_unit == self._current_unit:
            return
        nm_a = self._to_nm(float(self.start_nm_spin.value()), self._current_unit)
        nm_b = self._to_nm(float(self.end_nm_spin.value()), self._current_unit)
        start_nm, end_nm = min(nm_a, nm_b), max(nm_a, nm_b)
        self._current_unit = new_unit
        self._apply_unit_formatting(new_unit)
        self._set_nm_bounds_into_spins(start_nm, end_nm)

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        self.refresh_shutter_availability()

    def refresh_shutter_availability(self) -> None:
        """Disable 'Per-Window Background (Shutter)' unless an automated shutter is connected."""
        shutter = getattr(self.hw, "shutter", None)
        shutter_connected = bool(shutter and shutter.is_connected())

        per_win_idx = self.bg_combo.findData("per_window")
        if per_win_idx < 0:
            return
        model = self.bg_combo.model()
        if isinstance(model, QStandardItemModel):
            item = model.item(per_win_idx)
            if item is not None:
                if shutter_connected:
                    item.setFlags(item.flags() | Qt.ItemFlag.ItemIsEnabled)
                    item.setToolTip("")
                else:
                    item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEnabled)
                    item.setToolTip("Requires a connected automated shutter")

        if not shutter_connected and self.bg_combo.currentData() == "per_window":
            cur_idx = self.bg_combo.findData("current")
            if cur_idx >= 0:
                self.bg_combo.setCurrentIndex(cur_idx)

    def get_config(self) -> Dict[str, Any]:
        """Return the current Wide Spectrum settings dictionary (bounds normalized to nm)."""
        raw_name = f"wide_spectrum_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
        nm_a = self._to_nm(float(self.start_nm_spin.value()), self._current_unit)
        nm_b = self._to_nm(float(self.end_nm_spin.value()), self._current_unit)
        start_nm, end_nm = min(nm_a, nm_b), max(nm_a, nm_b)
        return {
            "start_nm": start_nm,
            "end_nm": end_nm,
            "overlap_pct": float(self.overlap_spin.value()),
            "edge_trim_pct": float(self.edge_trim_spin.value()),
            "background_mode": str(self.bg_combo.currentData() or "current"),
            "filename": raw_name,
            "save_merged": self.save_merged_chk.isChecked(),
            "save_individual": self.save_individual_chk.isChecked(),
        }

    def export_state(self) -> Dict[str, Any]:
        return self.get_config()

    def import_state(self, state: Dict[str, Any]) -> None:
        if "start_nm" in state or "end_nm" in state:
            cur_cfg = self.get_config()
            s_nm = float(state.get("start_nm", cur_cfg["start_nm"]))
            e_nm = float(state.get("end_nm", cur_cfg["end_nm"]))
            self._set_nm_bounds_into_spins(min(s_nm, e_nm), max(s_nm, e_nm))
        if "overlap_pct" in state:
            self.overlap_spin.setValue(float(state["overlap_pct"]))
        if "edge_trim_pct" in state:
            self.edge_trim_spin.setValue(float(state["edge_trim_pct"]))
        if "background_mode" in state:
            idx = self.bg_combo.findData(str(state["background_mode"]))
            if idx >= 0:
                self.bg_combo.setCurrentIndex(idx)
        if "save_merged" in state:
            self.save_merged_chk.setChecked(bool(state["save_merged"]))
        if "save_individual" in state:
            self.save_individual_chk.setChecked(bool(state["save_individual"]))
        self.refresh_shutter_availability()

    def export_config(self) -> None:
        export_json_sequence(
            self,
            "Export Wide Spectrum Configuration",
            self.export_state(),
        )

    def import_config(self) -> None:
        data = import_json_sequence(self, "Import Wide Spectrum Configuration")
        if data is None:
            return
        if not isinstance(data, dict) or "start_nm" not in data or "end_nm" not in data:
            QMessageBox.warning(self, "Invalid Format", "File does not contain valid wide spectrum settings.")
            return
        self.import_state(data)
