# MicroPL User Manual

This guide explains how to operate the Micro- & Macro-Photoluminescence (µPL / macro-PL) automation suite (`0.3.0`).

## 1. Getting Started & Hardware Setup

1. **Power On Instruments**: Ensure your spectrometer (iHR320 USB or FHR640 Serial), Andor cameras, Thorlabs KDC101 stages, and PM100 power meter are powered on.
2. **Launch Application**: Run `micropl` or `python -m micropl.scripts.run`.
3. **Select Bench Setup (Optional)**: Open the **⚙ Setup** tab to pick a preset (`IR micro PL - iDus Si`, `IR micro PL - iDus InGaAs 1024`, `IR micro PL - iDus InGaAs 512`, `Macro PL`), enable/disable instruments, or edit ports/serial numbers/calibration parameters, then click apply.
4. **Connect Hardware**: Click **Hardware -> Connect All** (`Hardware -> Disconnect All` to release devices) or connect individual instruments from the right-hand equipment sidebar.

## 2. Acquisition Tab (Live Alignment & Spectroscopy)

The **Acquisition** tab handles camera alignment, manual shots, and spectral calibration:

- **Visualisation Camera (e.g., Andor Luca)**: Adjust exposure and ROI/binning to inspect the laser spot and sample surface. Use **Detect Laser** / markers in the plot widget to track reference positions.
- **Spectroscopy Camera (e.g., iDus Si / InGaAs)**: Acquire live frames or single shots, subtract background, toggle **Pixel** vs **Spectral** display, and switch spectral units (**nm** / **meV**).
- **Right Sidebar Equipment Panels**:
  - **Monochromator**: Set center wavelength, grating (motorized turret on iHR320 waits while rotating; manual grating selection on FHR640), slit widths, and **Pixel Deviation** fine-tuning.
  - **Polarizer, HWP1, HWP2**: Move individual rotation stages or home them.
  - **Shutter & PM100**: Toggle laser shutter and read or zero calibrated laser power.
  - **XY Stage**: Jog X/Y stages, home to cryostat center (`30 mm, 34 mm` default), or click **Set Zero** to define a local software origin `(0, 0)`.

## 3. Polarizer-Power Calibration

Before running power-controlled measurements:

1. Go to the **Automation** tab -> **Polarizer-Power Calibration**.
2. Connect the **PM100 Power Meter** at the sample path and add target powers (e.g., `100 uW`, `1 mW`).
3. Click **Calibrate All** to sweep the polarizer and record the calibrated angle for each target power.
4. Save/reuse the calibration table or store it inside an Experiment Profile.

## 4. Automation Workflows

The **Automation** tab provides four built-in measurement series plus a **Custom Sequence** editor:

- **Laser Heating**: Configure measurement power, cooldown delay, background refresh interval, and heating duration/power steps.
- **Power Series**: Generate power sweeps across calibrated powers and acquire spectra automatically.
- **Polarization**: Sweep **HWP1**, **HWP2**, or polarizer angles using start/stop/step sweeps.
- **XY Mapping**: Choose **Rectangle**, **Circle**, or **Quarter Circle** scan shapes with live geometry preview; acquire spectra at every stage point.
- **Custom Sequence**: Build multi-step sequences with **Loops** (`REPEAT` blocks), drag-and-drop row reordering, **Stage Move**, **Power Control**, **Shutter**, **Wait**, and **Collect Spectrum** steps with custom filename prefixes.

Switch to the **Measurement** tab during or after a run to inspect live progress, browse acquired spectra, view 2D heatmaps, and click points on the interactive **XY Spatial Map** (with auto-scale or manual colormap limits).

## 5. Experiment Profiles & Configuration Files

Every startup loads clean defaults from `src/micropl/config/default.yaml`. To save and reuse complete experimental configurations (hardware parameters, calibration points, sidebar layout, Live View settings, plot colormaps, and automation sequences/grids):

- **Named Profiles (`File -> Profiles`)**:
  - Click **File -> Profiles -> Save Profile As...** to save into `~/.micropl/profiles/`.
  - Click any profile name under **File -> Profiles** to reload it, or use **Delete Profile...** / **Open Profiles Folder** to manage them.
- **Import / Export Files**: Use **File -> Save Configuration...** (`Ctrl+S`) and **File -> Load Configuration...** (`Ctrl+O`) to export or load standalone `.yaml` or `.json` configuration files anywhere on disk.
- **Connected Hardware Safety**: Matching already-connected devices stay connected when loading a profile. If a loaded profile disables or alters connection parameters of currently connected hardware, MicroPL prompts whether to **Disconnect & Apply**, **Keep Connected**, or **Cancel**.

## 6. Data Output

Spectra are saved as CSV files under the configured **Save Path** (defaulting to `paths.data_root` in `default.yaml`) with header metadata including acquisition timestamp, exposure time, camera temperature, grating, center wavelength, laser wavelength, objective lens, polarizer/HWP power & angles, and stage coordinates.
