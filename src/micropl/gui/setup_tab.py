"""
Hardware Setup Tab — allows users to configure active hardware from the UI.
Changes are saved to default.yaml and emitted via hw_config_changed signal.
"""

import logging
from typing import Any, Dict, List, Optional, cast

from ..qt import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFrame, QGridLayout, QGroupBox, QHeaderView, QHBoxLayout, QLabel,
    QLineEdit, QMessageBox, QPushButton, QScrollArea, QSizePolicy,
    QSpinBox, QTableWidget, QTableWidgetItem, QTabWidget, QVBoxLayout,
    QWidget, Qt, pyqtSignal
)
from ..hardware.manager import HardwareManager
from ..hardware.factory import list_available_drivers

logger = logging.getLogger(__name__)


_ACCESSORY_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Power Meter": {
        "prefix": "pm",
        "name_prefix": "Power Meter",
        "drivers": ["pm100"],
        "defaults": {
            "driver": "pm100",
            "enabled": True,
            "port": "",
            "wavelength": 750,
            "range": "auto",
            "beam_diameter": 3.0,
        },
    },
    "Rotation Stage": {
        "prefix": "rot",
        "name_prefix": "Rotation Stage",
        "drivers": ["kdc101"],
        "scales": ["PRM1-Z8"],
        "defaults": {
            "driver": "kdc101",
            "enabled": True,
            "serial_number": "",
            "scale": "PRM1-Z8",
            "velocity": 25.0,
            "acceleration": 25.0,
            "zero_offset": 0.0,
            "kinesis_path": r"C:\Program Files\Thorlabs\Kinesis",
        },
    },
    "Translation Stage": {
        "prefix": "trans",
        "name_prefix": "Translation Stage",
        "drivers": ["kdc101"],
        "scales": ["MTS50-Z8"],
        "defaults": {
            "driver": "kdc101",
            "enabled": True,
            "serial_number": "",
            "scale": "MTS50-Z8",
            "velocity": 10.0,
            "acceleration": 10.0,
            "zero_offset": 0.0,
            "physical_limit": 50.0,
            "kinesis_path": r"C:\Program Files\Thorlabs\Kinesis",
        },
    },
}


class AddAccessoryDialog(QDialog):
    """Modal dialog to configure and add a new accessory."""

    def __init__(self, existing_ids: set[str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Accessory")
        self.setMinimumWidth(420)
        self._existing_ids = existing_ids
        self._id_manually_edited = False
        self._name_manually_edited = False
        self._syncing = False

        layout = QVBoxLayout(self)

        # Common fields
        common_layout = QGridLayout()
        common_layout.setColumnStretch(1, 1)

        common_layout.addWidget(QLabel("Type:"), 0, 0)
        self.type_combo = QComboBox()
        self.type_combo.addItems(list(_ACCESSORY_TEMPLATES.keys()))
        common_layout.addWidget(self.type_combo, 0, 1)

        common_layout.addWidget(QLabel("ID:"), 1, 0)
        self.id_edit = QLineEdit()
        common_layout.addWidget(self.id_edit, 1, 1)

        common_layout.addWidget(QLabel("Name:"), 2, 0)
        self.name_edit = QLineEdit()
        common_layout.addWidget(self.name_edit, 2, 1)

        common_layout.addWidget(QLabel("Driver:"), 3, 0)
        self.driver_combo = QComboBox()
        self._available_drivers = [
            d for d in list_available_drivers() if d not in ["andor_camera", "horiba_serial", "horiba_usb"]
        ]
        common_layout.addWidget(self.driver_combo, 3, 1)

        self.serial_label = QLabel("Serial Number:")
        self.serial_edit = QLineEdit()
        self.serial_edit.setPlaceholderText("e.g. 27255365")
        common_layout.addWidget(self.serial_label, 4, 0)
        common_layout.addWidget(self.serial_edit, 4, 1)

        layout.addLayout(common_layout)

        # Power Meter settings
        self.pm_group = QGroupBox("Power Meter Settings")
        pm_layout = QGridLayout(self.pm_group)
        pm_layout.setColumnStretch(1, 1)

        pm_layout.addWidget(QLabel("VISA Port:"), 0, 0)
        self.port_edit = QLineEdit()
        self.port_edit.setPlaceholderText("e.g. USB0::0x1313::0x8078::P0034978::INSTR")
        pm_layout.addWidget(self.port_edit, 0, 1)

        pm_layout.addWidget(QLabel("Wavelength:"), 1, 0)
        self.wavelength_spin = QSpinBox()
        self.wavelength_spin.setRange(200, 2000)
        self.wavelength_spin.setSuffix(" nm")
        pm_layout.addWidget(self.wavelength_spin, 1, 1)

        pm_layout.addWidget(QLabel("Beam Diameter:"), 2, 0)
        self.beam_diam_spin = QDoubleSpinBox()
        self.beam_diam_spin.setRange(0.1, 50.0)
        self.beam_diam_spin.setDecimals(2)
        self.beam_diam_spin.setSuffix(" mm")
        pm_layout.addWidget(self.beam_diam_spin, 2, 1)

        layout.addWidget(self.pm_group)

        # Stage settings (Rotation / Translation)
        self.stage_group = QGroupBox("Stage Settings")
        stage_layout = QGridLayout(self.stage_group)
        stage_layout.setColumnStretch(1, 1)

        stage_layout.addWidget(QLabel("Scale / Model:"), 0, 0)
        self.scale_combo = QComboBox()
        stage_layout.addWidget(self.scale_combo, 0, 1)

        stage_layout.addWidget(QLabel("Velocity:"), 1, 0)
        self.velocity_spin = QDoubleSpinBox()
        self.velocity_spin.setRange(0.01, 500.0)
        self.velocity_spin.setDecimals(2)
        stage_layout.addWidget(self.velocity_spin, 1, 1)

        stage_layout.addWidget(QLabel("Acceleration:"), 2, 0)
        self.accel_spin = QDoubleSpinBox()
        self.accel_spin.setRange(0.01, 500.0)
        self.accel_spin.setDecimals(2)
        stage_layout.addWidget(self.accel_spin, 2, 1)

        stage_layout.addWidget(QLabel("Zero Offset:"), 3, 0)
        self.zero_offset_spin = QDoubleSpinBox()
        self.zero_offset_spin.setRange(-360.0, 360.0)
        self.zero_offset_spin.setDecimals(3)
        stage_layout.addWidget(self.zero_offset_spin, 3, 1)

        self.physical_limit_label = QLabel("Physical Limit:")
        self.physical_limit_spin = QDoubleSpinBox()
        self.physical_limit_spin.setRange(0.0, 500.0)
        self.physical_limit_spin.setDecimals(2)
        self.physical_limit_spin.setSuffix(" mm")
        stage_layout.addWidget(self.physical_limit_label, 4, 0)
        stage_layout.addWidget(self.physical_limit_spin, 4, 1)

        stage_layout.addWidget(QLabel("Kinesis Path:"), 5, 0)
        self.kinesis_path_edit = QLineEdit()
        stage_layout.addWidget(self.kinesis_path_edit, 5, 1)

        layout.addWidget(self.stage_group)

        # OK / Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.id_edit.textEdited.connect(self._on_id_edited)
        self.name_edit.textEdited.connect(self._on_name_edited)
        self.type_combo.currentTextChanged.connect(self._on_type_changed)

        self._on_type_changed(self.type_combo.currentText())

    def _on_id_edited(self, _text: str) -> None:
        if not self._syncing:
            self._id_manually_edited = True

    def _on_name_edited(self, _text: str) -> None:
        if not self._syncing:
            self._name_manually_edited = True

    def _next_index(self, prefix: str) -> int:
        n = 1
        while f"{prefix}_{n}" in self._existing_ids:
            n += 1
        return n

    def _on_type_changed(self, kind: str) -> None:
        tpl = _ACCESSORY_TEMPLATES.get(kind, _ACCESSORY_TEMPLATES["Power Meter"])
        defaults = tpl["defaults"]
        prefix = tpl["prefix"]
        n = self._next_index(prefix)

        self._syncing = True
        try:
            if not self._id_manually_edited:
                self.id_edit.setText(f"{prefix}_{n}")
            if not self._name_manually_edited:
                self.name_edit.setText(f"{tpl['name_prefix']} {n}")
        finally:
            self._syncing = False

        allowed_drivers = [d for d in tpl.get("drivers", []) if d in self._available_drivers] or list(
            tpl.get("drivers", [])
        )
        self.driver_combo.clear()
        self.driver_combo.addItems(allowed_drivers)
        idx = self.driver_combo.findText(defaults["driver"])
        if idx >= 0:
            self.driver_combo.setCurrentIndex(idx)

        is_pm = kind == "Power Meter"
        is_trans = kind == "Translation Stage"

        self.serial_label.setVisible(not is_pm)
        self.serial_edit.setVisible(not is_pm)
        self.pm_group.setVisible(is_pm)
        self.stage_group.setVisible(not is_pm)
        self.physical_limit_label.setVisible(is_trans)
        self.physical_limit_spin.setVisible(is_trans)

        if is_pm:
            self.port_edit.setText(str(defaults.get("port", "")))
            self.wavelength_spin.setValue(int(defaults.get("wavelength", 750)))
            self.beam_diam_spin.setValue(float(defaults.get("beam_diameter", 3.0)))
        else:
            pos_unit = " mm" if is_trans else " °"
            self.velocity_spin.setSuffix(f"{pos_unit}/s")
            self.accel_spin.setSuffix(f"{pos_unit}/s²")
            self.zero_offset_spin.setSuffix(pos_unit)

            self.serial_edit.setText(str(defaults.get("serial_number", "")))
            self.scale_combo.clear()
            self.scale_combo.addItems(list(tpl.get("scales", [])))
            s_idx = self.scale_combo.findText(str(defaults.get("scale", "")))
            if s_idx >= 0:
                self.scale_combo.setCurrentIndex(s_idx)
            self.velocity_spin.setValue(float(defaults.get("velocity", 25.0)))
            self.accel_spin.setValue(float(defaults.get("acceleration", 25.0)))
            self.zero_offset_spin.setValue(float(defaults.get("zero_offset", 0.0)))
            self.kinesis_path_edit.setText(str(defaults.get("kinesis_path", "")))
            if is_trans:
                self.physical_limit_spin.setValue(float(defaults.get("physical_limit", 50.0)))

        self.adjustSize()

    def _on_accept(self) -> None:
        acc_id = self.id_edit.text().strip()
        if not acc_id:
            QMessageBox.warning(self, "Invalid ID", "Accessory ID cannot be empty.")
            return
        if acc_id in self._existing_ids:
            QMessageBox.warning(self, "Duplicate ID", f"Accessory ID '{acc_id}' already exists.")
            return
        self.accept()

    def get_config(self) -> Dict[str, Any]:
        kind = self.type_combo.currentText()
        cfg: Dict[str, Any] = {
            "id": self.id_edit.text().strip(),
            "name": self.name_edit.text().strip() or self.id_edit.text().strip(),
            "driver": self.driver_combo.currentText(),
            "enabled": True,
        }
        if kind == "Power Meter":
            port = self.port_edit.text().strip()
            if port:
                cfg["port"] = port
            cfg["wavelength"] = self.wavelength_spin.value()
            cfg["range"] = "auto"
            cfg["beam_diameter"] = self.beam_diam_spin.value()
        else:
            serial = self.serial_edit.text().strip()
            if serial:
                cfg["serial_number"] = serial
            cfg["scale"] = self.scale_combo.currentText()
            cfg["velocity"] = self.velocity_spin.value()
            cfg["acceleration"] = self.accel_spin.value()
            cfg["zero_offset"] = self.zero_offset_spin.value()
            kinesis_path = self.kinesis_path_edit.text().strip()
            if kinesis_path:
                cfg["kinesis_path"] = kinesis_path
            if kind == "Translation Stage":
                cfg["physical_limit"] = self.physical_limit_spin.value()
        return cfg


_CAMERA_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Luc285_MONO": {
        "driver": "andor_camera",
        "role": "visualisation",
        "detector_size": [1004, 1002],
        "exposure_time": 0.1,
        "temperature": -20,
        "fan_mode": "full",
    },
    "DU420_BR,DD": {
        "driver": "andor_camera",
        "role": "spectroscopy",
        "detector_size": [1024, 256],
        "exposure_time": 0.3,
        "temperature": -70,
        "fan_mode": "full",
    },
    "DU491_17": {
        "driver": "andor_camera",
        "role": "spectroscopy",
        "detector_size": [1024, 1],
        "exposure_time": 0.3,
        "temperature": -70,
        "fan_mode": "full",
    },
    "DU490_17": {
        "driver": "andor_camera",
        "role": "spectroscopy",
        "detector_size": [512, 1],
        "exposure_time": 0.3,
        "temperature": -70,
        "fan_mode": "full",
    },
}


