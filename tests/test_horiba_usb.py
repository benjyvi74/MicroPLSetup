import struct
from unittest.mock import MagicMock, patch

from micropl.hardware import horiba_usb
from micropl.hardware.factory import create_instrument, list_available_drivers
from micropl.hardware.horiba_usb import (
    HoribaUSBMonochromator,
    REG_ERROR,
    REG_INITIALIZE,
    REG_INIT_STATUS,
    REG_IS_BUSY,
    REG_READ_MIRROR,
    REG_READ_SLIT,
    REG_READ_TURRET,
    REG_READ_WAVELENGTH,
    REG_WRITE_MIRROR,
    REG_WRITE_SLIT,
    REG_WRITE_TURRET,
    REG_WRITE_WAVELENGTH,
)
from micropl.hardware.manager import HardwareManager


class _FakeUSBDevice:
    def __init__(self):
        self.regs = {
            (REG_INIT_STATUS, 0): struct.pack("<I", 0),
            (REG_IS_BUSY, 0): struct.pack("<i", 0),
            (REG_ERROR, 0): struct.pack("<I", 0),
            (REG_READ_TURRET, 0): struct.pack("<i", 0),          # index 0 -> 600 g/mm
            (REG_READ_WAVELENGTH, 0): struct.pack("<f", 460.0),  # 460 / (600/1200) = 920.0 nm
            (REG_READ_SLIT, 0): struct.pack("<i", 20),           # 20 * 7.0 = 140 um
            (REG_READ_SLIT, 2): struct.pack("<i", 10),           # 10 * 7.0 = 70 um
            (REG_READ_MIRROR, 0): struct.pack("<i", 0),
            (REG_READ_MIRROR, 1): struct.pack("<i", 1),
        }
        self.writes = []
        self.configured = False

    def is_kernel_driver_active(self, intf):
        return False

    def set_configuration(self):
        self.configured = True

    def ctrl_transfer(self, bmRequestType, bRequest, wValue=0, wIndex=0, data_or_wLength=None, timeout=2000):
        # FW descriptor string request
        if bmRequestType == 0x80 and bRequest == 6:
            payload = "iHR VER 1.4.08".encode("utf-16-le")
            return bytes([len(payload) + 2, 3]) + payload

        if bmRequestType == 0xC0 and bRequest == 0xB3:
            return self.regs.get((wIndex, wValue), struct.pack("<I", 0))

        if bmRequestType == 0x40 and bRequest == 0xB3:
            raw = bytes(data_or_wLength) if data_or_wLength else b""
            self.writes.append((wIndex, wValue, raw))
            if wIndex == REG_WRITE_WAVELENGTH and len(raw) == 4:
                self.regs[(REG_READ_WAVELENGTH, 0)] = raw
            elif wIndex == REG_WRITE_TURRET and len(raw) == 4:
                self.regs[(REG_READ_TURRET, 0)] = raw
            elif wIndex == REG_WRITE_SLIT and len(raw) == 4:
                self.regs[(REG_READ_SLIT, wValue)] = raw
            elif wIndex == REG_INITIALIZE:
                self.regs[(REG_INIT_STATUS, 0)] = struct.pack("<I", 0)
            elif wIndex == REG_WRITE_MIRROR and len(raw) == 4:
                self.regs[(REG_READ_MIRROR, wValue)] = raw
            return 0

        raise AssertionError(f"Unexpected ctrl_transfer: {bmRequestType:#x} {bRequest:#x}")


def test_horiba_usb_factory_and_manager_registration():
    assert "horiba_usb" in list_available_drivers()
    inst = create_instrument("horiba_usb", {"gratings": [600, 1200, 1200]})
    assert isinstance(inst, HoribaUSBMonochromator)

    HardwareManager._instance = None
    hw = HardwareManager()
    assert hw.mono_has_turret("mono_0") is False
    hw.apply_preset_by_name("Macro PL - iDus Si")
    assert hw.mono_has_turret("mono_1") is True
    mono = hw.initialize_instrument("mono_1", "horiba_usb")
    assert hw.monochromators["mono_1"] is mono


