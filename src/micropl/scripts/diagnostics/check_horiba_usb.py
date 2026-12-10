"""
Diagnostic tool for the Horiba iHR320 native USB driver (HoribaUSBMonochromator).

No Jobin Yvon SDK and no Sentinel hardware key required.
Requires `pyusb` + `libusb-package` and (on Windows) WinUSB bound via Zadig.
"""

import logging
import time
import traceback

from micropl.hardware.horiba_usb import (
    HoribaUSBMonochromator,
    REG_READ_SLIT,
)

logging.basicConfig(level=logging.INFO)


def test_horiba_usb():
    print("\n=== Horiba iHR320 Native USB Diagnostic Tool ===")

    mono = HoribaUSBMonochromator(
        config={
            "gratings": [600, 1200, 1200],
            "force_init": False,
            "slit_steps_per_um": 0.5,
        }
    )

    # 1. Connect
    print("\n1. Connecting to iHR320 via native USB (0x0C9B:0x0101)...")
    try:
        mono.connect()
        print("   SUCCESS! Connected.")
    except Exception as exc:
        print(f"   ERROR during connection: {exc}")
        print(f"   Traceback:\n{traceback.format_exc()}")
        return

    # 2. Read current state
    print("\n2. Reading current hardware state...")
    try:
        info = mono.get_info()
        print(f"   Info: {info}")
        current_wl = mono.get_current_wavelength()
        print(f"   Current Wavelength (scaled): {current_wl:.3f} nm")
        current_grating = mono.get_grating(force_read=True)
        density = (
            mono.grating_densities[current_grating]
            if 0 <= current_grating < len(mono.grating_densities)
            else "?"
        )
        print(f"   Current Grating Index: {current_grating} ({density} g/mm)")
        for i, name in enumerate(["Front Entrance", "Side Entrance", "Front Exit", "Side Exit"]):
            try:
                raw_steps = mono._read_reg_i32(REG_READ_SLIT, wval=i)
                w_um = mono.get_slit_width(i)
                print(f"   Slit {i} ({name}): {w_um:.1f} um ({raw_steps} raw steps)")
            except Exception as slit_exc:
                print(f"   Slit {i} ({name}): unavailable ({slit_exc})")
        print(f"   Entrance Mirror: {mono.get_mirror('entrance')}")
        print(f"   Exit Mirror: {mono.get_mirror('exit')}")
    except Exception as exc:
        print(f"   ERROR reading state: {exc}")
        print(f"   Traceback:\n{traceback.format_exc()}")

    # 3. Test movements
    print("\n3. Testing hardware movements...")
    try:
        target_wl = current_wl + 1.0 if current_wl else 500.0
        print(f"\n   --- Moving wavelength from {current_wl:.3f} nm to {target_wl:.3f} nm ---")
        mono.set_center_wavelength(target_wl)
        new_wl = mono.get_current_wavelength()
        print(f"   Reached Wavelength: {new_wl:.3f} nm")

        print("\n   --- Moving back to original wavelength ---")
        mono.set_center_wavelength(current_wl)
        print(f"   Returned Wavelength: {mono.get_current_wavelength():.3f} nm")

        print("\n   --- Testing Slit Control (Front Entrance = 0) ---")
        orig_slit = mono.get_slit_width(0)
        print(f"   Setting Front Entrance Slit to 150 um (was {orig_slit:.1f} um)...")
        mono.set_slit_width(150.0, 0)
        print(f"   New Slit 0 width: {mono.get_slit_width(0):.1f} um")

        print("\n   --- Testing Mirror Control (Entrance) ---")
        orig_mirror = mono.get_mirror("entrance")
        print(f"   Current Entrance Mirror: {orig_mirror}")
        mono.set_mirror(port="entrance", position="side")
        time.sleep(0.5)
        print(f"   Moved to: {mono.get_mirror('entrance')}")
        mono.set_mirror(port="entrance", position="direct")
        print(f"   Restored to: {mono.get_mirror('entrance')}")
    except Exception as exc:
        print(f"   ERROR during movement: {exc}")
        print(f"   Traceback:\n{traceback.format_exc()}")

    # 4. Disconnect
    print("\n4. Disconnecting...")
    try:
        mono.disconnect()
        print("   Disconnected successfully.")
    except Exception as exc:
        print(f"   ERROR during disconnect: {exc}")


if __name__ == "__main__":
    test_horiba_usb()
