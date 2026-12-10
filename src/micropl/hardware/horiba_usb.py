"""
Horiba iHR320 Monochromator driver via direct native USB (PyUSB + libusb).

No Jobin Yvon COM SDK and no Sentinel hardware key required.

USB protocol & register map (verified against yaqd-horiba and USBPcap):
    VID = 0x0C9B (Jobin Yvon / Horiba)
    PID = 0x0101 (iHR320; 0x0100 for MicroHR)

    Vendor control transfers on endpoint 0, bRequest = 0xB3:
      IN  (bmRequestType = 0xC0): read 4 bytes (little-endian int32/uint32/float32)
      OUT (bmRequestType = 0x40): write 0 or 4 bytes

    Register map (wIndex):
      0  (0x00) : INITIALIZE (write 0 bytes, wValue=0) / FW minor ver (read)
      1  (0x01) : INIT_STATUS (read uint32: 0x10 = homing, 0 = initialized)
      2  (0x02) : READ_WAVELENGTH (read float32, in 1200 g/mm equivalent nm)
      4  (0x04) : SET_WAVELENGTH (write float32, in 1200 g/mm equivalent nm)
      5  (0x05) : IS_BUSY (read int32: nonzero = moving, 0 = idle)
      16 (0x10) : READ_TURRET (read int32: turret grating index 0/1/2)
      17 (0x11) : SET_TURRET (write int32: turret grating index 0/1/2)
      32 (0x20) : READ_SLITWIDTH (wValue=slit_id 0..3 -> read int32 steps)
      33 (0x21) : SET_SLITWIDTH (wValue=slit_id 0..3 -> write int32 steps)
      40 (0x28) : READ_MIRROR (wValue=mirror_id 0/1 -> read int32 0=front, 1=side)
      41 (0x29) : SET_MIRROR (wValue=mirror_id 0/1 -> write int32 0=front, 1=side)
      144 (0x90): ERROR_STATUS (read uint32: 0 = OK)
"""

from __future__ import annotations

import logging
import struct
import threading
import time
from typing import Any, Dict, Optional, Tuple, Union

import numpy as np

usb: Any
try:
    import usb as _usb
    import usb.core as _usb_core
    import usb.util as _usb_util
    _ = (_usb_core, _usb_util)
    usb = _usb
    _USB_AVAILABLE = True
except ImportError:
    usb = None
    _USB_AVAILABLE = False

libusb_package: Any
try:
    import libusb_package as _libusb_pkg
    libusb_package = _libusb_pkg
    _LIBUSB_PKG_AVAILABLE = True
except ImportError:
    libusb_package = None
    _LIBUSB_PKG_AVAILABLE = False

from .base import Spectrometer

logger = logging.getLogger(__name__)

# Device IDs
_VID = 0x0C9B
_PID_IHR320 = 0x0101

# Control transfer constants
_BMRT_READ = 0xC0
_BMRT_WRITE = 0x40
_BREQ_REG = 0xB3
_LANG_ID_US_ENGLISH = 0x0409
_FW_STR_IDX = 0x1B

# Registers (wIndex)
REG_INITIALIZE = 0
REG_INIT_STATUS = 1
REG_READ_WAVELENGTH = 2
REG_WRITE_WAVELENGTH = 4
REG_IS_BUSY = 5
REG_READ_TURRET = 16
REG_WRITE_TURRET = 17
REG_READ_SLIT = 32
REG_WRITE_SLIT = 33
REG_READ_MIRROR = 40
REG_WRITE_MIRROR = 41
REG_ERROR = 144

# Slits & Mirrors
_FRONT_ENTRANCE = 0
_SIDE_ENTRANCE = 1
_FRONT_EXIT = 2
_SIDE_EXIT = 3

_ENTRANCE_MIRROR = 0
_EXIT_MIRROR = 1
_MIRROR_FRONT = 0
_MIRROR_SIDE = 1

