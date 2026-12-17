# MicroPL - Micro- & Macro-Photoluminescence Automation System

A comprehensive automation system for micro- and macro-photoluminescence (µPL / macro-PL) measurements, featuring hardware abstraction, automated scanning/sequencing workflows, experiment profile persistence, and a PyQt6 graphical interface.

## Screenshots

### Acquisition & Live Equipment Sidebar
![Acquisition Tab](docs/images/acquisition.png)

### Automation, Power Calibration & Custom Sequences
![Automation Tab](docs/images/automation.png)

### Hardware Setup & Presets
![Setup Tab](docs/images/setup.png)

## Core Hardware Supported

This system supports configurable optical bench presets (`IR micro PL - iDus Si`, `IR micro PL - iDus InGaAs 1024`, `IR micro PL - iDus InGaAs 512`, `Macro PL - iDus Si`) and can be extended dynamically via `src/micropl/config/default.yaml` or the **⚙ Setup** tab (`+` / `-` configuration dialogs for cameras, monochromators, and accessories):

- **Monochromators**:
  - **Horiba iHR320** (`horiba_usb`): Motorized turret gratings, wavelength, slits, and mirrors via native USB (`PyUSB` + `libusb-package`; no Horiba SDK required).
  - **Horiba FHR640** (`horiba_serial`): Automated wavelength and manual grating selection via RS232/USB-Serial.
- **Cameras**:
  - **Andor iDus Si (DU420_BR,DD)** / **iDus InGaAs (DU491_17 / DU490_17)**: Spectroscopy cameras via Andor SDK2 (`andor_camera`).
  - **Andor Luca (Luc285_MONO)**: Sample visualization camera for alignment.
- **Stages & Optical Control**:
  - **Thorlabs KDC101 Rotation Stages** (`PRM1-Z8`): Excitation **Polarizer**, **Half-Wave Plate 1 (`hwp1`)**, and **Half-Wave Plate 2 (`hwp2`)**.
  - **Thorlabs KDC101 Linear Stages** (`MTS50-Z8`): **Stage X** and **Stage Y** for sample translation and 2D spatial mapping (with inverted-axis support, cryostat center homing, and software zero offsets).
  - **TTL Shutter**: Controlled via KDC101 digital output (`shutter` linked to `polarizer`).
- **Power Meter**: **Thorlabs PM100** (`pm100`) over VISA/USB for automated power calibration.

## Features

- **Hardware Abstraction & Background Polling**: Multi-threaded `HardwareService` (`HardwareWorker` + `CameraWorker`) polls sensors, stages, cameras, and monochromators without blocking the UI.
- **Automated Series & Custom Sequences**:
  - **Laser Heating**: Time-resolved heating cycles at calibrated laser powers with configurable cooldowns and periodic background refreshes.
  - **Power Series**: Sweeps excitation power over calibrated polarizer angles.
  - **Polarization**: Sweeps HWP1/HWP2 or polarizer angles (with shortest-path modulo-360° stage motion) using either a configured **Camera** or **Power Meter** (`pm100`) detector, with optional Wide Spectrum acquisition for camera sweeps.
  - **Wide Spectrum (Step-and-Glue Stitching)**: Automatically steps the monochromator across wide spectral ranges (`nm`, `meV`, or `cm⁻¹` bounds) with configurable overlap, edge trimming, per-window shutter background subtraction, and merged/individual CSV export — standalone or enabled inside Laser Heating, Power Series, Polarization, Mapping, and Custom sequences.
  - **XY Mapping**: Automated 2D scans over **Rectangle**, **Circle**, or **Quarter Circle** geometries with interactive scan-grid preview.
  - **Custom Sequence Editor**: Drag-and-drop sequence table with loop unrolling, stage moves, shutter control, power control, wait steps, Wide Spectrum steps, and custom spectrum prefixes.
  - **Sequence & Calibration Import/Export**: Save and reload polarizer-power calibration tables and automation sequences as JSON (`~/.micropl/sequences/`).
- **Experiment Profile Persistence (`File -> Load/Save Configuration`, `File -> Profiles`)**: Save and reload named experiment profiles (`~/.micropl/profiles/*.yaml` or custom `.yaml`/`.json` paths) capturing hardware settings, polarizer calibrations, sidebar states, live-view preferences, plot colormaps, and automation sequences. Matching already-connected hardware remains connected; conflicting connected devices trigger an explicit prompt.
- **Wavelength Calibration & Conversion**: Grating-equation physical calibration model (`src/micropl/core/calibration.py`) supporting nm, eV/meV, and pixel coordinates per spectrometer geometry.
- **Real-Time Acquisition & Measurement Monitor**: PyQtGraph live 2D/1D views, background subtraction, laser-spot marker tools, folder-organized **Sequence History** (`HistoryTree`), 2D heatmaps, interactive XY spatial scatter maps, and an interactive **Polar Plot** (with `1× (Polarizer)` / `2× (HWP)` angle scaling, calibrated polarization offset presets, multi-file color-coded overlay, zoom preservation, and power-meter CSV import/export).
- **Structured Data Output**: CSV spectrum and polarization-power export with metadata headers (exposure, cooler temperature, grating, center wavelength, power, HWP/polarizer angles, stage coordinates, objective lens including `None` for macro-PL).

## Architecture Overview

- **`src/micropl/hardware/`**: Strictly typed hardware drivers (`andor_camera.py`, `horiba_usb.py`, `horiba_serial.py`, `kdc101.py`, `pm100.py`), factory, and `HardwareManager`.
- **`src/micropl/core/`**: Physics calibration (`calibration.py`), step-and-glue spectral stitching (`stitching.py`), background-subtracted acquisition helpers (`measurement.py`), CSV/metadata saving (`data_manager.py`), worker threads (`hardware_service.py`), and profile persistence (`profile.py`).
- **`src/micropl/gui/`**: PyQt6 interface including `MainWindow`, `LiveView`, `MeasurementPanel`, `SetupTab`, `EquipmentSidebar`, `plot.py`, and the modular `gui/automation/` package (`helpers.py`, `widgets.py`, `workers.py`, `calibration_section.py`, `heating_tab.py`, `power_tab.py`, `polarization_tab.py`, `mapping_tab.py`, `stitching_tab.py`, `custom_sequence.py`, `panel.py`).
- **`src/micropl/config/`**: Default setup YAML configuration (`default.yaml`).
- **`src/micropl/qt.py`**: Unified PyQt6 binding layer with macOS bundled Qt plugin handling and offscreen/minimal test support.

## Installation & Development

### 1. Requirements

- Python 3.9 – 3.12 (tested with Python 3.11 / 3.12)
- **Andor SDK2** & **Thorlabs Kinesis** (on Windows lab workstation for physical camera/stage control)
- **`pyusb` + `libusb-package`** and **WinUSB** bound via Zadig on Windows (for `iHR320` native USB control; no Horiba SDK or Sentinel key required)
- Python dependencies declared in `pyproject.toml`

### 2. Setup Environment

```bash
python -m venv .venv
source .venv/bin/activate      # macOS/Linux
# .venv\Scripts\activate       # Windows
pip install -e .
```

### 3. Running the Application & Checks

```bash
# Launch GUI
micropl
# or
python -m micropl.scripts.run

# Run test suite (offscreen works headless without physical hardware)
QT_QPA_PLATFORM=offscreen pytest tests/ --no-cov -v

# Run static type checking
mypy src/micropl
```

## Help & License

See **[HELP.md](HELP.md)** for the user operation manual. Licensed under the MIT License — see [LICENSE](LICENSE).
