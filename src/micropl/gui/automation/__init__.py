"""
Modular Automation UI package.
"""

from .calibration_section import PolarizerCalibrationSection
from .custom_sequence import CustomSequenceSection
from .heating_tab import LaserHeatingTab
from .helpers import (
    CUSTOM_SEQUENCE_ACTIONS,
    POWER_UNIT_MULTIPLIERS,
    acquire_spectrum_synchronized,
    format_power_for_filename,
    format_power_w,
    unroll_custom_sequence,
)
from .mapping_tab import XYMappingTab
from .panel import AutomationPanel
from .polarization_tab import PolarizationSeriesTab
from .power_tab import PowerSeriesTab
from .widgets import (
    LoopParamWidget,
    MapPreviewWidget,
    NumericTableWidgetItem,
    ReorderableTableWidget,
)
from .workers import (
    BaseSequenceWorker,
    CalibrationSweepWorker,
    CustomSequenceWorker,
    LaserHeatingWorker,
    MappingWorker,
    PolarizationSeriesWorker,
    PowerSeriesWorker,
)

__all__ = [
    "AutomationPanel",
    "BaseSequenceWorker",
    "CUSTOM_SEQUENCE_ACTIONS",
    "CalibrationSweepWorker",
    "CustomSequenceSection",
    "CustomSequenceWorker",
    "LaserHeatingTab",
    "LaserHeatingWorker",
    "LoopParamWidget",
    "MapPreviewWidget",
    "MappingWorker",
    "NumericTableWidgetItem",
    "POWER_UNIT_MULTIPLIERS",
    "PolarizationSeriesTab",
    "PolarizationSeriesWorker",
    "PolarizerCalibrationSection",
    "PowerSeriesTab",
    "PowerSeriesWorker",
    "ReorderableTableWidget",
    "XYMappingTab",
    "acquire_spectrum_synchronized",
    "format_power_for_filename",
    "format_power_w",
    "unroll_custom_sequence",
]