_SLIT_ALIASES = {
    "entrance": _FRONT_ENTRANCE,
    "front_entrance": _FRONT_ENTRANCE,
    "front": _FRONT_ENTRANCE,
    "side_entrance": _SIDE_ENTRANCE,
    "exit": _FRONT_EXIT,
    "front_exit": _FRONT_EXIT,
    "side_exit": _SIDE_EXIT,
}


def _normalize_slit_id(slit_id: Union[int, str]) -> int:
    if isinstance(slit_id, int):
        return slit_id
    key = slit_id.strip().lower()
    if key in _SLIT_ALIASES:
        return _SLIT_ALIASES[key]
    return int(key)


class HoribaUSBMonochromator(Spectrometer):
    """
    Native PyUSB/libusb driver for the Horiba iHR320 monochromator.

    Configuration keys (default.yaml):
        vid               : int   — USB Vendor ID (default 0x0C9B).
        pid               : int   — USB Product ID (default 0x0101).
        init_timeout_s    : float — Homing timeout in seconds (default 120.0).
        poll_interval_ms  : float — Busy polling interval in ms (default 100.0).
        force_init        : bool  — Always send INITIALIZE command on connect (default False).
        auto_init         : bool  — Send INITIALIZE if uninitialized and idle on connect (default True).
        center_wavelength : float — Fallback cached wavelength in nm (default 920.0).
        grating_idx       : int   — Fallback grating index (default 0).
        gratings          : list  — Grating densities in l/mm, e.g. [600, 1200, 1200].
        scale_by_grating  : bool  — Scale firmware 1200 l/mm positions by density/1200 (default True).
        slit_steps_per_um : float — Motor steps per micrometer for slits (default 0.5 for 2 mm slits, i.e. 2.0 µm/step).
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        super().__init__(config)
        self._vid = int(self.config.get("vid", _VID))
        self._pid = int(self.config.get("pid", _PID_IHR320))
        self._init_timeout = float(self.config.get("init_timeout_s", 120.0))
        self._poll_interval = float(self.config.get("poll_interval_ms", 100.0)) / 1000.0
        self._force_init = bool(self.config.get("force_init", False))
        self._auto_init = bool(self.config.get("auto_init", True))
        self._center_wavelength = float(self.config.get("center_wavelength", 920.0))
        self._grating_idx = int(self.config.get("grating_idx", 0))
        self.grating_densities: list[int] = [int(g) for g in self.config.get("gratings", [600, 1200, 1200])]
        self._scale_by_grating = bool(self.config.get("scale_by_grating", True))
        self.slit_steps_per_um: float = self._parse_slit_steps_per_um(0.5)

        self._dev: Any = None
        self._fw_version: str = ""
        self._lock = threading.RLock()

    # -----------------------------------------------------------------------
    # Low-level USB register I/O
    # -----------------------------------------------------------------------

    def _find_usb_device(self) -> Any:
        if _LIBUSB_PKG_AVAILABLE and libusb_package is not None:
            dev = libusb_package.find(idVendor=self._vid, idProduct=self._pid)
            if dev is not None:
                return dev

        backend = None
        if _LIBUSB_PKG_AVAILABLE and libusb_package is not None:
            try:
                backend = libusb_package.get_libusb1_backend()
            except Exception:
                backend = None

        if backend is None:
            for mod_name in ("usb.backend.libusb1", "usb.backend.libusb0"):
                try:
                    mod = __import__(mod_name, fromlist=["get_backend"])
                    candidate = mod.get_backend()
                    if candidate is not None:
                        backend = candidate
                        break
                except Exception:
                    continue

        if usb is None:
            return None
        return usb.core.find(idVendor=self._vid, idProduct=self._pid, backend=backend)

    def _read_reg(self, reg: int, wval: int = 0, length: int = 4) -> bytes:
        if self._dev is None:
            raise RuntimeError("iHR320 (USB): Device not open.")
        try:
            data = self._dev.ctrl_transfer(
                bmRequestType=_BMRT_READ,
                bRequest=_BREQ_REG,
                wValue=wval,
                wIndex=reg,
                data_or_wLength=length,
                timeout=2000,
            )
            return bytes(data)
        except Exception as exc:
            raise RuntimeError(
                f"iHR320 (USB): Read reg 0x{reg:04X} (wVal=0x{wval:04X}) failed: {exc}"
            ) from exc

    def _write_reg(self, reg: int, value: bytes, wval: int = 0) -> None:
        if self._dev is None:
            raise RuntimeError("iHR320 (USB): Device not open.")
        if len(value) not in (0, 4):
            raise ValueError("iHR320 (USB): Register write payload must be 0 or 4 bytes.")
        try:
            self._dev.ctrl_transfer(
                bmRequestType=_BMRT_WRITE,
                bRequest=_BREQ_REG,
                wValue=wval,
                wIndex=reg,
                data_or_wLength=value if value else None,
                timeout=2000,
            )
        except Exception as exc:
            raise RuntimeError(
                f"iHR320 (USB): Write reg 0x{reg:04X} (wVal=0x{wval:04X}) failed: {exc}"
            ) from exc

    def _read_reg_u32(self, reg: int, wval: int = 0) -> int:
        raw = self._read_reg(reg, wval=wval, length=4)
        return int(struct.unpack_from("<I", raw, 0)[0]) if len(raw) >= 4 else 0

    def _read_reg_i32(self, reg: int, wval: int = 0) -> int:
        raw = self._read_reg(reg, wval=wval, length=4)
        return int(struct.unpack_from("<i", raw, 0)[0]) if len(raw) >= 4 else 0

    def _read_reg_f32(self, reg: int, wval: int = 0) -> float:
        raw = self._read_reg(reg, wval=wval, length=4)
        return float(struct.unpack_from("<f", raw, 0)[0]) if len(raw) >= 4 else 0.0

    def _write_reg_i32(self, reg: int, value: int, wval: int = 0) -> None:
        self._write_reg(reg, struct.pack("<i", value), wval=wval)

    def _write_reg_f32(self, reg: int, value: float, wval: int = 0) -> None:
        self._write_reg(reg, struct.pack("<f", value), wval=wval)

    def _read_fw_string(self) -> str:
        if self._dev is None:
            return ""
        try:
            raw = bytes(
                self._dev.ctrl_transfer(
                    bmRequestType=0x80,
                    bRequest=6,
                    wValue=(3 << 8) | _FW_STR_IDX,
                    wIndex=_LANG_ID_US_ENGLISH,
                    data_or_wLength=128,
                    timeout=2000,
                )
            )
            if len(raw) > 2:
                return raw[2:].decode("utf-16-le", errors="replace").rstrip("\x00")
        except Exception:
            pass
        return ""

    def _grating_scale(self, grating_idx: Optional[int] = None) -> float:
        if not self._scale_by_grating:
            return 1.0
        idx = self._grating_idx if grating_idx is None else grating_idx
        if 0 <= idx < len(self.grating_densities):
            density = float(self.grating_densities[idx])
            if density > 0:
                return density / 1200.0
        return 1.0

    # -----------------------------------------------------------------------
    # Connection
    # -----------------------------------------------------------------------

    def connect(self) -> None:
        """Open native USB connection to the iHR320 and wait for initialization."""
        if self._connected and self._dev is not None:
            return

        if not _USB_AVAILABLE or usb is None:
            raise RuntimeError(
                "PyUSB is not installed. Run: pip install pyusb libusb-package"
            )

        with self._lock:
            logger.info(f"iHR320 (USB): Looking for device {self._vid:04X}:{self._pid:04X}...")
            try:
                dev = self._find_usb_device()
            except Exception as exc:
                raise RuntimeError(
                    f"iHR320 (USB): Failed to initialize USB backend: {exc}\n"
                    "Ensure `pyusb` and `libusb-package` are installed and WinUSB is bound via Zadig."
                ) from exc

            if dev is None:
                raise RuntimeError(
                    f"iHR320 (USB): Device {self._vid:04X}:{self._pid:04X} not found.\n"
                    "Verify the iHR320 is powered on, connected via USB, and bound to WinUSB via Zadig."
                )

            try:
                if hasattr(dev, "is_kernel_driver_active") and dev.is_kernel_driver_active(0):
                    dev.detach_kernel_driver(0)
                    logger.debug("iHR320 (USB): Detached kernel driver from interface 0.")
            except (NotImplementedError, AttributeError):
                pass
            except Exception as exc:
                logger.debug(f"iHR320 (USB): Kernel driver check skipped: {exc}")

            try:
                dev.set_configuration()
            except Exception as exc:
                raise RuntimeError(
                    f"iHR320 (USB): Failed to configure USB device: {exc}\n"
                    "On Windows, bind HORIBA Scientific iHR to WinUSB using Zadig."
                ) from exc

            try:
                usb.util.claim_interface(dev, 0)
            except Exception as exc:
                logger.debug(f"iHR320 (USB): claim_interface note: {exc}")

            # Horiba descriptors often misreport langids
            try:
                dev._langids = (_LANG_ID_US_ENGLISH,)
            except Exception:
                pass

            self._dev = dev
            self._fw_version = self._read_fw_string()
            if self._fw_version:
                logger.info(f"iHR320 (USB): Firmware '{self._fw_version}'")

            if self._force_init:
                logger.info("iHR320 (USB): Sending INITIALIZE (homing motors)...")
                self._write_reg(REG_INITIALIZE, b"", wval=0)
            elif self._auto_init:
                init_status = self._read_reg_u32(REG_INIT_STATUS)
                busy = self._read_reg_i32(REG_IS_BUSY)
                if init_status != 0 and busy == 0:
                    logger.info(
                        f"iHR320 (USB): Device not yet initialized (status=0x{init_status:02X}); "
                        "sending INITIALIZE (homing motors)..."
                    )
                    self._write_reg(REG_INITIALIZE, b"", wval=0)

            self._wait_for_init()
            self._connected = True

            # Sync initial turret and wavelength state
            try:
                self._grating_idx = self.get_grating(force_read=True)
            except Exception as exc:
                logger.warning(f"iHR320 (USB): Could not read initial grating: {exc}")
            try:
                self._center_wavelength = self.get_current_wavelength()
            except Exception as exc:
                logger.warning(f"iHR320 (USB): Could not read initial wavelength: {exc}")

            logger.info(
                f"iHR320 (USB): Connected. Wavelength={self._center_wavelength:.2f} nm, "
                f"Grating index={self._grating_idx}"
            )

    def _wait_for_init(self) -> None:
        start = time.time()
        last_log = start
        while True:
            init_status = self._read_reg_u32(REG_INIT_STATUS)
            busy = self._read_reg_i32(REG_IS_BUSY)
            if init_status == 0 and busy == 0:
                return
            now = time.time()
            if now - last_log >= 5.0:
                logger.info(
                    f"iHR320 (USB): Homing/initializing (status=0x{init_status:02X}, busy={busy}, "
                    f"{int(now - start)}s elapsed)..."
                )
                last_log = now
            if now - start > self._init_timeout:
                raise TimeoutError(
                    f"iHR320 (USB): Initialization timed out after {self._init_timeout:.0f}s "
                    f"(status=0x{init_status:08X}, busy={busy})."
                )
            time.sleep(max(0.05, self._poll_interval))

    def disconnect(self) -> None:
        """Release the USB device handle."""
        with self._lock:
            if self._dev is not None:
                if usb is not None:
                    try:
                        usb.util.release_interface(self._dev, 0)
                    except Exception:
                        pass
                    try:
                        usb.util.dispose_resources(self._dev)
                    except Exception:
                        pass
                self._dev = None
            self._connected = False
            logger.info("iHR320 (USB): Disconnected.")

    def is_connected(self) -> bool:
        return self._connected and self._dev is not None

    # -----------------------------------------------------------------------
    # Status
    # -----------------------------------------------------------------------

    def get_error(self) -> int:
        if not self.is_connected():
            return 0
        with self._lock:
            return self._read_reg_u32(REG_ERROR)

    def is_busy(self) -> bool:
        if not self.is_connected():
            return False
        with self._lock:
            try:
                return self._read_reg_i32(REG_IS_BUSY) != 0
            except Exception:
                return False

    def wait_until_ready(self, timeout: float = 60.0) -> None:
        start = time.time()
        while self.is_busy():
            time.sleep(max(0.02, self._poll_interval))
            if time.time() - start > timeout:
                raise TimeoutError("iHR320 (USB): Motor movement timed out.")

    # -----------------------------------------------------------------------
    # Wavelength
    # -----------------------------------------------------------------------

    def get_current_wavelength(self) -> float:
        if not self.is_connected():
            return self._center_wavelength
        with self._lock:
            raw_nm = self._read_reg_f32(REG_READ_WAVELENGTH)
        actual_nm = raw_nm / self._grating_scale()
        self._center_wavelength = actual_nm
        return actual_nm

    def set_center_wavelength(self, wavelength: float) -> None:
        if not self.is_connected():
            raise RuntimeError("iHR320 (USB): Device not connected.")
        target_nm = wavelength
        mono_nm = target_nm * self._grating_scale()
        logger.info(f"iHR320 (USB): Moving to {target_nm:.3f} nm (fw={mono_nm:.3f})")
        with self._lock:
            self._write_reg_f32(REG_WRITE_WAVELENGTH, mono_nm)
            err = self._read_reg_u32(REG_ERROR)
            if err != 0:
                logger.warning(f"iHR320 (USB): Device reported error status 0x{err:08X}")
        self.wait_until_ready()
        self._center_wavelength = target_nm
        logger.info(f"iHR320 (USB): Reached {target_nm:.3f} nm")

    def set_spectral_position(self, value: float, unit: str = "nm") -> None:
        unit_norm = unit.lower().strip()
        if unit_norm == "nm":
            target_nm = value
        elif unit_norm == "mev":
            target_nm = 1_239_841.93 / value
        elif unit_norm in ("cm⁻¹", "cm-1"):
            target_nm = 10_000_000.0 / value
        else:
            raise ValueError(f"Unsupported unit: '{unit}'. Use 'nm', 'meV', or 'cm⁻¹'.")
        logger.info(f"iHR320 (USB): set_spectral_position {value} {unit} → {target_nm:.3f} nm")
        self.set_center_wavelength(target_nm)

    def calibrate(self, wavelength: float) -> None:
        logger.warning(
            f"iHR320 (USB): calibrate() stores session-only wavelength {wavelength:.3f} nm."
        )
        self._center_wavelength = wavelength

    # -----------------------------------------------------------------------
    # Grating turret (registers 16 / 17)
    # -----------------------------------------------------------------------

    def get_grating(self, force_read: bool = False) -> int:
        if not force_read or not self.is_connected():
            return self._grating_idx
        with self._lock:
            idx = self._read_reg_i32(REG_READ_TURRET, wval=0)
        self._grating_idx = idx
        return idx

    def set_grating(self, index: int) -> None:
        if not self.is_connected():
            raise RuntimeError("iHR320 (USB): Device not connected.")
        idx = index
        logger.info(f"iHR320 (USB): Switching turret to grating index {idx}")
        with self._lock:
            self._write_reg_i32(REG_WRITE_TURRET, idx, wval=0)
            err = self._read_reg_u32(REG_ERROR)
            if err != 0:
                logger.warning(f"iHR320 (USB): Turret error status 0x{err:08X}")
        self.wait_until_ready(timeout=120.0)
        self._grating_idx = idx
        logger.info(f"iHR320 (USB): Grating index {idx} selected.")

    def set_grating_by_density(self, lines_per_mm: int) -> None:
        if lines_per_mm in self.grating_densities:
            idx = self.grating_densities.index(lines_per_mm)
        else:
            default_map = {600: 0, 1200: 1, 1800: 2}
            if lines_per_mm not in default_map:
                raise ValueError(
                    f"Grating {lines_per_mm} g/mm not found in configured gratings {self.grating_densities}."
                )
            idx = default_map[lines_per_mm]
        self.set_grating(idx)

    # -----------------------------------------------------------------------
    # Slits (registers 32 / 33)
    # -----------------------------------------------------------------------

    def get_slit_width(self, slit_id: Union[int, str] = 0) -> float:
        if not self.is_connected():
            return 0.0
        resolved_id = _normalize_slit_id(slit_id)
        try:
            with self._lock:
                steps = self._read_reg_i32(REG_READ_SLIT, wval=resolved_id)
            return float(steps) / self.slit_steps_per_um
        except Exception as exc:
            logger.debug(f"iHR320 (USB): Could not read slit {resolved_id}: {exc}")
            return 0.0

    def set_slit_width(self, width_um: float, slit_id: Union[int, str] = 0) -> None:
        if not self.is_connected():
            raise RuntimeError("iHR320 (USB): Device not connected.")
        resolved_id = _normalize_slit_id(slit_id)
        steps = round(width_um * self.slit_steps_per_um)
        logger.info(
            f"iHR320 (USB): Setting slit {resolved_id} to {width_um:.1f} µm ({steps} steps)"
        )
        with self._lock:
            self._write_reg_i32(REG_WRITE_SLIT, steps, wval=resolved_id)
        self.wait_until_ready()

    # -----------------------------------------------------------------------
    # Mirrors (registers 40 / 41)
    # -----------------------------------------------------------------------

    def get_mirror(self, port: str = "entrance") -> str:
        if not self.is_connected():
            return "direct"
        mirror_id = _ENTRANCE_MIRROR if "entrance" in port.lower() else _EXIT_MIRROR
        with self._lock:
            val = self._read_reg_i32(REG_READ_MIRROR, wval=mirror_id)
        return "side" if val != 0 else "direct"

    def set_mirror(self, port: str = "entrance", position: str = "direct") -> None:
        if not self.is_connected():
            raise RuntimeError("iHR320 (USB): Device not connected.")
        port_norm = port.lower().strip()
        pos_norm = position.lower().strip()
        mirror_id = _ENTRANCE_MIRROR if "entrance" in port_norm else _EXIT_MIRROR
        mirror_pos = _MIRROR_FRONT if pos_norm in ("direct", "front", "axial") else _MIRROR_SIDE
        logger.info(f"iHR320 (USB): Moving {port_norm} mirror to {pos_norm} ({mirror_pos})")
        with self._lock:
            self._write_reg_i32(REG_WRITE_MIRROR, mirror_pos, wval=mirror_id)
        self.wait_until_ready()

    # -----------------------------------------------------------------------
    # Spectrum & Info
    # -----------------------------------------------------------------------

    def acquire_spectrum(self) -> Tuple[np.ndarray, np.ndarray]:
        raise NotImplementedError(
            "Use AndorCamera for acquisition. The iHR320 is for wavelength control only."
        )

    def get_info(self) -> Dict[str, Any]:
        return {
            "model": "Horiba iHR320 (Native USB)",
            "vid_pid": f"{self._vid:04X}:{self._pid:04X}",
            "firmware": self._fw_version,
            "connected": self.is_connected(),
            "wavelength": self._center_wavelength,
            "grating": self._grating_idx,
        }