def test_horiba_usb_protocol_wavelength_turret_slits_mirrors(monkeypatch):
    fake_dev = _FakeUSBDevice()
    fake_usb_mod = MagicMock()
    monkeypatch.setattr(horiba_usb, "_USB_AVAILABLE", True)
    monkeypatch.setattr(horiba_usb, "usb", fake_usb_mod)

    mono = HoribaUSBMonochromator(
        config={
            "gratings": [600, 1200, 1200],
            "slit_steps_per_um": 1.0 / 7.0,
            "poll_interval_ms": 1.0,
        }
    )
    monkeypatch.setattr(mono, "_find_usb_device", lambda: fake_dev)

    mono.connect()
    assert mono.is_connected() is True
    assert mono._fw_version == "iHR VER 1.4.08"
    assert mono.get_grating(force_read=True) == 0
    assert mono.get_current_wavelength() == 920.0

    # On 600 g/mm (index 0), target 800 nm sends 400.0 nm to firmware
    mono.set_center_wavelength(800.0)
    last_wl_write = [w for w in fake_dev.writes if w[0] == REG_WRITE_WAVELENGTH][-1]
    assert struct.unpack("<f", last_wl_write[2])[0] == 400.0
    assert mono.get_current_wavelength() == 800.0

    # Switch to 1200 g/mm (index 1) via set_grating_by_density (writes register 17, NOT 41)
    mono.set_grating_by_density(1200)
    last_turret_write = [w for w in fake_dev.writes if w[0] == REG_WRITE_TURRET][-1]
    assert struct.unpack("<i", last_turret_write[2])[0] == 1
    assert mono.get_grating(force_read=True) == 1

    # On 1200 g/mm, target 750 nm sends 750.0 nm directly
    mono.set_center_wavelength(750.0)
    last_wl_write = [w for w in fake_dev.writes if w[0] == REG_WRITE_WAVELENGTH][-1]
    assert struct.unpack("<f", last_wl_write[2])[0] == 750.0
    assert mono.get_current_wavelength() == 750.0

    # Slits (both int and string aliases)
    assert mono.get_slit_width("entrance") == 140.0
    mono.set_slit_width(210.0, slit_id="entrance")
    last_slit_write = [w for w in fake_dev.writes if w[0] == REG_WRITE_SLIT][-1]
    assert last_slit_write[1] == 0
    assert struct.unpack("<i", last_slit_write[2])[0] == 30
    assert mono.get_slit_width(0) == 210.0

    # Mirrors (writes register 41)
    assert mono.get_mirror("entrance") == "direct"
    assert mono.get_mirror("exit") == "side"
    mono.set_mirror(port="entrance", position="side")
    assert mono.get_mirror("entrance") == "side"
    last_mirror_write = [w for w in fake_dev.writes if w[0] == REG_WRITE_MIRROR][-1]
    assert last_mirror_write[1] == 0
    assert struct.unpack("<i", last_mirror_write[2])[0] == 1

    # Already-initialized device should not receive REG_INITIALIZE when force_init=False
    assert not any(w[0] == REG_INITIALIZE for w in fake_dev.writes)

    mono.disconnect()
    assert mono.is_connected() is False


def test_horiba_usb_auto_initializes_from_0xE0(monkeypatch):
    fake_dev = _FakeUSBDevice()
    fake_dev.regs[(REG_INIT_STATUS, 0)] = struct.pack("<I", 0xE0)
    fake_usb_mod = MagicMock()
    monkeypatch.setattr(horiba_usb, "_USB_AVAILABLE", True)
    monkeypatch.setattr(horiba_usb, "usb", fake_usb_mod)

    mono = HoribaUSBMonochromator(config={"poll_interval_ms": 1.0})
    monkeypatch.setattr(mono, "_find_usb_device", lambda: fake_dev)

    mono.connect()
    assert mono.is_connected() is True
    assert any(w[0] == REG_INITIALIZE for w in fake_dev.writes)
    mono.disconnect()


def test_horiba_slit_steps_per_um_legacy_aliases():
    from micropl.hardware.horiba_serial import HoribaSerialMonochromator

    assert HoribaUSBMonochromator({"slit_steps_per_um": 0.5}).slit_steps_per_um == 0.5
    assert HoribaUSBMonochromator({"steps_per_um": 0.25}).slit_steps_per_um == 0.25
    assert HoribaUSBMonochromator({"slit_step_um": 7.0}).slit_steps_per_um == 1.0 / 7.0
    assert HoribaSerialMonochromator({"slit_steps_per_um": 0.5}).slit_steps_per_um == 0.5
    assert HoribaSerialMonochromator({"steps_per_um": 0.25}).slit_steps_per_um == 0.25


def test_monochromator_panel_grating_blaze_tooltips():
    from micropl.gui.monochromator_panel import MonochromatorPanel
    from micropl.qt import QApplication, Qt

    app = QApplication.instance() or QApplication([])
    HardwareManager._instance = None
    hw = HardwareManager()
    hw.apply_preset_by_name("Macro PL - iDus Si")
    hw.active_monochromator_id = "mono_1"
    panel = MonochromatorPanel()
    try:
        # mono_1 (iHR320) has grating_idx=1 and blazes [630, 1000, 400]
        assert panel.grating_combo.toolTip() == "Blaze: 1000 nm"
        assert panel.grating_combo.itemData(0, Qt.ItemDataRole.ToolTipRole) == "Blaze: 630 nm"
        assert panel.grating_combo.itemData(2, Qt.ItemDataRole.ToolTipRole) == "Blaze: 400 nm"

        panel.grating_combo.setCurrentIndex(0)
        assert panel.grating_combo.toolTip() == "Blaze: 630 nm"
        panel.grating_combo.setCurrentIndex(2)
        assert panel.grating_combo.toolTip() == "Blaze: 400 nm"
    finally:
        panel.close()
        panel.deleteLater()
        app.processEvents()
