"""
Abstract base classes for hardware interfaces.
"""

from abc import ABC, abstractmethod
from typing import Any, Dict, Optional, Tuple, Union
import threading


class Instrument(ABC):
    """Base class for all instruments."""

    def __init__(self, config: Optional[Dict[str, Any]] = None) -> None:
        self.config = config or {}
        self._connected = False
        self._lock = threading.RLock()

    @abstractmethod
    def connect(self) -> None:
        """Establish connection to the instrument."""
        pass

    @abstractmethod
    def disconnect(self) -> None:
        """Close connection to the instrument."""
        pass

    @abstractmethod
    def is_connected(self) -> bool:
        """Check if instrument is connected."""
        return self._connected

    @abstractmethod
    def get_info(self) -> Dict[str, Any]:
        """Get instrument information."""
        pass


class PowerMeter(Instrument):
    """Abstract interface for power meters."""

    @abstractmethod
    def read_power(self) -> float:
        """Read current power in watts."""
        pass

    @abstractmethod
    def set_wavelength(self, wavelength: float) -> None:
        """Set wavelength in nm."""
        pass

    @abstractmethod
    def set_range(self, range_value: str) -> None:
        """Set measurement range."""
        pass


class Spectrometer(Instrument):
    """Abstract interface for spectrometers."""

    _center_wavelength: float = 0.0

    @abstractmethod
    def set_center_wavelength(self, wavelength: float) -> None:
        """Set center wavelength in nm."""
        pass

    def get_current_wavelength(self) -> float:
        """Return current center wavelength in nm."""
        return self._center_wavelength

    @abstractmethod
    def set_grating(self, grating: int) -> None:
        """Set grating index or lines/mm."""
        pass

    def get_grating(self, force_read: bool = False) -> int:
        """Return active grating index."""
        del force_read
        return 0

    def set_grating_by_density(self, lines_per_mm: int) -> None:
        """Set active grating by groove density (lines/mm)."""
        raise NotImplementedError

    @abstractmethod
    def set_spectral_position(self, value: float, unit: str = "nm") -> None:
        """Set spectral position (e.g. center wavelength)."""
        pass

    @abstractmethod
    def set_slit_width(self, width_um: float, slit_id: Union[int, str] = 0) -> None:
        """Set slit width in micrometers."""
        pass

    def get_slit_width(self, slit_id: Union[int, str] = 0) -> float:
        """Get slit width in micrometers."""
        raise NotImplementedError

    def set_mirror(self, port: str = "entrance", position: str = "direct") -> None:
        """Route mirror port to direct or side position."""
        raise NotImplementedError

    def _parse_slit_steps_per_um(self, default: float = 0.5) -> float:
        """Resolve slit motor steps/µm from config, keeping legacy keys working."""
        if "slit_steps_per_um" in self.config:
            return float(self.config["slit_steps_per_um"])
        if "steps_per_um" in self.config:
            return float(self.config["steps_per_um"])
        if "slit_step_um" in self.config:
            return 1.0 / float(self.config["slit_step_um"])
        return default

    @abstractmethod
    def acquire_spectrum(self) -> Tuple[Any, ...]:
        """Acquire spectrum. Returns (wavelengths, intensities)."""
        pass


class Camera(Instrument):
    """Abstract interface for cameras."""

    @abstractmethod
    def set_exposure(self, exposure_time: float) -> None:
        """Set exposure time in seconds."""
        pass

    @abstractmethod
    def get_exposure(self) -> float:
        """Get current exposure time in seconds."""
        pass

    @abstractmethod
    def set_gain(self, gain: int) -> None:
        """Set gain."""
        pass

    @abstractmethod
    def acquire_image(self) -> Any:
        """Acquire single image."""
        pass

    @abstractmethod
    def start_acquisition(self) -> None:
        """Start continuous acquisition."""
        pass

    @abstractmethod
    def stop_acquisition(self) -> None:
        """Stop continuous acquisition."""
        pass

    @abstractmethod
    def is_acquiring(self) -> bool:
        """Check if camera is currently acquiring."""
        pass


class MotorizedDevice(Instrument):
    """Abstract interface for motorized devices."""

    @abstractmethod
    def move_to(self, position: float) -> None:
        """Move to absolute position."""
        pass

    @abstractmethod
    def move_by(self, delta: float) -> None:
        """Move by relative amount."""
        pass

    @abstractmethod
    def get_position(self) -> float:
        """Get current position."""
        pass

    @abstractmethod
    def home(self) -> None:
        """Home the device."""
        pass

