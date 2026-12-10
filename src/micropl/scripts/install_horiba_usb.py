"""
Offline dependency installer and USB driver checker for HoribaUSBMonochromator.

Installs `pyusb` and `libusb-package` (plus `importlib_resources`) into the
current Python environment (.venv) from `wheels/win64/` without internet access,
then checks whether libusb can detect the iHR320 (VID 0x0C9B, PID 0x0101).
"""

import subprocess
import sys
from pathlib import Path
from typing import List, Optional


def _find_wheels_dir(extra_paths: Optional[List[Path]] = None) -> Optional[Path]:
    project_root = Path(__file__).resolve().parent.parent.parent.parent
    candidates = [
        project_root / "wheels" / "win64",
        project_root / "wheels",
        Path.home() / "Desktop" / "win64",
        Path.home() / "Desktop",
        Path.home() / "Downloads",
    ]
    if extra_paths:
        candidates = extra_paths + candidates

    for directory in candidates:
        if directory.is_dir():
            has_pyusb = any(directory.glob("pyusb*.whl"))
            has_libusb = any(directory.glob("libusb_package*.whl"))
            if has_pyusb and has_libusb:
                return directory
    return None


def main() -> int:
    print(f"Active Python: {sys.executable}")

    need_install = False
    try:
        import usb.core  # type: ignore  # noqa: F401
        import libusb_package  # type: ignore  # noqa: F401
        print("pyusb and libusb-package are already installed.")
    except ImportError:
        need_install = True

    if need_install:
        extra = [Path(arg) for arg in sys.argv[1:]]
        wheels_dir = _find_wheels_dir(extra)
        if wheels_dir is None:
            print(
                "ERROR: Could not find offline wheels for pyusb and libusb-package.\n"
                "Ensure wheels\\win64 contains:\n"
                "  - pyusb-*.whl\n"
                "  - libusb_package-*.whl\n"
                "  - importlib_resources-*.whl\n"
                "Or pass the folder path as an argument."
            )
            return 1

        print(f"Installing offline wheels from: {wheels_dir}")
        pip_check = subprocess.run([sys.executable, "-m", "pip", "--version"], capture_output=True)
        if pip_check.returncode != 0:
            subprocess.run([sys.executable, "-m", "ensurepip", "--upgrade"], check=True)

        subprocess.run(
            [
                sys.executable,
                "-m",
                "pip",
                "install",
                "--no-index",
                "--find-links",
                str(wheels_dir),
                "pyusb",
                "libusb-package",
            ],
            check=True,
        )
        print("Offline installation succeeded.")

    import libusb_package  # type: ignore
    import usb.core  # type: ignore

    backend = libusb_package.get_libusb1_backend()
    if backend is None:
        print("ERROR: libusb-1.0 backend failed to load.")
        return 1
    print(f"libusb-1.0 backend loaded: {backend}")

    dev = libusb_package.find(idVendor=0x0C9B, idProduct=0x0101)
    if dev is None:
        print(
            "\niHR320 (0x0C9B:0x0101) was NOT opened by libusb yet.\n"
            "If it is plugged in and powered on, switch its Windows driver to WinUSB using Zadig:\n"
            "  1. Run wheels\\win64\\zadig-2.9.exe as Administrator.\n"
            "  2. Menu: Options -> List All Devices.\n"
            "  3. Select 'HORIBA Scientific iHR' (USB ID: 0C9B 0101).\n"
            "  4. Choose 'WinUSB' as the target driver and click 'Replace Driver'."
        )
        return 0

    print(f"\nSUCCESS: Detected iHR320 over libusb: {dev}")
    try:
        dev.set_configuration()
        print("USB configuration OK — ready to run python -m micropl.scripts.diagnostics.check_horiba_usb!")
    except Exception as exc:
        print(
            f"Device visible, but set_configuration() raised: {exc}\n"
            "Make sure HORIBA Scientific iHR (0C9B:0101) is bound to WinUSB via Zadig\n"
            "and no other Horiba app (MonoTest / JYUSBSpectrometerConfig) is running."
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
