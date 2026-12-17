"""
Main window and application entry point for MicroPL GUI.
"""

import sys
import logging
import time
import threading
from pathlib import Path
from typing import Any, Dict, Optional, cast
from .. import __version__
from ..qt import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QTabWidget, QStatusBar, Qt, QAction, QSplitter,
    QSizePolicy, QLabel, QMessageBox, QTimer,
    QFileDialog, QInputDialog, QDesktopServices, QUrl, QKeySequence, QMenu,
    apply_light_theme, pyqtSignal, pyqtSlot
)

from .automation_panel import AutomationPanel
from .measurement_panel import MeasurementPanel
from .live_view import LiveView
from .setup_tab import SetupTab
from .equipment_sidebar import EquipmentSidebar
from .monochromator_panel import MonochromatorPanel

from ..core.profile import ProfileManager
from ..hardware.manager import HardwareManager
from ..hardware.base import Spectrometer

from .log_viewer import QtLogHandler, LogViewerDialog

logger = logging.getLogger(__name__)


class MainWindow(QMainWindow):
    """Main application window for MicroPL."""

    sig_connect_all_failed = pyqtSignal(str)
    sig_connect_all_finished = pyqtSignal(str)

    def __init__(self, splash=None):
        super().__init__()

        self.setWindowTitle("MicroPL - Micro-Photoluminescence Automation")
        self.setGeometry(100, 100, 1400, 900)

        if splash: splash.set_progress(10, "Initializing Logging Engine...")
        # Initialize Logging Bridge
        self.log_handler = QtLogHandler()
        self.log_handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
        self.log_dialog = LogViewerDialog(self)
        self.log_handler.signaler.log_ready.connect(self.log_dialog.append_log)
        logging.getLogger().addHandler(self.log_handler)

        if splash: splash.set_progress(20, "Starting Hardware Service Processes...")
        self.hw = HardwareManager()
        self.profile_manager = ProfileManager()
        self.hw.service.start() # Start the background hardware service
        
        self._init_ui(splash)
        
        if splash: splash.set_progress(90, "Loading Menus & Status Bar...")
        self._init_menubar()
        self.sig_connect_all_failed.connect(self._on_connect_all_failed)
        self.sig_connect_all_finished.connect(self._on_connect_all_finished)
        self._init_statusbar()

        if splash: splash.set_progress(100, "Ready.")
        logger.info("Main window initialized")

    def show_logs(self):
        """Show the non-blocking log viewer dialog."""
        self.log_dialog.show()
        self.log_dialog.raise_()
        self.log_dialog.activateWindow()

    def closeEvent(self, event):
        """Handle application closure and stop background threads."""
        logger.info("Closing application...")
        if hasattr(self.hw, '_service') and self.hw._service:
            self.hw.service.stop()
        self.disconnect_hardware()
        from .plot import PlotWidget, ImagePlotWidget, SpatialMapWidget
        for plot_widget in self.findChildren((PlotWidget, ImagePlotWidget, SpatialMapWidget)):
            if isinstance(plot_widget, (PlotWidget, ImagePlotWidget, SpatialMapWidget)):
                plot_widget.cleanup()
        logging.getLogger().removeHandler(self.log_handler)
        self.log_handler.close()
        self.log_dialog.hide()
        event.accept()

    def _init_ui(self, splash=None):
        """Initialize the user interface."""
        if splash: splash.set_progress(30, "Setting up Main Window Layout...")
        # Create main splitter for left/right layout
        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.setCentralWidget(splitter)

        # Left side: Tabs
        self.tabs = QTabWidget()
        
        # Create panels
        if splash: splash.set_progress(40, "Loading Automation UI...")
        self.automation_panel = AutomationPanel()
        
        if splash: splash.set_progress(50, "Loading Measurement UI...")
        self.measurement_panel = MeasurementPanel()
        
        if splash: splash.set_progress(60, "Loading Live View...")
        self.live_view = LiveView()
        
        if splash: splash.set_progress(65, "Loading Hardware Setup Tab...")
        self.setup_tab = SetupTab(self.hw)
        self.setup_tab.hw_config_changed.connect(self._on_hw_config_changed)


        splitter.addWidget(self.tabs)

        if splash: splash.set_progress(70, "Loading Equipment Sidebar...")
        # The sidebar now automatically manages panel creation based on active config
        self.equipment_sidebar = EquipmentSidebar(self.hw)

        # Build the Acquisition tab layout: [live_view | horizontal splitter | {sidebar + cameras}]
        # Using a horizontal splitter between the main view and the right column
        acq_main_splitter = QSplitter(Qt.Orientation.Horizontal)
        acq_main_splitter.setHandleWidth(6)
        acq_main_splitter.setStyleSheet("QSplitter::handle { background-color: #e0e0e0; }")
        
        # Left: Main Live View area
        acq_main_splitter.addWidget(self.live_view)

        # Right: Control Column (Equipment + Cameras)
        # Using a vertical splitter so user can adjust height of each section
        right_splitter = QSplitter(Qt.Orientation.Vertical)
        right_splitter.setHandleWidth(10)
        right_splitter.setChildrenCollapsible(False)
        right_splitter.setStyleSheet(
            "QSplitter::handle { background-color: #9e9e9e; border-radius: 2px; }"
            "QSplitter::handle:hover { background-color: #757575; }"
        )
        right_splitter.setMinimumWidth(370) # Spacious width + scrollbar buffer
        right_splitter.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
        
        # 1. Equipment Section
        eq_container = QWidget()
        eq_layout = QVBoxLayout(eq_container)
        eq_layout.setContentsMargins(0, 5, 0, 0)
        eq_layout.setSpacing(5)
        
        eq_title = QLabel("INSTRUMENTS")
        eq_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        eq_title.setStyleSheet("font-weight: bold; color: white; background-color: #fd7e14; font-size: 10px; letter-spacing: 1px; padding: 4px 6px; border-radius: 4px;")
        eq_layout.addWidget(eq_title)
        eq_layout.addWidget(self.equipment_sidebar)
        
        right_splitter.addWidget(eq_container)

        # 2. Camera Section
        cam_container = QWidget()
        cam_layout = QVBoxLayout(cam_container)
        cam_layout.setContentsMargins(0, 5, 0, 0)
        cam_layout.setSpacing(5)
        
        cam_title = QLabel("CAMERAS")
        cam_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cam_title.setStyleSheet("font-weight: bold; color: white; background-color: #007bff; font-size: 10px; letter-spacing: 1px; padding: 4px 6px; border-radius: 4px;")
        cam_layout.addWidget(cam_title)
        cam_layout.addWidget(self.live_view.camera_scroll)
        
        right_splitter.addWidget(cam_container)
        
        # Set initial stretches for the vertical splitter
        right_splitter.setStretchFactor(0, 2)
        right_splitter.setStretchFactor(1, 1)

        # Add the vertical splitter to the main horizontal splitter
        acq_main_splitter.addWidget(right_splitter)
        
        # Set stretches for the horizontal splitter (LiveView expands, Sidebar stays compact)
        acq_main_splitter.setStretchFactor(0, 1)
        acq_main_splitter.setStretchFactor(1, 0)
        
        # Force the splitter to a very spacious minimum position + scrollbar buffer
        acq_main_splitter.setSizes([10000, 370])
        
        # Make the main splitter the widget for the Acquisition tab
        acq_widget = acq_main_splitter

        # Instead of reparenting which shifts indices, insert the composed widget
        # and then add the other tabs. We'll rebuild the tabs array from scratch here:
        self.tabs.clear()
        self.tabs.addTab(acq_widget, "Acquisition")
        self.tabs.addTab(self.automation_panel, "Automation")
        self.tabs.addTab(self.measurement_panel, "Measurement")
        self.tabs.addTab(self.setup_tab, "⚙ Setup")
        self.tabs.setCurrentIndex(0)

        # --- SIGNAL CONNECTIONS (INTER-PANEL) ---
        # 1. Automation -> Measurement Monitor
        self.automation_panel.sequence_started.connect(self.measurement_panel.on_sequence_started)
        self.automation_panel.step_progress.connect(self.measurement_panel.on_step_progress)
        self.automation_panel.measurement_ready.connect(self.measurement_panel.on_measurement_ready)
        self.automation_panel.sequence_finished.connect(self.measurement_panel.on_sequence_finished)
        
        # 2. LiveView -> Measurement Monitor
        # (Allows monitoring even if sequence is started from the pop-up/LiveView workflow)
        self.live_view.sequence_started.connect(self.measurement_panel.on_sequence_started)
        self.live_view.step_progress.connect(self.measurement_panel.on_step_progress)
        self.live_view.measurement_ready.connect(self.measurement_panel.on_measurement_ready)
        self.live_view.sequence_finished.connect(self.measurement_panel.on_sequence_finished)
        
        # 3. Measurement Monitor -> Automation/LiveView (Abort)
        self.measurement_panel.stop_requested.connect(self.automation_panel.stop_sequence)
        self.measurement_panel.stop_requested.connect(self.live_view.stop_sequence)
        self.measurement_panel.pause_requested.connect(self.live_view.pause_sequence)
        self.measurement_panel.resume_requested.connect(self.live_view.resume_sequence)
        self.measurement_panel.abort_requested.connect(self.live_view.stop_sequence)


    def _on_hw_config_changed(self):
        """Called when the Setup Tab applies new hardware config."""
        logger.info("Hardware config changed — rebuilding UI.")

        # Refresh camera strip in LiveView (EquipmentSidebar rebuilds via hw.service.hw_config_changed)
        self.live_view.rebuild_camera_strip()

    def _init_menubar(self):
        """Initialize the menu bar."""
        menubar = self.menuBar()
        if menubar is None:
            return
            
        # File menu
        file_menu = menubar.addMenu("File")
        if file_menu is not None:
            load_config_action = QAction("Load Configuration...", self)
            load_config_action.setShortcut(QKeySequence.StandardKey.Open)
            load_config_action.triggered.connect(lambda: self.load_configuration())
            file_menu.addAction(load_config_action)

            save_config_action = QAction("Save Configuration...", self)
            save_config_action.setShortcut(QKeySequence.StandardKey.Save)
            save_config_action.triggered.connect(lambda: self.save_configuration())
            file_menu.addAction(save_config_action)

            self.profiles_menu = QMenu("Profiles", self)
            file_menu.addMenu(self.profiles_menu)
            self._rebuild_profiles_menu()

            file_menu.addSeparator()

            exit_action = QAction("Exit", self)
            exit_action.triggered.connect(self.close)
            file_menu.addAction(exit_action)

        # Hardware menu
        hardware_menu = menubar.addMenu("Hardware")
        if hardware_menu is not None:
            self.connect_action = QAction("Connect All", self)
            self.connect_action.triggered.connect(self.connect_hardware)
            hardware_menu.addAction(self.connect_action)

            self.disconnect_action = QAction("Disconnect All", self)
            self.disconnect_action.triggered.connect(self.disconnect_hardware)
            hardware_menu.addAction(self.disconnect_action)

            hardware_menu.addSeparator()
            setup_action = QAction("Hardware Setup...", self)
            setup_action.triggered.connect(lambda: self.tabs.setCurrentWidget(self.setup_tab))
            hardware_menu.addAction(setup_action)

        # Help menu
        help_menu = menubar.addMenu("Help")
        if help_menu is not None:
            about_action = QAction("About", self)
            about_action.triggered.connect(self.show_about)
            help_menu.addAction(about_action)

    def _init_statusbar(self):
        """Initialize the status bar."""
        self.statusbar = QStatusBar()
        self.setStatusBar(self.statusbar)
        self.statusbar.showMessage("Ready")

    def _rebuild_profiles_menu(self) -> None:
        """Populate the File -> Profiles submenu from saved profile files."""
        if not hasattr(self, "profiles_menu") or self.profiles_menu is None:
            return
        self.profiles_menu.clear()

        profiles = self.profile_manager.list_profiles()
        if profiles:
            for profile_path in profiles:
                action = self.profiles_menu.addAction(profile_path.stem)
                if action is not None:
                    action.setToolTip(str(profile_path))
                    action.triggered.connect(
                        lambda checked=False, p=str(profile_path): self.load_configuration(p)
                    )
        else:
            empty_action = self.profiles_menu.addAction("(No saved profiles)")
            if empty_action is not None:
                empty_action.setEnabled(False)

        self.profiles_menu.addSeparator()

        save_as_action = self.profiles_menu.addAction("Save Profile As...")
        if save_as_action is not None:
            save_as_action.triggered.connect(self.save_named_profile)

        delete_action = self.profiles_menu.addAction("Delete Profile...")
        if delete_action is not None:
            delete_action.setEnabled(bool(profiles))
            delete_action.triggered.connect(self.delete_named_profile)

        open_dir_action = self.profiles_menu.addAction("Open Profiles Folder")
        if open_dir_action is not None:
            open_dir_action.triggered.connect(self.open_profiles_folder)

    def capture_profile_data(self, profile_name: Optional[str] = None) -> Dict[str, Any]:
        """Collect complete hardware, calibration, LiveView, and Automation state."""
        return self.profile_manager.build_profile_payload(
            self.hw,
            live_view_state=self.live_view.export_state(),
            accessories_ui_state=self.equipment_sidebar.export_state(),
            automation_state=self.automation_panel.export_state(),
            profile_name=profile_name,
        )

    def apply_profile_data(self, profile_data: Dict[str, Any], prompt_on_conflict: bool = True) -> bool:
        """Apply loaded profile state cleanly across hardware config and UI panels."""
        apply_hw = "hardware" in profile_data or "acquisition" in profile_data or "paths" in profile_data
        conflicts = (
            self.profile_manager.detect_hardware_conflicts(self.hw, profile_data)
            if "hardware" in profile_data
            else []
        )

        if conflicts and prompt_on_conflict:
            conflict_lines = "\n".join(f" - {c.name} ({c.reason})" for c in conflicts)
            msg = QMessageBox(self)
            msg.setIcon(QMessageBox.Icon.Warning)
            msg.setWindowTitle("Connected Hardware Conflict")
            msg.setText(
                "This profile disables or changes connection settings for currently connected hardware:"
            )
            msg.setInformativeText(
                f"{conflict_lines}\n\n"
                "Choose whether to disconnect affected devices and apply the full profile, "
                "or load only UI/calibration/sequences while keeping current hardware untouched."
            )
            btn_full = msg.addButton("Disconnect Affected && Apply All", QMessageBox.ButtonRole.AcceptRole)
            btn_ui_only = msg.addButton("Load UI && Sequences Only", QMessageBox.ButtonRole.ActionRole)
            msg.addButton(QMessageBox.StandardButton.Cancel)
            msg.setDefaultButton(btn_full)
            msg.exec()

            clicked = msg.clickedButton()
            if clicked == btn_full:
                apply_hw = True
            elif clicked == btn_ui_only:
                apply_hw = False
            else:
                return False

        if apply_hw:
            self.profile_manager.apply_hardware_config(
                self.hw,
                profile_data,
                disconnect_conflicts=True,
            )
            self.setup_tab.refresh_from_config()
            self._on_hw_config_changed()
            if self.hw.service:
                self.hw.service.hw_config_changed.emit()

        # Calibration state
        cal_data = profile_data.get("calibration")
        if isinstance(cal_data, dict):
            if "pixel_deviation" in cal_data:
                pix_dev = float(cal_data["pixel_deviation"])
                self.hw.pixel_deviation = pix_dev
                self.live_view.pixel_dev_box.blockSignals(True)
                self.live_view.pixel_dev_box.setValue(pix_dev)
                self.live_view.pixel_dev_box.blockSignals(False)
            if "polarizer_points" in cal_data and isinstance(cal_data["polarizer_points"], list):
                self.hw.polarizer_calibration.points = [
                    dict(pt) for pt in cal_data["polarizer_points"] if isinstance(pt, dict)
                ]
                self.hw.polarizer_calibration._update_interpolation()

        # UI panels (Accessories -> LiveView -> Automation)
        if isinstance(profile_data.get("accessories_ui"), dict):
            self.equipment_sidebar.import_state(profile_data["accessories_ui"])

        if isinstance(profile_data.get("live_view"), dict):
            self.live_view.import_state(profile_data["live_view"])

        if isinstance(profile_data.get("automation"), dict):
            self.automation_panel.import_state(profile_data["automation"])
        elif isinstance(cal_data, dict) and "polarizer_points" in cal_data:
            self.automation_panel.calibration_section.populate_table_from_calibration()
            self.automation_panel._update_power_selections(select_min=False)

        return True

    def load_configuration(self, filepath: Optional[str] = None) -> bool:
        """Load configuration / experiment profile from a YAML or JSON file."""
        logger.info("Load configuration requested")
        if not filepath:
            profiles_dir = self.profile_manager.ensure_profiles_dir()
            selected_path, _ = QFileDialog.getOpenFileName(
                self,
                "Load Configuration Profile",
                str(profiles_dir),
                "Profile Files (*.yaml *.yml *.json);;All Files (*)",
            )
            if not selected_path:
                return False
            filepath = selected_path

        try:
            profile_data = self.profile_manager.load_file(filepath)
            applied = self.apply_profile_data(profile_data, prompt_on_conflict=True)
            if applied:
                profile_name = Path(filepath).stem
                self.statusbar.showMessage(f"Configuration loaded: {profile_name}")
            return applied
        except Exception as e:
            logger.error(f"Failed to load configuration from {filepath}: {e}")
            QMessageBox.critical(self, "Load Configuration Failed", f"Could not load profile:\n{e}")
            return False

    def save_configuration(self, filepath: Optional[str] = None) -> Optional[Path]:
        """Save current configuration / experiment profile to a YAML or JSON file."""
        logger.info("Save configuration requested")
        if not filepath:
            profiles_dir = self.profile_manager.ensure_profiles_dir()
            selected_path, _ = QFileDialog.getSaveFileName(
                self,
                "Save Configuration Profile",
                str(profiles_dir / "profile.yaml"),
                "YAML Profile (*.yaml *.yml);;JSON Profile (*.json)",
            )
            if not selected_path:
                return None
            filepath = selected_path

        try:
            saved_path = self.profile_manager.save_file(
                filepath,
                self.capture_profile_data(profile_name=Path(filepath).stem),
            )
            self._rebuild_profiles_menu()
            self.statusbar.showMessage(f"Configuration saved: {saved_path.name}")
            return saved_path
        except Exception as e:
            logger.error(f"Failed to save configuration to {filepath}: {e}")
            QMessageBox.critical(self, "Save Configuration Failed", f"Could not save profile:\n{e}")
            return None

    def save_named_profile(self) -> Optional[Path]:
        """Prompt for a profile name and store it inside the profiles directory."""
        name, ok = QInputDialog.getText(self, "Save Profile", "Profile name:")
        if not ok or not name.strip():
            return None
        try:
            target_path = self.profile_manager.get_profile_path(name)
            if target_path.exists():
                reply = QMessageBox.question(
                    self,
                    "Overwrite Profile",
                    f"Profile '{target_path.stem}' already exists. Overwrite it?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if reply != QMessageBox.StandardButton.Yes:
                    return None

            saved_path = self.profile_manager.save_named_profile(
                name,
                self.capture_profile_data(profile_name=name.strip()),
            )
            self._rebuild_profiles_menu()
            self.statusbar.showMessage(f"Profile saved: {saved_path.stem}")
            return saved_path
        except Exception as e:
            logger.error(f"Failed to save named profile '{name}': {e}")
            QMessageBox.critical(self, "Save Profile Failed", f"Could not save profile:\n{e}")
            return None

    def delete_named_profile(self) -> None:
        """Delete one of the saved profiles from the profiles directory."""
        profiles = self.profile_manager.list_profiles()
        if not profiles:
            return
        names = [p.stem for p in profiles]
        selected_name, ok = QInputDialog.getItem(
            self, "Delete Profile", "Select profile to delete:", names, 0, False
        )
        if not ok or not selected_name:
            return
        target = next((p for p in profiles if p.stem == selected_name), None)
        if target and self.profile_manager.delete_named_profile(target):
            self._rebuild_profiles_menu()
            self.statusbar.showMessage(f"Deleted profile: {selected_name}")

    def open_profiles_folder(self) -> None:
        """Open the profiles directory in the OS file explorer."""
        profiles_dir = self.profile_manager.ensure_profiles_dir()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(profiles_dir)))

    @pyqtSlot(str)
    def _on_connect_all_failed(self, summary: str) -> None:
        QMessageBox.warning(self, "Connect All - Connection Errors", summary)

    @pyqtSlot(str)
    def _on_connect_all_finished(self, status_msg: str) -> None:
        self.connect_action.setEnabled(True)
        self.disconnect_action.setEnabled(True)
        self.statusbar.showMessage(status_msg)

    def connect_hardware(self):
        """Connect to all hardware components from configuration in a background thread."""
        logger.info("Initializing and connecting hardware from config...")
        
        self.connect_action.setEnabled(False)
        self.disconnect_action.setEnabled(False)
        self.statusbar.showMessage("Connecting all hardware...")

        def _bg_connect():
            failures: list[str] = []
            try:
                hw_cfg = self.hw.config.get('hardware', {})

                # 1. Initialize and connect cameras from config list
                cameras_cfg = hw_cfg.get('cameras', [])
                for cam_cfg in cameras_cfg:
                    if not cam_cfg.get('enabled', False):
                        continue
                    cam_id = cam_cfg['id']
                    driver = cam_cfg.get('driver', 'andor_camera')
                    
                    QTimer.singleShot(0, lambda cid=cam_id: self.statusbar.showMessage(f"Connecting camera {cid}..."))
                    
                    card = self.live_view.camera_panels.get(cam_id)
                    if card:
                        QTimer.singleShot(0, lambda c=card: c.update_connection_state(connected=False, connecting=True))

                    try:
                        if not self.hw.get_camera(cam_id):
                            self.hw.initialize_instrument(cam_id, driver, cam_cfg)
                            logger.info(f"Initialized camera '{cam_id}' ({cam_cfg.get('name', '')})")
                        
                        cam = self.hw.get_camera(cam_id)
                        if cam:
                            cam.connect()
                            logger.info(f"Camera '{cam_id}' connected successfully")
                            
                            # Sync calibration if it's the spectroscopy camera
                            if cam_id == self.hw.get_spectroscopy_camera_id():
                                self.hw.sync_calibration_with_hardware()
                    except Exception as e:
                        logger.error(f"Failed to connect camera '{cam_id}': {e}")
                        cam_label = cam_cfg.get('name', cam_id)
                        failures.append(f"• Camera {cam_label} ({cam_id}): {e}")
                    finally:
                        self.live_view.sig_cam_connect_done.emit(cam_id)
                        if card:
                            QTimer.singleShot(0, lambda c=card: c.connect_btn.setEnabled(True))
                        
                    # SDK stabilization delay
                    time.sleep(0.5)

                # 2. Initialize and connect monochromators
                monos_cfg = hw_cfg.get('monochromators', [])
                for mono_cfg in monos_cfg:
                    if not mono_cfg.get('enabled', False):
                        continue
                    mono_id = mono_cfg['id']
                    driver = mono_cfg.get('driver', 'horiba_serial')
                    
                    QTimer.singleShot(0, lambda mid=mono_id: self.statusbar.showMessage(f"Connecting monochromator {mid} (Homing)..."))
                    
                    mono_panel: Optional[MonochromatorPanel] = None
                    for wrapper in self.equipment_sidebar._wrappers:
                        if wrapper.acc_id == 'mono':
                            mono_panel = cast(MonochromatorPanel, wrapper.content_widget)
                            break
                    if mono_panel:
                        mono_panel.sig_connect_started.emit()

                    try:
                        if not self.hw.get_instrument(mono_id):
                            self.hw.initialize_instrument(mono_id, driver, mono_cfg)
                            logger.info(f"Initialized monochromator '{mono_id}' ({mono_cfg.get('name', '')})")
                        
                        mono = cast(Spectrometer, self.hw.get_instrument(mono_id))
                        if mono:
                            mono.connect()
                            logger.info(f"Monochromator '{mono_id}' connected successfully")
                            
                            # Apply defaults post-homing
                            default_wl = float(mono_cfg.get('center_wavelength', 500.0))
                            default_slit = float(mono_cfg.get('slit_width', 100.0))
                            default_grating_idx = int(mono_cfg.get('grating_idx', 1))
                            target_unit = "nm"
                            
                            logger.info(f"Applying targets post-homing: Index {default_grating_idx} grating, {default_wl} {target_unit}, {default_slit} um slits")
                            try:
                                mono.set_grating(default_grating_idx)
                                self.hw._last_grating_idx = default_grating_idx
                                mono.set_spectral_position(default_wl, target_unit)
                                mono.set_slit_width(default_slit, slit_id=0)
                                mono.set_slit_width(default_slit, slit_id=2)
                                logger.info("Monochromator initialization and target move complete")
                            except Exception as ex:
                                logger.error(f"Failed to apply monochromator defaults: {ex}")
                    except Exception as e:
                        logger.error(f"Failed to connect monochromator '{mono_id}': {e}")
                        mono_label = mono_cfg.get('name', mono_id)
                        failures.append(f"• Monochromator {mono_label} ({mono_id}): {e}")
                    finally:
                        if mono_panel:
                            is_conn = mono.is_connected() if 'mono' in locals() and mono else False
                            mono_panel.sig_connect_finished.emit(is_conn)
                    
                    time.sleep(0.1)

                # 3. Initialize accessories from config list
                accessories_cfg = hw_cfg.get('accessories', [])
                for acc_cfg in accessories_cfg:
                    if not acc_cfg.get('enabled', False):
                        continue
                    acc_id = acc_cfg['id']
                    driver = acc_cfg.get('driver', acc_id)
                    
                    QTimer.singleShot(0, lambda aid=acc_id: self.statusbar.showMessage(f"Connecting accessory {aid}..."))
                    
                    panel_id = acc_id
                    if acc_id in ('stage_x', 'stage_y'):
                        panel_id = 'stage'
                    
                    acc_panel = None
                    for wrapper in self.equipment_sidebar._wrappers:
                        if wrapper.acc_id == panel_id:
                            acc_panel = wrapper.content_widget
                            break
                    if acc_panel:
                        QTimer.singleShot(0, lambda ap=acc_panel: setattr(ap, '_connecting', True))
                        QTimer.singleShot(0, lambda ap=acc_panel: ap.connect_btn.setEnabled(False) if hasattr(ap, 'connect_btn') else None)

                    try:
                        if not self.hw.get_instrument(acc_id):
                            self.hw.initialize_instrument(acc_id, driver, acc_cfg)
                            logger.info(f"Initialized accessory '{acc_id}' ({acc_cfg.get('name', '')})")
                        
                        acc = self.hw.get_instrument(acc_id)
                        if acc:
                            acc.connect()
                            logger.info(f"Accessory '{acc_id}' connected successfully")
                    except Exception as e:
                        logger.error(f"Failed to connect accessory '{acc_id}': {e}")
                        acc_label = acc_cfg.get('name', acc_id)
                        failures.append(f"• {acc_label} ({acc_id}): {e}")
                    finally:
                        if acc_panel:
                            QTimer.singleShot(0, lambda ap=acc_panel: setattr(ap, '_connecting', False))
                            QTimer.singleShot(0, lambda ap=acc_panel: ap.connect_btn.setEnabled(True) if hasattr(ap, 'connect_btn') else None)
                    
                    time.sleep(0.1)

            except Exception as e:
                logger.error(f"Error in background connection thread: {e}")
                failures.append(f"• Unexpected error: {e}")
            finally:
                if failures:
                    self.sig_connect_all_finished.emit("Hardware connected with errors")
                    summary = "The following devices failed to connect:\n\n" + "\n".join(failures)
                    self.sig_connect_all_failed.emit(summary)
                else:
                    self.sig_connect_all_finished.emit("Hardware connected")

        threading.Thread(target=_bg_connect, daemon=True).start()

    def disconnect_hardware(self):
        """Disconnect from all hardware."""
        logger.info("Disconnecting hardware...")
        self.hw.disconnect_all()
        self.statusbar.showMessage("Hardware disconnected")

    def show_about(self):
        """Show about dialog."""
        QMessageBox.about(
            self,
            "About MicroPL",
            "MicroPL - Micro-Photoluminescence Automation System\n\n"
            f"Version {__version__}\n\n"
            "A comprehensive system for automated micro-PL measurements."
        )


def main(app=None, splash=None):
    """Application entry point."""
    # Setup logging if not already done by run.py
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
        )

    # Fallback if run directly without run.py
    if app is None:
        app = QApplication(sys.argv)
        apply_light_theme(app)
        
    if splash: 
        splash.set_progress(10, "Initializing Main Window...")

    # Create main window, passing splash for progress updates
    window = MainWindow(splash=splash)
    
    # Show main window and finish (hide) splash
    window.show()
    if splash:
        splash.finish(window)

    logger.info("Application started")

    # Run event loop only if not managed contextually by run.py
    if not splash:
        sys.exit(app.exec())
    return window


if __name__ == '__main__':
    main()