class AddCameraDialog(QDialog):
    """Modal dialog to configure and add a new camera."""

    def __init__(
        self,
        existing_ids: set[str],
        existing_indices: Optional[set[int]] = None,
        next_index: Optional[int] = None,
        parent: Optional[QWidget] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Camera")
        self.setMinimumWidth(420)
        self._existing_ids = existing_ids
        self._existing_indices = existing_indices or set()
        self._role_manually_edited = False
        self._syncing = False

        n = 0
        while f"camera_{n}" in existing_ids:
            n += 1

        if next_index is None:
            next_index = 0
            while next_index in self._existing_indices and next_index < 8:
                next_index += 1

        layout = QVBoxLayout(self)

        # Common fields
        common_layout = QGridLayout()
        common_layout.setColumnStretch(1, 1)

        common_layout.addWidget(QLabel("Model:"), 0, 0)
        self.model_combo = QComboBox()
        self.model_combo.addItems(list(_CAMERA_TEMPLATES.keys()))
        common_layout.addWidget(self.model_combo, 0, 1)

        common_layout.addWidget(QLabel("ID:"), 1, 0)
        self.id_edit = QLineEdit(f"camera_{n}")
        common_layout.addWidget(self.id_edit, 1, 1)

        common_layout.addWidget(QLabel("Name:"), 2, 0)
        self.name_edit = QLineEdit(f"Camera {n}")
        common_layout.addWidget(self.name_edit, 2, 1)

        common_layout.addWidget(QLabel("Driver:"), 3, 0)
        self.driver_combo = QComboBox()
        self.driver_combo.addItems(["andor_camera"])
        common_layout.addWidget(self.driver_combo, 3, 1)

        common_layout.addWidget(QLabel("Role:"), 4, 0)
        self.role_combo = QComboBox()
        self.role_combo.addItems(["spectroscopy", "visualisation"])
        common_layout.addWidget(self.role_combo, 4, 1)

        common_layout.addWidget(QLabel("Serial Number:"), 5, 0)
        self.serial_edit = QLineEdit()
        self.serial_edit.setPlaceholderText("e.g. 20198")
        common_layout.addWidget(self.serial_edit, 5, 1)

        common_layout.addWidget(QLabel("Camera Index:"), 6, 0)
        self.index_spin = QSpinBox()
        self.index_spin.setRange(0, 8)
        self.index_spin.setValue(min(max(next_index, 0), 8))
        common_layout.addWidget(self.index_spin, 6, 1)

        layout.addLayout(common_layout)

        # Camera settings
        settings_group = QGroupBox("Camera Settings")
        settings_layout = QGridLayout(settings_group)
        settings_layout.setColumnStretch(1, 1)

        settings_layout.addWidget(QLabel("Temperature:"), 0, 0)
        self.temp_spin = QSpinBox()
        self.temp_spin.setRange(-100, 50)
        self.temp_spin.setSuffix(" °C")
        settings_layout.addWidget(self.temp_spin, 0, 1)

        settings_layout.addWidget(QLabel("Exposure Time:"), 1, 0)
        self.exposure_spin = QDoubleSpinBox()
        self.exposure_spin.setRange(0.001, 3600.0)
        self.exposure_spin.setDecimals(3)
        self.exposure_spin.setSuffix(" s")
        settings_layout.addWidget(self.exposure_spin, 1, 1)

        settings_layout.addWidget(QLabel("Fan Mode:"), 2, 0)
        self.fan_combo = QComboBox()
        self.fan_combo.addItems(["full", "low", "off"])
        settings_layout.addWidget(self.fan_combo, 2, 1)

        settings_layout.addWidget(QLabel("Detector Size:"), 3, 0)
        det_row = QHBoxLayout()
        det_row.setSpacing(6)
        self.det_w_spin = QSpinBox()
        self.det_w_spin.setRange(1, 8192)
        self.det_w_spin.setSuffix(" px")
        self.det_w_spin.setFixedWidth(90)
        det_row.addWidget(self.det_w_spin)
        det_row.addWidget(QLabel("x"))
        self.det_h_spin = QSpinBox()
        self.det_h_spin.setRange(1, 8192)
        self.det_h_spin.setSuffix(" px")
        self.det_h_spin.setFixedWidth(90)
        det_row.addWidget(self.det_h_spin)
        det_row.addStretch()
        settings_layout.addLayout(det_row, 3, 1)

        layout.addWidget(settings_group)

        # OK / Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.role_combo.currentIndexChanged.connect(self._on_role_changed)
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        self._on_model_changed(self.model_combo.currentText())

    def _on_role_changed(self, _idx: int) -> None:
        if not self._syncing:
            self._role_manually_edited = True

    def _on_model_changed(self, model: str) -> None:
        tpl = _CAMERA_TEMPLATES.get(model, _CAMERA_TEMPLATES["Luc285_MONO"])
        self._syncing = True
        try:
            if not self._role_manually_edited:
                r_idx = self.role_combo.findText(str(tpl["role"]))
                if r_idx >= 0:
                    self.role_combo.setCurrentIndex(r_idx)
        finally:
            self._syncing = False

        self.temp_spin.setValue(int(tpl["temperature"]))
        self.exposure_spin.setValue(float(tpl["exposure_time"]))
        f_idx = self.fan_combo.findText(str(tpl["fan_mode"]))
        if f_idx >= 0:
            self.fan_combo.setCurrentIndex(f_idx)
        det_w, det_h = tpl["detector_size"]
        self.det_w_spin.setValue(int(det_w))
        self.det_h_spin.setValue(int(det_h))

    def _on_accept(self) -> None:
        cam_id = self.id_edit.text().strip()
        if not cam_id:
            QMessageBox.warning(self, "Invalid ID", "Camera ID cannot be empty.")
            return
        if cam_id in self._existing_ids:
            QMessageBox.warning(self, "Duplicate ID", f"Camera ID '{cam_id}' already exists.")
            return
        cam_idx = self.index_spin.value()
        if cam_idx in self._existing_indices:
            QMessageBox.warning(
                self,
                "Duplicate Camera Index",
                f"Camera index {cam_idx} is already assigned to another camera.",
            )
            return
        self.accept()

    def get_config(self) -> Dict[str, Any]:
        serial_text = self.serial_edit.text().strip()
        serial_val: Optional[Any] = None
        if serial_text.isdigit():
            serial_val = int(serial_text)
        elif serial_text:
            serial_val = serial_text

        cfg: Dict[str, Any] = {
            "id": self.id_edit.text().strip(),
            "name": self.name_edit.text().strip() or self.id_edit.text().strip(),
            "model": self.model_combo.currentText(),
            "driver": self.driver_combo.currentText(),
            "role": self.role_combo.currentText(),
            "camera_index": self.index_spin.value(),
            "enabled": True,
            "detector_size": [self.det_w_spin.value(), self.det_h_spin.value()],
            "exposure_time": self.exposure_spin.value(),
            "temperature": self.temp_spin.value(),
            "fan_mode": self.fan_combo.currentText(),
        }
        if serial_val is not None:
            cfg["serial_number"] = serial_val
        return cfg


_MONOCHROMATOR_TEMPLATES: Dict[str, Dict[str, Any]] = {
    "Horiba iHR320": {
        "driver": "horiba_usb",
        "grating_type": "turret",
        "unique_id": "Mono1",
        "grating_idx": 1,
        "center_wavelength": 920.0,
        "slit_width": 100,
        "gratings": [1200, 600, 600],
        "grating_blazes": [630, 1000, 400],
        "slit_steps_per_um": 0.5,
        "calibration": {
            "focal_length_mm": 318.7,
            "deviation_deg": 21.26,
            "sensor_tilt_deg": -5.5,
            "pixel_stride_um": -26.0,
        },
    },
    "Horiba FHR640": {
        "driver": "horiba_serial",
        "grating_type": "manual",
        "port": "COM1",
        "grating_idx": 1,
        "center_wavelength": 900.0,
        "slit_width": 50,
        "gratings": [600, 1200, 1800],
        "grating_blazes": [750, None, 500],
        "slit_steps_per_um": 0.5,
        "calibration": {
            "focal_length_mm": 639.23,
            "deviation_deg": 18.23,
            "sensor_tilt_deg": 0.0,
            "pixel_stride_um": -26.0,
        },
    },
}


class AddMonochromatorDialog(QDialog):
    """Modal dialog to configure and add a new monochromator."""

    def __init__(self, existing_ids: set[str], parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Add Monochromator")
        self.setMinimumWidth(440)
        self._existing_ids = existing_ids
        self._name_manually_edited = False
        self._syncing = False

        n = 0
        while f"mono_{n}" in existing_ids:
            n += 1

        layout = QVBoxLayout(self)

        # Common fields
        common_layout = QGridLayout()
        common_layout.setColumnStretch(1, 1)

        common_layout.addWidget(QLabel("Model:"), 0, 0)
        self.model_combo = QComboBox()
        self.model_combo.addItems(list(_MONOCHROMATOR_TEMPLATES.keys()))
        common_layout.addWidget(self.model_combo, 0, 1)

        common_layout.addWidget(QLabel("ID:"), 1, 0)
        self.id_edit = QLineEdit(f"mono_{n}")
        common_layout.addWidget(self.id_edit, 1, 1)

        common_layout.addWidget(QLabel("Name:"), 2, 0)
        self.name_edit = QLineEdit(f"Spectrometer {n}")
        common_layout.addWidget(self.name_edit, 2, 1)

        common_layout.addWidget(QLabel("Driver:"), 3, 0)
        self.driver_combo = QComboBox()
        common_layout.addWidget(self.driver_combo, 3, 1)

        common_layout.addWidget(QLabel("Grating Type:"), 4, 0)
        self.grating_type_combo = QComboBox()
        self.grating_type_combo.addItems(["turret", "manual"])
        common_layout.addWidget(self.grating_type_combo, 4, 1)

        self.port_label = QLabel("COM Port:")
        self.port_edit = QLineEdit()
        self.port_edit.setPlaceholderText("e.g. COM1")
        common_layout.addWidget(self.port_label, 5, 0)
        common_layout.addWidget(self.port_edit, 5, 1)

        self.unique_id_label = QLabel("USB Unique ID:")
        self.unique_id_edit = QLineEdit()
        self.unique_id_edit.setPlaceholderText("e.g. Mono1")
        common_layout.addWidget(self.unique_id_label, 6, 0)
        common_layout.addWidget(self.unique_id_edit, 6, 1)

        layout.addLayout(common_layout)

        # Spectrometer settings
        settings_group = QGroupBox("Spectrometer Settings")
        settings_layout = QGridLayout(settings_group)
        settings_layout.setColumnStretch(1, 1)

        settings_layout.addWidget(QLabel("Default Grating Index:"), 0, 0)
        self.grating_idx_spin = QSpinBox()
        self.grating_idx_spin.setRange(0, 5)
        settings_layout.addWidget(self.grating_idx_spin, 0, 1)

        settings_layout.addWidget(QLabel("Center Wavelength:"), 1, 0)
        self.center_wl_spin = QDoubleSpinBox()
        self.center_wl_spin.setRange(0.0, 5000.0)
        self.center_wl_spin.setDecimals(1)
        self.center_wl_spin.setSuffix(" nm")
        settings_layout.addWidget(self.center_wl_spin, 1, 1)

        settings_layout.addWidget(QLabel("Slit Width:"), 2, 0)
        self.slit_spin = QSpinBox()
        self.slit_spin.setRange(0, 2000)
        self.slit_spin.setSuffix(" µm")
        settings_layout.addWidget(self.slit_spin, 2, 1)

        settings_layout.addWidget(QLabel("Slit Steps / µm:"), 3, 0)
        self.slit_steps_spin = QDoubleSpinBox()
        self.slit_steps_spin.setRange(0.01, 100.0)
        self.slit_steps_spin.setDecimals(3)
        self.slit_steps_spin.setSuffix(" steps/µm")
        settings_layout.addWidget(self.slit_steps_spin, 3, 1)

        layout.addWidget(settings_group)

        # Gratings table
        gratings_group = QGroupBox("Gratings")
        gratings_layout = QVBoxLayout(gratings_group)

        gr_toolbar = QHBoxLayout()
        self.grating_add_btn = QPushButton("+")
        self.grating_add_btn.setFixedWidth(28)
        self.grating_add_btn.setToolTip("Add grating")
        self.grating_add_btn.clicked.connect(lambda: self._add_grating_row(600, None))
        gr_toolbar.addWidget(self.grating_add_btn)

        self.grating_remove_btn = QPushButton("-")
        self.grating_remove_btn.setFixedWidth(28)
        self.grating_remove_btn.setToolTip("Remove selected grating")
        self.grating_remove_btn.clicked.connect(self._remove_selected_grating_row)
        gr_toolbar.addWidget(self.grating_remove_btn)
        gr_toolbar.addStretch()
        gratings_layout.addLayout(gr_toolbar)

        self.gratings_table = QTableWidget(0, 2)
        self.gratings_table.setHorizontalHeaderLabels(["Density (l/mm)", "Blaze (nm)"])
        gr_header = self.gratings_table.horizontalHeader()
        if gr_header is not None:
            gr_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
            gr_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.gratings_table.setFixedHeight(130)
        self.gratings_table.setSelectionBehavior(QHeaderView.SelectionBehavior.SelectRows)
        gratings_layout.addWidget(self.gratings_table)

        layout.addWidget(gratings_group)

        # OK / Cancel buttons
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.name_edit.textEdited.connect(self._on_name_edited)
        self.model_combo.currentTextChanged.connect(self._on_model_changed)
        self._on_model_changed(self.model_combo.currentText())

    def _on_name_edited(self, _text: str) -> None:
        if not self._syncing:
            self._name_manually_edited = True

    def _on_model_changed(self, model: str) -> None:
        tpl = _MONOCHROMATOR_TEMPLATES.get(model, _MONOCHROMATOR_TEMPLATES["Horiba iHR320"])
        driver = str(tpl["driver"])

        self.driver_combo.clear()
        self.driver_combo.addItems([driver])

        g_idx = self.grating_type_combo.findText(str(tpl["grating_type"]))
        if g_idx >= 0:
            self.grating_type_combo.setCurrentIndex(g_idx)

        is_usb = driver == "horiba_usb"
        self.port_label.setVisible(not is_usb)
        self.port_edit.setVisible(not is_usb)
        self.unique_id_label.setVisible(is_usb)
        self.unique_id_edit.setVisible(is_usb)

        if is_usb:
            self.unique_id_edit.setText(str(tpl.get("unique_id", "Mono1")))
        else:
            self.port_edit.setText(str(tpl.get("port", "COM1")))

        self.grating_idx_spin.setValue(int(tpl.get("grating_idx", 1)))
        self.center_wl_spin.setValue(float(tpl.get("center_wavelength", 900.0)))
        self.slit_spin.setValue(int(tpl.get("slit_width", 50)))
        self.slit_steps_spin.setValue(float(tpl.get("slit_steps_per_um", 0.5)))

        self.gratings_table.setRowCount(0)
        gratings = list(tpl.get("gratings", []))
        blazes = list(tpl.get("grating_blazes", []))
        for i, density in enumerate(gratings):
            blaze = blazes[i] if i < len(blazes) else None
            self._add_grating_row(int(density), blaze)

        self.adjustSize()

    def _add_grating_row(self, density: int = 600, blaze: Optional[int] = None) -> None:
        row = self.gratings_table.rowCount()
        self.gratings_table.insertRow(row)

        density_spin = QSpinBox()
        density_spin.setRange(100, 3600)
        density_spin.setSingleStep(100)
        density_spin.setSuffix(" l/mm")
        density_spin.setValue(density)
        self.gratings_table.setCellWidget(row, 0, density_spin)

        blaze_spin = QSpinBox()
        blaze_spin.setRange(0, 5000)
        blaze_spin.setSingleStep(50)
        blaze_spin.setSpecialValueText("None")
        blaze_spin.setSuffix(" nm")
        blaze_spin.setValue(0 if blaze is None else blaze)
        self.gratings_table.setCellWidget(row, 1, blaze_spin)

        self.grating_idx_spin.setMaximum(max(0, self.gratings_table.rowCount() - 1))

    def _remove_selected_grating_row(self) -> None:
        rows = sorted({idx.row() for idx in self.gratings_table.selectedIndexes()}, reverse=True)
        for r in rows:
            self.gratings_table.removeRow(r)
        self.grating_idx_spin.setMaximum(max(0, self.gratings_table.rowCount() - 1))

    def _collect_gratings_and_blazes(self) -> tuple[List[int], List[Optional[int]]]:
        gratings: List[int] = []
        blazes: List[Optional[int]] = []
        for r in range(self.gratings_table.rowCount()):
            d_spin = cast(Optional[QSpinBox], self.gratings_table.cellWidget(r, 0))
            b_spin = cast(Optional[QSpinBox], self.gratings_table.cellWidget(r, 1))
            if d_spin is not None:
                gratings.append(d_spin.value())
                b_val = b_spin.value() if b_spin is not None else 0
                blazes.append(None if b_val == 0 else b_val)
        return gratings, blazes

    def _on_accept(self) -> None:
        mono_id = self.id_edit.text().strip()
        if not mono_id:
            QMessageBox.warning(self, "Invalid ID", "Monochromator ID cannot be empty.")
            return
        if mono_id in self._existing_ids:
            QMessageBox.warning(self, "Duplicate ID", f"Monochromator ID '{mono_id}' already exists.")
            return
        if self.gratings_table.rowCount() == 0:
            QMessageBox.warning(self, "No Gratings", "Please add at least one grating.")
            return
        self.accept()

    def get_config(self) -> Dict[str, Any]:
        model = self.model_combo.currentText()
        tpl = _MONOCHROMATOR_TEMPLATES.get(model, _MONOCHROMATOR_TEMPLATES["Horiba iHR320"])
        driver = self.driver_combo.currentText()
        gratings, blazes = self._collect_gratings_and_blazes()

        cfg: Dict[str, Any] = {
            "id": self.id_edit.text().strip(),
            "name": self.name_edit.text().strip() or self.id_edit.text().strip(),
            "driver": driver,
            "grating_type": self.grating_type_combo.currentText(),
            "enabled": False,
            "grating_idx": self.grating_idx_spin.value(),
            "center_wavelength": self.center_wl_spin.value(),
            "slit_width": self.slit_spin.value(),
            "gratings": gratings,
            "grating_blazes": blazes,
            "slit_steps_per_um": self.slit_steps_spin.value(),
            "calibration": dict(tpl.get("calibration", {})),
        }
        if driver == "horiba_usb":
            uid = self.unique_id_edit.text().strip()
            if uid:
                cfg["unique_id"] = uid
        else:
            port = self.port_edit.text().strip()
            if port:
                cfg["port"] = port
        return cfg


class SetupTab(QWidget):
    """
    Hardware Setup Tab.

    Displays three sections (Cameras, Monochromator, Accessories) plus a panel
    order list. The Apply button persists changes to default.yaml and emits
    hw_config_changed so the rest of the UI can rebuild accordingly.
    """
    hw_config_changed = pyqtSignal()

    def __init__(self, hw: HardwareManager, parent=None):
        super().__init__(parent)
        self.hw = hw
        self._init_ui()
        self._populate_from_config()

    # -----------------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------------

    def _init_ui(self):
        root = QVBoxLayout(self)
        root.setSpacing(10)
        root.setContentsMargins(5, 5, 5, 5)

        title = QLabel("Hardware Setup")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #e0e0e0;")
        root.addWidget(title)

        subtitle = QLabel(
            "Configure which hardware is available in this session. "
            "Click <b>Apply</b> to save changes and reload the interface."
        )
        subtitle.setWordWrap(True)
        subtitle.setStyleSheet("color: #aaa; margin-bottom: 6px;")
        root.addWidget(subtitle)

        # --- scroll area so it works on small screens ---
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setSpacing(10)
        inner_layout.setContentsMargins(0, 0, 0, 0)
        scroll.setWidget(inner)
        root.addWidget(scroll, stretch=1)

        # Preset selection panel at the top of scrollable area
        inner_layout.addWidget(self._build_presets_section())

        # QTabWidget for spacious and well-aligned layout
        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_cameras_section(), "Cameras")
        self.tabs.addTab(self._build_monochromator_section(), "Monochromators")
        self.tabs.addTab(self._build_accessories_section(), "Accessories")
        inner_layout.addWidget(self.tabs)
        
        inner_layout.addStretch()

        # --- Apply button ---
        apply_row = QHBoxLayout()
        apply_row.addStretch()
        self.apply_btn = QPushButton("Apply")
        self.apply_btn.setFixedWidth(120)
        self.apply_btn.setStyleSheet(
            "QPushButton { background-color: #2196F3; color: white; font-weight: bold; "
            "border-radius: 6px; padding: 8px 18px; font-size: 13px; }"
            "QPushButton:hover { background-color: #1976D2; }"
        )
        self.apply_btn.clicked.connect(self._on_apply)
        apply_row.addWidget(self.apply_btn)
        root.addLayout(apply_row)

    # -- Cameras -------------------------------------------------------------

    def _build_cameras_section(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(5, 5, 5, 5)

        box = QGroupBox("Cameras")
        box.setStyleSheet("QGroupBox { font-weight: bold; font-size: 13px; } QWidget { font-weight: normal; }")
        box_layout = QVBoxLayout(box)

        # Toolbar: Add (+) / Remove (-)
        cam_toolbar = QHBoxLayout()
        self.cam_add_btn = QPushButton("+")
        self.cam_add_btn.setFixedWidth(30)
        self.cam_add_btn.setToolTip("Add a new camera")
        self.cam_add_btn.clicked.connect(self._on_add_camera)
        cam_toolbar.addWidget(self.cam_add_btn)

        self.cam_remove_btn = QPushButton("-")
        self.cam_remove_btn.setFixedWidth(30)
        self.cam_remove_btn.setToolTip("Remove selected camera row(s)")
        self.cam_remove_btn.clicked.connect(self._on_remove_camera)
        cam_toolbar.addWidget(self.cam_remove_btn)
        cam_toolbar.addStretch()
        box_layout.addLayout(cam_toolbar)

        # Table: enabled | name | model | driver | serial_number | index | temperature | role
        self.cameras_table = QTableWidget(0, 8)
        self.cameras_table.setHorizontalHeaderLabels(
            ["Enabled", "Name", "Model", "Driver", "Serial Number", "Camera Index", "Temperature (°C)", "Role"]
        )
        
        header = self.cameras_table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(6, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
            
        v_header = self.cameras_table.verticalHeader()
        if v_header is not None:
            v_header.setVisible(False)
        self.cameras_table.setAlternatingRowColors(True)
        box_layout.addWidget(self.cameras_table)
        
        layout.addWidget(box)
        return container

    # -- Monochromator ------------------------------------------------------    
    def _build_monochromator_section(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(5, 5, 5, 5)

        box = QGroupBox("Monochromators")
        box.setStyleSheet("QGroupBox { font-weight: bold; font-size: 13px; } QWidget { font-weight: normal; }")
        box_layout = QVBoxLayout(box)

        # Toolbar: Add (+) / Remove (-)
        mono_toolbar = QHBoxLayout()
        self.mono_add_btn = QPushButton("+")
        self.mono_add_btn.setFixedWidth(30)
        self.mono_add_btn.setToolTip("Add a new monochromator")
        self.mono_add_btn.clicked.connect(self._on_add_monochromator)
        mono_toolbar.addWidget(self.mono_add_btn)

        self.mono_remove_btn = QPushButton("-")
        self.mono_remove_btn.setFixedWidth(30)
        self.mono_remove_btn.setToolTip("Remove selected monochromator row(s)")
        self.mono_remove_btn.clicked.connect(self._on_remove_monochromator)
        mono_toolbar.addWidget(self.mono_remove_btn)
        mono_toolbar.addStretch()
        box_layout.addLayout(mono_toolbar)

        # Table: enabled | name | driver | grating_idx
        self.mono_table = QTableWidget(0, 4)
        self.mono_table.setHorizontalHeaderLabels(
            ["Enabled", "Name", "Driver", "Default Grating Index"]
        )
        
        header = self.mono_table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            
        v_header = self.mono_table.verticalHeader()
        if v_header is not None:
            v_header.setVisible(False)
        self.mono_table.setAlternatingRowColors(True)
        self.mono_table.setSelectionBehavior(QHeaderView.SelectionBehavior.SelectRows)
        box_layout.addWidget(self.mono_table)
        
        layout.addWidget(box)
        return container

    # -- Accessories ---------------------------------------------------------

    def _build_accessories_section(self) -> QWidget:
        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(5, 5, 5, 5)
        layout.setSpacing(10)

        box = QGroupBox("Accessories")
        box.setStyleSheet("QGroupBox { font-weight: bold; font-size: 13px; } QWidget { font-weight: normal; }")
        box_layout = QVBoxLayout(box)

        # Toolbar: Add (+) / Remove (-)
        acc_toolbar = QHBoxLayout()
        self.acc_add_btn = QPushButton("+")
        self.acc_add_btn.setFixedWidth(30)
        self.acc_add_btn.setToolTip("Add a new accessory")
        self.acc_add_btn.clicked.connect(self._on_add_accessory)
        acc_toolbar.addWidget(self.acc_add_btn)

        self.acc_remove_btn = QPushButton("-")
        self.acc_remove_btn.setFixedWidth(30)
        self.acc_remove_btn.setToolTip("Remove selected accessory row(s)")
        self.acc_remove_btn.clicked.connect(self._on_remove_accessory)
        acc_toolbar.addWidget(self.acc_remove_btn)
        acc_toolbar.addStretch()
        box_layout.addLayout(acc_toolbar)

        # Table: enabled | name | driver | id | serial_number
        self.acc_table = QTableWidget(0, 5)
        self.acc_table.setHorizontalHeaderLabels(
            ["Enabled", "Name", "Driver", "ID", "Serial Number"]
        )
        self.acc_table.itemChanged.connect(self._on_accessory_item_changed)
        
        header = self.acc_table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
            
        v_header = self.acc_table.verticalHeader()
        if v_header is not None:
            v_header.setVisible(False)
        self.acc_table.setAlternatingRowColors(True)
        self.acc_table.setSelectionBehavior(QHeaderView.SelectionBehavior.SelectRows)
        box_layout.addWidget(self.acc_table)
        layout.addWidget(box)

        # Laser Shutter Linkage Card Panel
        shutter_box = QGroupBox("Laser Shutter Linkage")
        shutter_box.setStyleSheet("QGroupBox { font-weight: bold; font-size: 13px; } QWidget { font-weight: normal; }")
        shutter_layout = QGridLayout(shutter_box)
        shutter_layout.setContentsMargins(10, 10, 10, 10)
        shutter_layout.setHorizontalSpacing(10)
        shutter_layout.setVerticalSpacing(8)

        # Column 0-3: Combo + Spinbox
        shutter_layout.addWidget(QLabel("Linked Device:"), 0, 0)
        self.shutter_combo = QComboBox()
        self.shutter_combo.setFixedWidth(200)
        shutter_layout.addWidget(self.shutter_combo, 0, 1)

        shutter_layout.addWidget(QLabel("Output Channel:"), 0, 2)
        self.shutter_channel_spin = QSpinBox()
        self.shutter_channel_spin.setRange(1, 2)
        self.shutter_channel_spin.setFixedWidth(60)
        shutter_layout.addWidget(self.shutter_channel_spin, 0, 3)
        shutter_layout.setColumnStretch(4, 1) # Stretch spacer column

        # Row 1: Note span across all columns
        shutter_note = QLabel("Select which KDC101 acts as the system shutter (e.g., linked to laser path block/unblock).")
        shutter_note.setStyleSheet("color: #888; font-size: 11px;")
        shutter_layout.addWidget(shutter_note, 1, 0, 1, 5)

        layout.addWidget(shutter_box)
        return container

    # -- Panel Order ---------------------------------------------------------


    # -----------------------------------------------------------------------
    # Populate from config
    # -----------------------------------------------------------------------

    def refresh_from_config(self) -> None:
        """Public helper to reload SetupTab controls from ``self.hw.config``."""
        self._populate_from_config()

    def _populate_from_config(self):
        hw_cfg = self.hw.config.get('hardware', {})

        # Cameras
        self.cameras_table.setRowCount(0)
        for cam in hw_cfg.get('cameras', []):
            self._add_camera_row(cam)

        # Monochromators
        self.mono_table.setRowCount(0)
        for mono in hw_cfg.get('monochromators', []):
            self._add_monochromator_row(mono)

        # Accessories
        self.acc_table.blockSignals(True)
        try:
            self.acc_table.setRowCount(0)
            for acc in hw_cfg.get('accessories', []):
                self._add_accessory_row(acc)
        finally:
            self.acc_table.blockSignals(False)

        # Global Config
        shutter_cfg = hw_cfg.get('shutter', {})
        shutter_id = shutter_cfg.get('linked_id', 'polarizer')
        shutter_channel = shutter_cfg.get('channel', 1)
        
        self._refresh_shutter_options()
        
        # Select current
        idx = self.shutter_combo.findData(shutter_id)
        if idx >= 0:
            self.shutter_combo.setCurrentIndex(idx)
        else:
            self.shutter_combo.setCurrentIndex(0)
            
        self.shutter_channel_spin.setValue(shutter_channel)

        # Update quick preset selection dropdown to show active configuration
        if hasattr(self, 'preset_combo'):
            self.preset_combo.blockSignals(True)
            self.preset_combo.setCurrentIndex(self._detect_active_preset())
            self.preset_combo.blockSignals(False)

    def _refresh_shutter_options(self):
        """Update shutter combo with only the currently 'Enabled' KDC101 devices."""
        # Store current selection to restore it if possible
        current_id = self.shutter_combo.currentData()
        
        self.shutter_combo.blockSignals(True)
        self.shutter_combo.clear()
        self.shutter_combo.addItem("None", None)
        
        # Check Polarizer (it's hardcoded as 'polarizer' ID in manager but might be in accessories)
        # Actually, let's just look at the accessories table for anything using 'kdc101'
        for r in range(self.acc_table.rowCount()):
            # Column 0: Enabled checkbox
            chk_widget = self.acc_table.cellWidget(r, 0)
            if not chk_widget: continue
            chk = chk_widget.findChild(QCheckBox)
            if not chk or not chk.isChecked(): continue
            
            # Column 2: Driver
            driver_combo = self.acc_table.cellWidget(r, 2)
            if not isinstance(driver_combo, QComboBox): continue
            if driver_combo.currentText() != 'kdc101': continue
            
            # Column 3: ID
            item_id_cell = self.acc_table.item(r, 3)
            name_cell = self.acc_table.item(r, 1)
            if item_id_cell is None or name_cell is None:
                continue
            item_id = item_id_cell.text()
            name = name_cell.text()
            self.shutter_combo.addItem(f"{name} ({item_id})", item_id)

        # Restore selection
        idx = self.shutter_combo.findData(current_id)
        if idx >= 0:
            self.shutter_combo.setCurrentIndex(idx)
        
        self.shutter_combo.blockSignals(False)


    # -----------------------------------------------------------------------
    # Row helpers
    # -----------------------------------------------------------------------

    def _add_camera_row(self, cfg: Optional[Dict[str, Any]] = None):
        cfg = cfg or {}
        row = self.cameras_table.rowCount()
        self.cameras_table.insertRow(row)

        # Enabled checkbox
        chk = QCheckBox()
        chk.setChecked(cfg.get('enabled', True))
        chk_widget = QWidget()
        chk_layout = QHBoxLayout(chk_widget)
        chk_layout.addWidget(chk)
        chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chk_layout.setContentsMargins(0, 0, 0, 0)
        self.cameras_table.setCellWidget(row, 0, chk_widget)

        # Name
        name_item = QTableWidgetItem(cfg.get('name', f'Camera {row}'))
        self.cameras_table.setItem(row, 1, name_item)

        # Model
        model_item = QTableWidgetItem(cfg.get('model', '---'))
        model_item.setFlags(model_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        model_item.setData(Qt.ItemDataRole.UserRole, dict(cfg))
        self.cameras_table.setItem(row, 2, model_item)

        # Driver
        driver_combo = QComboBox()
        driver_combo.addItems(['andor_camera'])
        driver = cfg.get('driver', 'andor_camera')
        idx = driver_combo.findText(driver)
        if idx >= 0:
            driver_combo.setCurrentIndex(idx)
        self.cameras_table.setCellWidget(row, 3, driver_combo)

        # Serial Number
        serial_val = cfg.get('serial_number')
        serial_str = str(serial_val) if serial_val is not None else ''
        serial_item = QTableWidgetItem(serial_str)
        self.cameras_table.setItem(row, 4, serial_item)

        # Camera index
        idx_spin = QSpinBox()
        idx_spin.setRange(0, 8)
        idx_spin.setValue(cfg.get('camera_index', row))
        self.cameras_table.setCellWidget(row, 5, idx_spin)

        # Temperature
        temp_spin = QSpinBox()
        temp_spin.setRange(-100, 50)
        temp_spin.setValue(cfg.get('temperature', -20))
        self.cameras_table.setCellWidget(row, 6, temp_spin)

        # Role
        role_combo = QComboBox()
        role_combo.addItems(['spectroscopy', 'visualisation'])
        role = cfg.get('role', 'visualisation')
        if role == 'general':
            role = 'visualisation'
        role_idx = role_combo.findText(role)
        if role_idx >= 0:
            role_combo.setCurrentIndex(role_idx)
        self.cameras_table.setCellWidget(row, 7, role_combo)

        # Stash the original camera ID for reference
        name_item.setData(Qt.ItemDataRole.UserRole, cfg.get('id', f'camera_{row}'))

    def _existing_camera_ids(self) -> set[str]:
        existing_ids: set[str] = set()
        for r in range(self.cameras_table.rowCount()):
            name_item = self.cameras_table.item(r, 1)
            if name_item is not None:
                cam_id = name_item.data(Qt.ItemDataRole.UserRole)
                if cam_id:
                    existing_ids.add(str(cam_id))
        return existing_ids

    def _existing_camera_indices(self) -> set[int]:
        existing_indices: set[int] = set()
        for r in range(self.cameras_table.rowCount()):
            idx_spin = cast(Optional[QSpinBox], self.cameras_table.cellWidget(r, 5))
            if idx_spin is not None:
                existing_indices.add(idx_spin.value())
        return existing_indices

    def _on_add_camera(self) -> None:
        dlg = AddCameraDialog(
            self._existing_camera_ids(),
            existing_indices=self._existing_camera_indices(),
            parent=self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._add_camera_row(dlg.get_config())

    def _on_remove_camera(self) -> None:
        self._remove_selected_row(self.cameras_table)

    def _add_monochromator_row(self, cfg: Optional[Dict[str, Any]] = None):
        cfg = cfg or {}
        row = self.mono_table.rowCount()
        self.mono_table.insertRow(row)

        # Enabled (Exclusive)
        chk = QCheckBox()
        chk.setChecked(cfg.get('enabled', False))
        chk.toggled.connect(lambda checked, r=row: self._on_mono_enabled_toggled(checked, r))
        
        chk_widget = QWidget()
        chk_layout = QHBoxLayout(chk_widget)
        chk_layout.addWidget(chk)
        chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chk_layout.setContentsMargins(0, 0, 0, 0)
        self.mono_table.setCellWidget(row, 0, chk_widget)

        # Name
        name_item = QTableWidgetItem(cfg.get('name', f'Spectrometer {row}'))
        self.mono_table.setItem(row, 1, name_item)

        # Driver
        driver_combo = QComboBox()
        driver_combo.addItems(['horiba_serial', 'horiba_usb'])
        driver = cfg.get('driver', 'horiba_serial')
        idx = driver_combo.findText(driver)
        if idx >= 0:
            driver_combo.setCurrentIndex(idx)
        driver_combo.setProperty("_mono_cfg", dict(cfg))
        self.mono_table.setCellWidget(row, 2, driver_combo)

        # Grating Idx
        idx_spin = QSpinBox()
        idx_spin.setRange(0, 5) # Default range
        idx_spin.setValue(cfg.get('grating_idx', 1))
        self.mono_table.setCellWidget(row, 3, idx_spin)

        # Stash ID
        name_item.setData(Qt.ItemDataRole.UserRole, cfg.get('id', f'mono_{row}'))

    def _existing_monochromator_ids(self) -> set[str]:
        existing_ids: set[str] = set()
        for r in range(self.mono_table.rowCount()):
            name_item = self.mono_table.item(r, 1)
            if name_item is not None:
                mono_id = name_item.data(Qt.ItemDataRole.UserRole)
                if mono_id:
                    existing_ids.add(str(mono_id))
        return existing_ids

    def _on_add_monochromator(self) -> None:
        dlg = AddMonochromatorDialog(self._existing_monochromator_ids(), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._add_monochromator_row(dlg.get_config())

    def _on_remove_monochromator(self) -> None:
        self._remove_selected_row(self.mono_table)

    def _on_mono_enabled_toggled(self, checked: bool, row: int):
        """Ensure only one monochromator is enabled at a time."""
        if not checked:
            return
        
        # Disable all other checkboxes
        for r in range(self.mono_table.rowCount()):
            if r != row:
                chk_widget = self.mono_table.cellWidget(r, 0)
                if chk_widget:
                    chk = chk_widget.findChild(QCheckBox)
                    if chk:
                        chk.blockSignals(True)
                        chk.setChecked(False)
                        chk.blockSignals(False)

    def _add_accessory_row(self, cfg: Optional[Dict[str, Any]] = None):
        cfg = cfg or {}
        row = self.acc_table.rowCount()
        self.acc_table.insertRow(row)

        # Enabled
        chk = QCheckBox()
        chk.setChecked(cfg.get('enabled', True))
        chk.toggled.connect(lambda _: self._refresh_shutter_options())
        chk_widget = QWidget()
        chk_layout = QHBoxLayout(chk_widget)
        chk_layout.addWidget(chk)
        chk_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        chk_layout.setContentsMargins(0, 0, 0, 0)
        self.acc_table.setCellWidget(row, 0, chk_widget)

        # Name
        self.acc_table.setItem(row, 1, QTableWidgetItem(cfg.get('name', '')))

        # Driver
        driver_combo = QComboBox()
        available = [d for d in list_available_drivers() if d not in ['andor_camera', 'horiba_serial', 'horiba_usb']]
        driver_combo.addItems(available)
        driver = cfg.get('driver', '')
        d_idx = driver_combo.findText(driver)
        if d_idx >= 0:
            driver_combo.setCurrentIndex(d_idx)
        driver_combo.currentIndexChanged.connect(lambda _: self._refresh_shutter_options())
        self.acc_table.setCellWidget(row, 2, driver_combo)

        # ID (editable; store template defaults for newly added rows)
        acc_id = cfg.get('id', '')
        id_item = QTableWidgetItem(acc_id)
        id_item.setData(Qt.ItemDataRole.UserRole, dict(cfg))
        self.acc_table.setItem(row, 3, id_item)

        # Serial Number (editable except for pm100)
        if driver == 'pm100' or acc_id == 'pm100':
            serial_item = QTableWidgetItem('N/A')
            serial_item.setFlags(serial_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        else:
            serial_val = cfg.get('serial_number')
            serial_str = str(serial_val) if serial_val is not None else ''
            serial_item = QTableWidgetItem(serial_str)
        self.acc_table.setItem(row, 4, serial_item)

    def _on_accessory_item_changed(self, item: QTableWidgetItem) -> None:
        """Immediately update linked device dropdowns when an accessory name or ID changes."""
        if item.column() in (1, 3):
            self._refresh_shutter_options()

    def _existing_accessory_ids(self) -> set[str]:
        existing_ids: set[str] = set()
        for r in range(self.acc_table.rowCount()):
            cell = self.acc_table.item(r, 3)
            if cell is not None and cell.text().strip():
                existing_ids.add(cell.text().strip())
        return existing_ids

    def _on_add_accessory(self) -> None:
        dlg = AddAccessoryDialog(self._existing_accessory_ids(), parent=self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._add_accessory_row(dlg.get_config())
            self._refresh_shutter_options()

    def _on_remove_accessory(self) -> None:
        self._remove_selected_row(self.acc_table)
        self._refresh_shutter_options()

    def _remove_selected_row(self, table: QTableWidget):
        rows = set()
        for idx in table.selectedIndexes():
            rows.add(idx.row())
        
        if not rows and table.currentRow() >= 0:
            rows.add(table.currentRow())
            
        for row in sorted(list(rows), reverse=True):
            table.removeRow(row)

    # -----------------------------------------------------------------------
    # Apply
    # -----------------------------------------------------------------------

    def _on_apply(self):
        """Collect table data, validate, save to YAML, and emit signal."""
        try:
            new_cameras = self._collect_cameras()
            new_monos = self._collect_monos()
            new_accessories = self._collect_accessories()
            shutter_id = self.shutter_combo.currentData()
            
            # Preserve existing panel order from config
            hw_cfg = self.hw.config.get('hardware', {})
            new_panel_order = list(hw_cfg.get('ui', {}).get('panel_order', []))

            # Sync any IDs in panel_order that now match accessories or the active mono
            valid_ids = {acc['id'] for acc in new_accessories}
            if any(m.get('enabled', False) for m in new_monos):
                valid_ids.add('mono')
            
            # Special case: 'stage' panel is valid if either axis is present
            if 'stage_x' in valid_ids or 'stage_y' in valid_ids:
                valid_ids.add('stage')
                
            # Special case: 'shutter' panel is valid if a device is linked
            if shutter_id:
                valid_ids.add('shutter')

            shutter_channel = self.shutter_channel_spin.value()

            new_panel_order = [p for p in new_panel_order if p in valid_ids]
            
            # Add newly enabled accessories/mono that are missing from the order
            for item_id in valid_ids:
                if item_id not in new_panel_order:
                    new_panel_order.append(item_id)

            # Write back to in-memory config
            hw_cfg = self.hw.config.setdefault('hardware', {})
            hw_cfg['cameras'] = new_cameras
            hw_cfg['monochromators'] = new_monos
            hw_cfg['accessories'] = new_accessories
            hw_cfg['ui']['panel_order'] = new_panel_order
            hw_cfg['shutter'] = {
                'linked_id': shutter_id,
                'channel': shutter_channel
            }
            
            # Update active IDs in manager
            self.hw.active_camera_id = self.hw._get_default_active_camera_id()
            self.hw.active_monochromator_id = self.hw._get_default_active_monochromator_id()
            
            # Sync calibration engine from the new active mono
            self.hw.sync_calibration_with_hardware()

            # Persist to YAML
            self.hw.save_config()

            self.hw_config_changed.emit()
            if self.hw.service:
                self.hw.service.hw_config_changed.emit()
            logger.info("Hardware configuration applied and saved.")

            QMessageBox.information(
                self, "Applied",
                "Hardware configuration saved.\n"
                "The interface will update to reflect the new hardware selection."
            )
        except Exception as e:
            logger.error(f"Failed to apply settings: {e}")
            QMessageBox.critical(self, "Error", f"Failed to apply settings:\n{e}")

    def _collect_cameras(self) -> List[Dict[str, Any]]:
        cameras = []
        for row in range(self.cameras_table.rowCount()):
            chk_widget = self.cameras_table.cellWidget(row, 0)
            if chk_widget is None:
                continue
            chk = chk_widget.findChild(QCheckBox)
            if chk is None:
                continue
            name_item = self.cameras_table.item(row, 1)
            if name_item is None:
                continue
            model_item = self.cameras_table.item(row, 2)
            driver_combo = cast(Optional[QComboBox], self.cameras_table.cellWidget(row, 3))
            serial_item = self.cameras_table.item(row, 4)
            idx_spin = cast(Optional[QSpinBox], self.cameras_table.cellWidget(row, 5))
            temp_spin = cast(Optional[QSpinBox], self.cameras_table.cellWidget(row, 6))
            role_combo = cast(Optional[QComboBox], self.cameras_table.cellWidget(row, 7))

            serial_text = serial_item.text().strip() if serial_item else ''
            serial_val: Optional[Any] = None
            if serial_text.isdigit():
                serial_val = int(serial_text)
            elif serial_text:
                serial_val = serial_text

            cam_id = name_item.data(Qt.ItemDataRole.UserRole) or f'camera_{row}'
            stored_cfg = model_item.data(Qt.ItemDataRole.UserRole) if model_item is not None else None
            base_cfg = dict(stored_cfg) if isinstance(stored_cfg, dict) else {}
            base_cfg.update(self.hw.get_camera_config(cam_id))
            cameras.append({
                'id': cam_id,
                'name': name_item.text(),
                'driver': driver_combo.currentText() if driver_combo else '',
                'role': role_combo.currentText() if role_combo else 'general',
                'camera_index': idx_spin.value() if idx_spin else row,
                'temperature': temp_spin.value() if temp_spin else -20,
                'serial_number': serial_val,
                'enabled': chk.isChecked(),
                # Preserve other fields from stored/original config (except serial_number)
                **{k: v for k, v in base_cfg.items()
                   if k not in ('id', 'name', 'driver', 'role', 'camera_index', 'temperature', 'enabled', 'serial_number')}
            })
        return cameras

    def _collect_monos(self) -> List[Dict[str, Any]]:
        monos = []
        for row in range(self.mono_table.rowCount()):
            chk_widget = self.mono_table.cellWidget(row, 0)
            if chk_widget is None:
                continue
            chk = chk_widget.findChild(QCheckBox)
            if chk is None:
                continue
            name_item = self.mono_table.item(row, 1)
            if name_item is None:
                continue
            driver_combo = cast(Optional[QComboBox], self.mono_table.cellWidget(row, 2))
            idx_spin = cast(Optional[QSpinBox], self.mono_table.cellWidget(row, 3))

            mono_id = name_item.data(Qt.ItemDataRole.UserRole) or f'mono_{row}'
            stored_cfg = driver_combo.property("_mono_cfg") if driver_combo is not None else None
            base_cfg = dict(stored_cfg) if isinstance(stored_cfg, dict) else {}
            base_cfg.update(self.hw.get_monochromator_config(mono_id))
            monos.append({
                'id': mono_id,
                'name': name_item.text(),
                'driver': driver_combo.currentText() if driver_combo else '',
                'enabled': chk.isChecked(),
                'grating_idx': idx_spin.value() if idx_spin else 1,
                # Preserve calibration, grating lists, and port/unique_id
                **{k: v for k, v in base_cfg.items()
                   if k not in ('id', 'name', 'driver', 'enabled', 'grating_idx')}
            })
        return monos

    def _collect_accessories(self) -> List[Dict[str, Any]]:
        accessories = []
        for row in range(self.acc_table.rowCount()):
            chk_widget = self.acc_table.cellWidget(row, 0)
            if chk_widget is None:
                continue
            chk = chk_widget.findChild(QCheckBox)
            if chk is None:
                continue
            name_item = self.acc_table.item(row, 1)
            driver_combo = cast(Optional[QComboBox], self.acc_table.cellWidget(row, 2))
            id_item = self.acc_table.item(row, 3)
            serial_item = self.acc_table.item(row, 4)

            acc_id = id_item.text() if id_item else f'acc_{row}'
            row_defaults = id_item.data(Qt.ItemDataRole.UserRole) if id_item else None
            existing_cfg = self.hw.get_accessory_config(acc_id)
            merged_defaults: Dict[str, Any] = {}
            if isinstance(row_defaults, dict):
                merged_defaults.update(row_defaults)
            merged_defaults.update(existing_cfg)

            serial_val = None
            if serial_item:
                serial_text = serial_item.text().strip()
                if serial_text and serial_text not in ('N/A', '-', 'None'):
                    serial_val = serial_text

            acc_data = {
                'id': acc_id,
                'name': name_item.text() if name_item else '',
                'driver': driver_combo.currentText() if driver_combo else '',
                'enabled': chk.isChecked(),
                # Preserve other fields already in config or template defaults (scale, port, etc.)
                **{k: v for k, v in merged_defaults.items()
                   if k not in ('id', 'name', 'driver', 'enabled', 'serial_number')}
            }
            if serial_val is not None:
                acc_data['serial_number'] = serial_val

            accessories.append(acc_data)
        return accessories

    # -- Presets -------------------------------------------------------------

    def _build_presets_section(self) -> QGroupBox:
        box = QGroupBox("Quick Setup Presets")
        box.setStyleSheet("QGroupBox { font-weight: bold; font-size: 13px; } QWidget { font-weight: normal; }")
        layout = QHBoxLayout(box)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        label = QLabel("Select Preconfigured Setup:")
        label.setStyleSheet("font-weight: normal; color: #e0e0e0;")
        layout.addWidget(label)

        self.preset_combo = QComboBox()
        self.preset_combo.addItems([
            "-- Select a preset configuration --",
            "IR micro PL - iDus Si",
            "IR micro PL - iDus InGaAs 1024",
            "IR micro PL - iDus InGaAs 512",
            "Macro PL - iDus Si"
        ])
        self.preset_combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        layout.addWidget(self.preset_combo)

        load_btn = QPushButton("Load Preset")
        load_btn.setStyleSheet(
            "QPushButton { background-color: #4CAF50; color: white; font-weight: bold; "
            "border-radius: 4px; padding: 6px 14px; }"
            "QPushButton:hover { background-color: #45a049; }"
        )
        load_btn.clicked.connect(self._on_load_preset)
        layout.addWidget(load_btn)

        return box

    def _on_load_preset(self):
        preset_idx = self.preset_combo.currentIndex()
        if preset_idx == 0:
            return  # The placeholder item

        preset_name = self.preset_combo.currentText()
        logger.info(f"Loading preset: {preset_name}")
        
        try:
            self.hw.apply_preset_by_name(preset_name)
            # Re-populate UI tables with the newly loaded settings
            self._populate_from_config()
            logger.info("Preset loaded successfully into memory.")
        except Exception as e:
            logger.error(f"Failed to load preset: {e}")
            QMessageBox.critical(self, "Preset Error", f"Failed to load preset:\n{e}")

    def _detect_active_preset(self) -> int:
        """Auto-detect which preset is active based on current config."""
        hw_cfg = self.hw.config.get('hardware', {})
        
        # Check if Macro PL matches
        # Macro PL has iHR320 (mono_1) enabled and FHR640 (mono_0) disabled
        mono_1_enabled = False
        mono_0_enabled = False
        for mono in hw_cfg.get('monochromators', []):
            if mono.get('id') == 'mono_1':
                mono_1_enabled = mono.get('enabled', False)
            elif mono.get('id') == 'mono_0':
                mono_0_enabled = mono.get('enabled', False)
                
        if mono_1_enabled and not mono_0_enabled:
            return 4  # Macro PL
            
        # If FHR640 is enabled, check which spectroscopy camera is enabled
        if mono_0_enabled and not mono_1_enabled:
            cam_1_enabled = False
            cam_2_enabled = False
            cam_3_enabled = False
            for cam in hw_cfg.get('cameras', []):
                if cam.get('id') == 'camera_1':
                    cam_1_enabled = cam.get('enabled', False)
                elif cam.get('id') == 'camera_2':
                    cam_2_enabled = cam.get('enabled', False)
                elif cam.get('id') == 'camera_3':
                    cam_3_enabled = cam.get('enabled', False)
                    
            if cam_1_enabled:
                return 1  # IR micro PL - iDus Si
            elif cam_2_enabled:
                return 2  # IR micro PL - iDus InGaAs 1024
            elif cam_3_enabled:
                return 3  # IR micro PL - iDus InGaAs 512
                
        return 0  # Placeholder / Custom
