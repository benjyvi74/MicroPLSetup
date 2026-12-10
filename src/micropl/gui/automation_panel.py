"""
Backwards-compatible facade for the modular ``micropl.gui.automation`` package.
"""

import time

from .automation import (
    AutomationPanel,
    BaseSequenceWorker,
    CalibrationSweepWorker,
    CustomSequenceWorker,
    LaserHeatingWorker,
    LoopParamWidget,
    MapPreviewWidget,
    MappingWorker,
    NumericTableWidgetItem,
    PolarizationSeriesWorker,
    PowerSeriesWorker,
    ReorderableTableWidget,
    acquire_spectrum_synchronized,
    format_power_w,
    unroll_custom_sequence,
)

__all__ = [
    "AutomationPanel",
    "BaseSequenceWorker",
    "CalibrationSweepWorker",
    "CustomSequenceWorker",
    "LaserHeatingWorker",
    "LoopParamWidget",
    "MapPreviewWidget",
    "MappingWorker",
    "NumericTableWidgetItem",
    "PolarizationSeriesWorker",
    "PowerSeriesWorker",
    "ReorderableTableWidget",
    "acquire_spectrum_synchronized",
    "format_power_w",
    "time",
    "unroll_custom_sequence",
]
