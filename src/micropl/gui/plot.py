"""
Plot widgets for high-performance data visualization using PyQtGraph.
"""

import logging
from typing import Any, Dict, Optional, List
import numpy as np

from ..qt import (
    QWidget, QVBoxLayout, pyqtSignal, Qt, 
    QTableWidget, QTableWidgetItem, QFrame, QHeaderView,
    QMenu, QInputDialog, QCursor
)
import pyqtgraph as pg

logger = logging.getLogger(__name__)

# Set global PyQtGraph options for better aesthetics
pg.setConfigOption('background', 'k')  # Black background
pg.setConfigOption('foreground', 'w')  # White axes/labels
pg.setConfigOption('antialias', False) # Performance choice: False is much faster for dynamic data


def _unregister_viewbox(vb) -> None:
    """Safely unregister and close a PyQtGraph ViewBox before Qt C++ deletion."""
    if vb is None:
        return
    try:
        if vb in pg.ViewBox.AllViews:
            vb.close()
    except Exception:
        pass


def _cleanup_plot_host(host) -> None:
    """Release PyQtGraph PlotWidget/ViewBox resources cleanly on close."""
    if getattr(host, '_cleaned_up', False):
        return
    host._cleaned_up = True
    plot_item = getattr(host, '_plot_item', None)
    if plot_item is not None:
        try:
            _unregister_viewbox(plot_item.getViewBox())
        except Exception:
            pass
    pw = getattr(host, 'pw', None)
    if pw is not None:
        try:
            pw.close()
        except Exception:
            pass

MARKER_COLORS = [
    (255, 165, 0, 220),    # Orange
    (0, 220, 255, 220),    # Cyan
    (255, 80, 200, 220),   # Magenta
    (255, 225, 25, 220),   # Yellow
    (50, 230, 90, 220),    # Emerald Green
    (255, 95, 75, 220),    # Coral Red
    (180, 110, 255, 220),  # Violet
    (30, 215, 215, 220),   # Teal
]


class MarkerLine(pg.InfiniteLine):
    """
    Interactive movable marker line with dynamic coordinate label and right-click context menu.
    """
    def __init__(
        self,
        owner_plot,
        axis: str,
        index: int,
        name: str,
        pos: float,
        angle: float,
        color,
        **kwargs
    ):
        self.owner_plot = owner_plot
        self.marker_axis = axis.lower()  # 'x' or 'y'
        self.marker_index = index
        self.marker_name = name
        self.marker_color = color

        pen = pg.mkPen(color=color, width=2, style=Qt.PenStyle.DotLine)
        hover_pen = pg.mkPen(color=color, width=2.5, style=Qt.PenStyle.SolidLine)

        label_color = color[:3] if isinstance(color, (tuple, list)) else color
        label_opts = {
            'position': 0.9,
            'color': label_color,
            'fill': (20, 20, 20, 200),
            'border': pg.mkPen(color=color, width=1),
            'movable': True,
        }

        super().__init__(
            pos=pos,
            angle=angle,
            movable=True,
            pen=pen,
            hoverPen=hover_pen,
            label=f"{name}: {{value:0.2f}}",
            labelOpts=label_opts,
            **kwargs
        )

    def hoverEvent(self, ev):
        super().hoverEvent(ev)
        if not ev.isExit() and self.movable:
            ev.acceptClicks(Qt.MouseButton.RightButton)

    def mouseClickEvent(self, ev):
        if self.moving and ev.button() == Qt.MouseButton.RightButton:
            super().mouseClickEvent(ev)
            return
        if ev.button() == Qt.MouseButton.RightButton:
            ev.accept()
            pos = ev.screenPos().toPoint() if hasattr(ev, 'screenPos') else QCursor.pos()
            self._show_context_menu(pos)
        else:
            super().mouseClickEvent(ev)

    def _show_context_menu(self, screen_pos):
        menu = QMenu()
        rem_act = menu.addAction(f"Remove Marker ({self.marker_name})")

        companion = self._find_companion()
        rem_pair_act = None
        if companion is not None:
            rem_pair_act = menu.addAction(f"Remove Pair ({self.marker_name} & {companion.marker_name})")

        rename_act = menu.addAction("Rename Marker...")
        menu.addSeparator()
        clear_act = menu.addAction("Clear All Markers")

        selected = menu.exec(screen_pos)
        if selected == rem_act:
            self.owner_plot.remove_marker(self)
        elif selected == rem_pair_act and companion is not None:
            self.owner_plot.remove_marker(self)
            self.owner_plot.remove_marker(companion)
        elif selected == rename_act:
            self._prompt_rename()
        elif selected == clear_act:
            self.owner_plot.remove_markers()

    def _find_companion(self):
        """Find companion marker with same index and opposite axis if both exist."""
        opposite_axis = 'y' if self.marker_axis == 'x' else 'x'
        for m in getattr(self.owner_plot, '_markers', []):
            if (
                m is not self
                and getattr(m, 'marker_axis', None) == opposite_axis
                and getattr(m, 'marker_index', None) == self.marker_index
            ):
                return m
        return None

    def _prompt_rename(self):
        new_name, ok = QInputDialog.getText(
            None,
            "Rename Marker",
            "Marker label:",
            text=self.marker_name
        )
        if ok and new_name.strip():
            self.set_marker_name(new_name.strip())

    def set_marker_name(self, name: str):
        self.marker_name = name
        if hasattr(self, 'label') and self.label is not None:
            if "{value" in name:
                self.label.format = name
            else:
                self.label.format = f"{name}: {{value:0.2f}}"
            self.label.valueChanged()


def _calculate_marker_position(cx, cy, axis, index, existing_markers, rect):
    """Calculate an offset position to avoid overlapping previously placed markers at center."""
    span = rect.width() if axis == 'x' else rect.height()
    base = cx if axis == 'x' else cy
    if span <= 0 or np.isnan(span):
        return base

    near_center = any(
        abs(getattr(m, 'value', lambda: 0)() - base) < 0.02 * span
        for m in existing_markers
        if getattr(m, 'marker_axis', None) == axis
    )
    if near_center or index > 1:
        step = 0.04 * span
        offset = ((index - 1) % 6 + 1) * (step if index % 2 == 1 else -step)
        return base + offset
    return base


def _add_marker_to_target(owner, target_item, view_box, marker_type: str):
    """Helper to add one or more markers to target plot/image item."""
    rect = view_box.viewRect()
    cx, cy = rect.center().x(), rect.center().y()
    m_type = marker_type.lower()

    if m_type == "xy":
        x_indices = {getattr(m, 'marker_index', None) for m in owner._markers if getattr(m, 'marker_axis', None) == 'x'}
        y_indices = {getattr(m, 'marker_index', None) for m in owner._markers if getattr(m, 'marker_axis', None) == 'y'}
        pair_idx = 1
        while pair_idx in x_indices or pair_idx in y_indices:
            pair_idx += 1

        color = MARKER_COLORS[(pair_idx - 1) % len(MARKER_COLORS)]
        pos_x = _calculate_marker_position(cx, cy, 'x', pair_idx, owner._markers, rect)
        pos_y = _calculate_marker_position(cx, cy, 'y', pair_idx, owner._markers, rect)

        mx = MarkerLine(owner, axis='x', index=pair_idx, name=f"X{pair_idx}", pos=pos_x, angle=90, color=color)
        my = MarkerLine(owner, axis='y', index=pair_idx, name=f"Y{pair_idx}", pos=pos_y, angle=0, color=color)
        target_item.addItem(mx, ignoreBounds=True)
        target_item.addItem(my, ignoreBounds=True)
        owner._markers.extend([mx, my])
        return [mx, my]

    elif 'x' in m_type:
        x_indices = {getattr(m, 'marker_index', None) for m in owner._markers if getattr(m, 'marker_axis', None) == 'x'}
        idx = 1
        while idx in x_indices:
            idx += 1
        color = MARKER_COLORS[(idx - 1) % len(MARKER_COLORS)]
        pos_x = _calculate_marker_position(cx, cy, 'x', idx, owner._markers, rect)
        mx = MarkerLine(owner, axis='x', index=idx, name=f"X{idx}", pos=pos_x, angle=90, color=color)
        target_item.addItem(mx, ignoreBounds=True)
        owner._markers.append(mx)
        return [mx]

    elif 'y' in m_type:
        y_indices = {getattr(m, 'marker_index', None) for m in owner._markers if getattr(m, 'marker_axis', None) == 'y'}
        idx = 1
        while idx in y_indices:
            idx += 1
        color = MARKER_COLORS[(idx - 1) % len(MARKER_COLORS)]
        pos_y = _calculate_marker_position(cx, cy, 'y', idx, owner._markers, rect)
        my = MarkerLine(owner, axis='y', index=idx, name=f"Y{idx}", pos=pos_y, angle=0, color=color)
        target_item.addItem(my, ignoreBounds=True)
        owner._markers.append(my)
        return [my]

    return []


def detect_laser_spot(image: np.ndarray, window_radius: int = 25) -> Optional[tuple[float, float]]:
    """
    Detect the center of a bright Gaussian-like laser spot in a 2D image array with subpixel precision.
    Returns (x, y) coordinates in image pixel space, or None if no distinct spot is found.
    """
    if image is None or image.size == 0:
        return None

    data = np.asarray(image, dtype=float)
    if data.ndim != 2:
        return None

    min_val, max_val = float(np.min(data)), float(np.max(data))
    if max_val - min_val < 1e-4:
        return None

    try:
        from scipy import ndimage, optimize  # type: ignore[import-untyped]
        has_scipy = True
    except ImportError:
        has_scipy = False

    if has_scipy:
        smoothed = ndimage.gaussian_filter(data, sigma=2.0)
    else:
        smoothed = data

    x_peak_raw, y_peak_raw = np.unravel_index(np.argmax(smoothed), smoothed.shape)
    x_peak, y_peak = int(x_peak_raw), int(y_peak_raw)

    w, h = data.shape
    x0 = max(0, x_peak - window_radius)
    x1 = min(w, x_peak + window_radius + 1)
    y0 = max(0, y_peak - window_radius)
    y1 = min(h, y_peak + window_radius + 1)

    roi = data[x0:x1, y0:y1]
    bg = float(np.percentile(roi, 15))
    peak = float(np.max(roi))
    if peak <= bg + 1e-4:
        return float(x_peak), float(y_peak)

    threshold = bg + 0.25 * (peak - bg)
    sub = np.maximum(0.0, roi - threshold)

    def fit_marginal(marginal):
        coords = np.arange(len(marginal))
        total = np.sum(marginal)
        if total <= 0:
            return len(marginal) / 2.0
        com = float(np.sum(coords * marginal) / total)
        if has_scipy:
            try:
                p0 = [float(np.max(marginal)), com, max(2.0, len(marginal) / 8.0)]
                def gauss(p, x):
                    return p[0] * np.exp(-((x - p[1]) ** 2) / (2.0 * max(abs(p[2]), 0.5) ** 2))
                res, _ = optimize.leastsq(lambda p: gauss(p, coords) - marginal, p0, maxfev=60)
                if 0 <= res[1] < len(marginal):
                    return float(res[1])
            except Exception:
                pass
        return com

    dx = fit_marginal(np.sum(sub, axis=1))
    dy = fit_marginal(np.sum(sub, axis=0))
    return float(x0 + dx), float(y0 + dy)


class PlotWidget(QWidget):
    """Widget for displaying 1D plots using PyQtGraph."""

    sigMouseMoved = pyqtSignal(float, float)
    sigAutoRangeDisabled = pyqtSignal()
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self._xlabel = "X"
        self._ylabel = "Y"

        self._curve = None
        self._crosshair_enabled = True
        self._markers = [] # List of active marker items
        self._in_auto_scale = False # Flag to avoid race condition/re-entrancy in sigStateChanged
        self._init_ui()

        logger.debug("PlotWidget (PyQtGraph) initialized")

    def _init_ui(self):
        """Initialize the user interface."""
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

        # Create PyQtGraph PlotWidget
        self.pw = pg.PlotWidget()
        layout.addWidget(self.pw)

        _pi = self.pw.getPlotItem()
        assert _pi is not None
        self._plot_item = _pi
        self._plot_item.showGrid(x=True, y=True, alpha=0.3)
        
        # Performance Upgrade: 
        # Only draw min/max of data in regions with high density (when zoomed out/compressed)
        self._plot_item.setDownsampling(mode='peak', auto=True, ds=1)
        
        # Style the plot for a premium look
        self._plot_item.getAxis('left').setPen(pg.mkPen(color='w', width=1))
        self._plot_item.getAxis('bottom').setPen(pg.mkPen(color='w', width=1))

        # Crosshair lines
        marker_pen = pg.mkPen(color=(255, 160, 0, 204), width=1, style=Qt.PenStyle.DotLine)
        self.vLine = pg.InfiniteLine(angle=90, movable=False, pen=marker_pen)
        self.hLine = pg.InfiniteLine(angle=0, movable=False, pen=marker_pen)
        self._plot_item.addItem(self.vLine, ignoreBounds=True)
        self._plot_item.addItem(self.hLine, ignoreBounds=True)
        self.vLine.hide()
        self.hLine.hide()

        # Legend
        self._legend = None

        # State for robust event filtering
        self._mouse_inside = False

        # Mouse event proxy
        scene = self.pw.scene()
        if scene is not None:
            self.proxy = pg.SignalProxy(scene.sigMouseMoved, rateLimit=60, slot=self.mouseMoved)  # type: ignore[attr-defined]

        # Auto-range synchronization
        self._plot_item.vb.sigStateChanged.connect(self._check_auto_range)

    def _check_auto_range(self, vb, *args):
        """Emit signal if any axis has auto-range disabled."""
        if getattr(self, '_in_auto_scale', False):
            return
        auto_x, auto_y = vb.autoRangeEnabled()
        if not auto_x or not auto_y:
            self.sigAutoRangeDisabled.emit()

    def show_legend(self, enabled: bool):
        """Toggle plot legend."""
        if enabled:
            if self._legend is None:
                self._legend = self.pw.addLegend(offset=(30, 10))
        else:
            if self._legend is not None:
                self.pw.removeItem(self._legend)
                self._legend = None

    def plot(self, x_data, y_data, label: Optional[str] = None, clear: bool = True):
        """Plot data."""
        if clear:
            self.pw.clear()
            self._curve = None
            self._plot_item.addItem(self.vLine, ignoreBounds=True)
            self._plot_item.addItem(self.hLine, ignoreBounds=True)
            for m in self._markers:
                self._plot_item.addItem(m, ignoreBounds=True)

        pen = pg.mkPen(color='#00ffcc', width=2)
        self._curve = self.pw.plot(x_data, y_data, pen=pen, name=label)

        self._plot_item.setLabel('bottom', self._xlabel)
        self._plot_item.setLabel('left', self._ylabel)

    def update_plot(self, x_data, y_data):
        """Fast update of plot data."""
        if self._curve is None:
            self.plot(x_data, y_data)
            return
        self._curve.setData(x_data, y_data)

    def plot_multiple(self, data_series: list):
        """Plot multiple data series."""
        self.pw.clear()
        self._curve = None
        self._plot_item.addItem(self.vLine, ignoreBounds=True)
        self._plot_item.addItem(self.hLine, ignoreBounds=True)
        for m in self._markers:
            self._plot_item.addItem(m, ignoreBounds=True)
        colors = ['#00ffcc', '#ff00ff', '#ffff00', '#00ffff', '#ffffff']
        for i, (x_data, y_data, label) in enumerate(data_series):
            color = colors[i % len(colors)]
            self.pw.plot(x_data, y_data, pen=pg.mkPen(color=color, width=1.5), name=label)
        self._plot_item.setLabel('bottom', self._xlabel)
        self._plot_item.setLabel('left', self._ylabel)

    def set_labels(self, xlabel: str, ylabel: str):
        """Set axis labels."""
        self._xlabel = xlabel
        self._ylabel = ylabel
        self._plot_item.setLabel('bottom', xlabel)
        self._plot_item.setLabel('left', ylabel)

    def clear(self):
        """Clear the plot data (preserves markers)."""
        self.pw.clear()
        self._curve = None
        self._plot_item.setLabel('bottom', self._xlabel)
        self._plot_item.setLabel('left', self._ylabel)
        self._plot_item.addItem(self.vLine, ignoreBounds=True)
        self._plot_item.addItem(self.hLine, ignoreBounds=True)
        for m in self._markers:
            self._plot_item.addItem(m, ignoreBounds=True)

    def add_marker(self, type: str):
        """Add one or more movable markers to the plot."""
        return _add_marker_to_target(self, self._plot_item, self._plot_item.vb, type)

    def remove_marker(self, marker):
        """Remove a single marker."""
        if marker in self._markers:
            self._markers.remove(marker)
        self._plot_item.removeItem(marker)

    def remove_markers(self):
        """Remove all active markers."""
        for m in list(self._markers):
            self._plot_item.removeItem(m)
        self._markers = []

    def enterEvent(self, event):
        """Track mouse entry."""
        self._mouse_inside = True
        super().enterEvent(event)

    def leaveEvent(self, event):
        """Clear coordinates when mouse leaves the widget area."""
        self._mouse_inside = False
        self.vLine.hide()
        self.hLine.hide()
        self.sigMouseMoved.emit(np.nan, np.nan)
        super().leaveEvent(event)

    def mouseMoved(self, evt):
        if not self._mouse_inside:
            return
        pos = evt[0]
        if self.pw.sceneBoundingRect().contains(pos) and self._crosshair_enabled:
            mousePoint = self._plot_item.vb.mapSceneToView(pos)
            self.vLine.setPos(mousePoint.x())
            self.hLine.setPos(mousePoint.y())
            self.vLine.show()
            self.hLine.show()
            self.sigMouseMoved.emit(mousePoint.x(), mousePoint.y())
        else:
            self.vLine.hide()
            self.hLine.hide()
            self.sigMouseMoved.emit(np.nan, np.nan)

    def set_crosshair_enabled(self, enabled: bool):
        self._crosshair_enabled = enabled
        if not enabled:
            self.vLine.hide()
            self.hLine.hide()

    def set_mouse_enabled(self, x: bool, y: bool):
        """Enable/disable mouse interaction for X and Y axes."""
        self._plot_item.setMouseEnabled(x=x, y=y)

    def set_rect_mode(self, enabled: bool):
        """Toggle between Pan and Rect (Box Zoom) modes."""
        if enabled:
            self.pw.setMouseMode(pg.ViewBox.RectMode)
        else:
            self.pw.setMouseMode(pg.ViewBox.PanMode)

    def auto_scale_all(self):
        """Auto-scale both axes."""
        self._in_auto_scale = True
        try:
            self._plot_item.enableAutoRange()
            self._plot_item.autoRange()
        finally:
            self._in_auto_scale = False

    def auto_scale_x(self):
        """Auto-scale only X axis."""
        self._in_auto_scale = True
        try:
            self._plot_item.enableAutoRange(axis='x')
            self._plot_item.autoRange(axis='x')
        finally:
            self._in_auto_scale = False

    def auto_scale_y(self):
        """Auto-scale only Y axis."""
        self._in_auto_scale = True
        try:
            self._plot_item.enableAutoRange(axis='y')
            self._plot_item.autoRange(axis='y')
        finally:
            self._in_auto_scale = False

    def disable_auto_scale(self):
        """Disable auto-scaling on both axes."""
        self._plot_item.disableAutoRange()

    def cleanup(self):
        """Release PyQtGraph PlotWidget and ViewBox references cleanly."""
        _cleanup_plot_host(self)

    def closeEvent(self, event):
        self.cleanup()
        super().closeEvent(event)


class ImagePlotWidget(QWidget):
    """Widget for displaying 2D image data using PyQtGraph."""

    sigMouseMoved = pyqtSignal(float, float)
    sigAutoRangeDisabled = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._first_frame = True
        self._last_data_range = None
        self._markers = [] # List of active marker items
        self._mouse_inside = False
        self._current_colormap = "grey"
        self._init_ui()
        
        # Mouse event proxy for coordinate tracking
        self.proxy = pg.SignalProxy(self.imv.getView().scene().sigMouseMoved, rateLimit=60, slot=self.mouseMoved)
        
        logger.debug("ImagePlotWidget (PyQtGraph) initialized")

    def _init_ui(self):
        """Initialize the user interface."""
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

        self.imv = pg.ImageView(view=pg.PlotItem())
        self.imv.ui.menuBtn.hide()
        self.imv.ui.roiBtn.hide()
        
        hist = self.imv.getHistogramWidget()
        hist.axis.setWidth(60)
        
        hist.axis.mouseDoubleClickEvent = lambda ev: self.imv.autoLevels()
        hist.mouseDoubleClickEvent = lambda ev: self.imv.autoLevels()
        
        self.imv.getView().setAspectLocked(True)
        self.imv.getView().invertY(False) 
        
        pi = self.imv.getView() 
        pi.showAxis('bottom')
        pi.showAxis('left')
        
        layout.addWidget(self.imv)

        # Auto-range synchronization
        self.imv.getView().vb.sigStateChanged.connect(self._check_auto_range)

    def _check_auto_range(self, vb, *args):
        """Emit signal if any axis has auto-range disabled."""
        auto_x, auto_y = vb.autoRangeEnabled()
        if not auto_x or not auto_y:
            self.sigAutoRangeDisabled.emit()

    def enterEvent(self, event):
        """Track mouse entry."""
        self._mouse_inside = True
        super().enterEvent(event)

    def leaveEvent(self, event):
        """Clear coordinates when mouse leaves the widget area."""
        self._mouse_inside = False
        self.sigMouseMoved.emit(np.nan, np.nan)
        super().leaveEvent(event)

    def mouseMoved(self, evt):
        if not self._mouse_inside:
            return
        pos = evt[0]
        if self.imv.getView().sceneBoundingRect().contains(pos):
            mousePoint = self.imv.getView().vb.mapSceneToView(pos)
            self.sigMouseMoved.emit(mousePoint.x(), mousePoint.y())
        else:
            self.sigMouseMoved.emit(np.nan, np.nan)

    def set_mouse_enabled(self, x: bool, y: bool):
        """Enable/disable mouse interaction for X and Y axes."""
        self.imv.getView().setMouseEnabled(x=x, y=y)

    def set_aspect_locked(self, locked: bool):
        """Toggle aspect ratio locking."""
        self.imv.getView().setAspectLocked(locked)

    def imshow(self, image: np.ndarray, extent=None, auto_levels: bool = False):
        """Display 2D image."""
        do_levels = self._first_frame or auto_levels
        self.imv.setImage(image.T, autoRange=self._first_frame, autoLevels=do_levels)
        
        if extent:
            x0, x1, y0, y1 = extent
            self.imv.getImageItem().setRect(pg.QtCore.QRectF(x0, y0, x1-x0, y1-y0))
            current_range = abs(x1 - x0)
            range_changed = False
            if self._last_data_range is not None:
                range_changed = abs(current_range - self._last_data_range) / self._last_data_range > 0.5
            
            if self._first_frame or range_changed:
                # IMPORTANT: Only auto-snap to the new range if the user hasn't manually zoomed
                auto_x, auto_y = self.imv.getView().vb.autoRangeEnabled()
                if self._first_frame or (auto_x and auto_y):
                    rect = pg.QtCore.QRectF(x0, y0, x1-x0, y1-y0)
                    self.imv.getView().setRange(rect)
                
                self._last_data_range = current_range
        
        if self._first_frame:
            self._first_frame = False
            self.imv.setPredefinedGradient('inferno')
            self.imv.getView().invertY(False) 

    def set_labels(self, xlabel: str, ylabel: str):
        """Set axis labels for the image view."""
        pi = self.imv.getView()
        pi.setLabel('bottom', xlabel)
        pi.setLabel('left', ylabel)

    def set_colormap(self, colormap: str):
        """Set colormap for image display."""
        try:
            self.imv.setPredefinedGradient(colormap)
            self._current_colormap = colormap
        except Exception:
            logger.warning(f"Colormap {colormap} not found in PyQtGraph PREDEFINED_GRADIENTS")

    def clear(self):
        """Clear the image and markers."""
        self.imv.clear()
        self._first_frame = True
        self.remove_markers()

    def add_marker(self, type: str):
        """Add one or more movable markers to the image view."""
        return _add_marker_to_target(self, self.imv.getView(), self.imv.getView().vb, type)

    def remove_marker(self, marker):
        """Remove a single marker."""
        if marker in self._markers:
            self._markers.remove(marker)
        self.imv.getView().removeItem(marker)

    def remove_markers(self):
        """Remove all active markers."""
        for m in list(self._markers):
            self.imv.getView().removeItem(m)
        self._markers = []

    def auto_scale_all(self):
        """Auto-scale only intensity levels (brightness/contrast), preserving zoom."""
        self.imv.autoLevels()

    def detect_and_mark_laser(self, name_prefix: str = "Laser") -> Optional[tuple[float, float]]:
        """
        Detect a bright Gaussian-like laser spot in the current image,
        and place (or update) crosshair markers at the detected center.
        Returns (x, y) coordinates in view coordinates if detected, or None.
        """
        if self.imv.image is None or self.imv.image.size == 0:
            return None

        detected = detect_laser_spot(self.imv.image)
        if detected is None:
            return None

        px, py = detected
        # Map pixel coordinates to view coordinates (handles extent scaling if present)
        item = self.imv.getImageItem()
        pt = item.mapToParent(pg.QtCore.QPointF(px, py)) if hasattr(item, 'mapToParent') else pg.QtCore.QPointF(px, py)
        view_x, view_y = float(pt.x()), float(pt.y())

        laser_color = (255, 60, 60, 230)  # Distinct bright Laser Red
        name_x = f"{name_prefix}-X"
        name_y = f"{name_prefix}-Y"

        # Check if existing laser markers are present
        existing_lx = next((m for m in self._markers if getattr(m, 'marker_name', None) == name_x), None)
        existing_ly = next((m for m in self._markers if getattr(m, 'marker_name', None) == name_y), None)

        if existing_lx is not None and existing_ly is not None:
            existing_lx.setPos(view_x)
            existing_ly.setPos(view_y)
        else:
            # If only one exists, clean it up first
            if existing_lx is not None:
                self.remove_marker(existing_lx)
            if existing_ly is not None:
                self.remove_marker(existing_ly)

            mx = MarkerLine(self, axis='x', index=99, name=name_x, pos=view_x, angle=90, color=laser_color)
            my = MarkerLine(self, axis='y', index=99, name=name_y, pos=view_y, angle=0, color=laser_color)
            self.imv.getView().addItem(mx, ignoreBounds=True)
            self.imv.getView().addItem(my, ignoreBounds=True)
            self._markers.extend([mx, my])

        return view_x, view_y

    def cleanup(self):
        """Release PyQtGraph ImageView, Histogram ViewBox, and signal proxy cleanly."""
        if getattr(self, '_cleaned_up', False):
            return
        self._cleaned_up = True
        if getattr(self, 'proxy', None) is not None:
            try:
                self.proxy.disconnect()
            except Exception:
                pass
        imv = getattr(self, 'imv', None)
        if imv is not None:
            try:
                hist = imv.getHistogramWidget()
                if hist is not None:
                    _unregister_viewbox(getattr(hist, 'vb', None))
            except Exception:
                pass
            try:
                view = imv.getView()
                if view is not None:
                    _unregister_viewbox(view.getViewBox())
                    view.close()
            except Exception:
                pass
            try:
                imv.close()
            except Exception:
                pass

    def closeEvent(self, event):
        self.cleanup()
        super().closeEvent(event)


class CoordinateWidget(QFrame):
    """
    Reusable coordinate display widget with a consistent 1x4 table style.
    Encapsulates both the table and the decorative border frame.
    """
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(28)
        self.setMinimumWidth(180) # Allow shrinking
        self.setStyleSheet("""
            QFrame {
                border: 1px solid #999;
                background-color: #f0f0f0;
            }
        """)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        
        # Internal Table
        self.table = QTableWidget(1, 4)
        h_header = self.table.horizontalHeader()
        if h_header is not None:
            h_header.hide()
        v_header = self.table.verticalHeader()
        if v_header is not None:
            v_header.hide()
        self.table.setShowGrid(True)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.table.setRowHeight(0, 26)
        
        self.table.setStyleSheet("""
            QTableWidget {
                background-color: #f0f0f0;
                gridline-color: #999;
                font-family: monospace;
                font-size: 10px;
            }
            QTableWidget::item {
                padding: 0px;
                color: #00008b;
                font-weight: bold;
            }
        """)
        
        # Headers
        self._x_header = QTableWidgetItem(" X ")
        self._y_header = QTableWidgetItem(" Y ")
        self.table.setItem(0, 0, self._x_header)
        self.table.setItem(0, 2, self._y_header)
        self._x_header.setBackground(pg.QtGui.QColor("#ddd"))
        self._y_header.setBackground(pg.QtGui.QColor("#ddd"))
        self._x_header.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._y_header.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        
        # Values
        self._x_value = QTableWidgetItem("  ---  ")
        self._y_value = QTableWidgetItem("  ---  ")
        self.table.setItem(0, 1, self._x_value)
        self.table.setItem(0, 3, self._y_value)
        self._x_value.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        self._y_value.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
        
        # Geometry
        header = self.table.horizontalHeader()
        if header is not None:
            header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        
        layout.addWidget(self.table)

    def set_coords(self, x: float, y: float, x_fmt: str = ".3f", y_fmt: str = ".3f"):
        """Update coordinate values. Use NaN to clear."""
        if np.isnan(x) or np.isnan(y):
            self._x_value.setText("  ---  ")
            self._y_value.setText("  ---  ")
        else:
            self._x_value.setText(f" {x:{x_fmt}} ")
            self._y_value.setText(f" {y:{y_fmt}} ")

    def clear(self):
        """Force clear the coordinates."""
        self.set_coords(np.nan, np.nan)


class SpatialMapWidget(QWidget):
    """Widget for displaying 2D spatial scatter plot of measurements using PyQtGraph."""

    sigPointHovered = pyqtSignal(dict)
    sigPointClicked = pyqtSignal(dict)
    sigLevelsChanged = pyqtSignal(float, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._bg_overlay = None
        self._highlight_item = None
        self._points_data = []
        self._selected_index = -1
        self._updating_from_colorbar = False
        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)

        self.pw = pg.PlotWidget()
        layout.addWidget(self.pw)

        _pi = self.pw.getPlotItem()
        assert _pi is not None
        self._plot_item = _pi
        self._plot_item.showGrid(x=True, y=True, alpha=0.3)
        self._plot_item.setAspectLocked(True) # Keep 1:1 spatial aspect ratio (wafer physical dimensions)

        # Style the plot for a premium look
        self._plot_item.getAxis('left').setPen(pg.mkPen(color='w', width=1))
        self._plot_item.getAxis('bottom').setPen(pg.mkPen(color='w', width=1))
        self._plot_item.setLabel('bottom', "X Position (mm)")
        self._plot_item.setLabel('left', "Y Position (mm)")

        # Create ScatterPlotItem
        self.scatter = pg.ScatterPlotItem(
            size=18, 
            pen=pg.mkPen(width=1, color='w'), 
            hoverable=True,
            tip=None # Disable default hover tooltip to use our info label
        )
        self.pw.addItem(self.scatter)

        # Create ColorBarItem and add to plot layout
        self.colorbar = pg.ColorBarItem(width=15)
        self._plot_item.layout.addItem(self.colorbar, 2, 4)
        self.colorbar.setVisible(False)

        # Connect signals
        self.scatter.sigClicked.connect(self._on_scatter_clicked)
        self.scatter.sigHovered.connect(self._on_scatter_hovered)
        self.colorbar.sigLevelsChanged.connect(self._on_colorbar_levels_changed)
        scene = self.pw.scene()
        if scene is not None:
            scene.sigMouseClicked.connect(self._on_scene_clicked)

    def _on_colorbar_levels_changed(self):
        """Forward user-dragged colorbar limit changes without fighting the drag."""
        if self._updating_from_colorbar:
            return
        self._updating_from_colorbar = True
        try:
            lo, hi = self.colorbar.levels()
            self.sigLevelsChanged.emit(float(lo), float(hi))
        finally:
            self._updating_from_colorbar = False

    def _on_scene_clicked(self, ev):
        """Clear selection highlight when left-clicking empty space in the plot."""
        if ev.button() != pg.QtCore.Qt.MouseButton.LeftButton:
            return
        scene_pos = ev.scenePos()
        if not self._plot_item.vb.sceneBoundingRect().contains(scene_pos):
            return
        view_pos = self._plot_item.vb.mapSceneToView(scene_pos)
        if len(self.scatter.pointsAt(view_pos)) == 0 and self._selected_index != -1:
            self._selected_index = -1
            self.remove_highlight()
            self.sigPointClicked.emit({})

    def _on_scatter_clicked(self, scatter, points, ev):
        if points:
            spot = points[0]
            data = spot.data()
            if data:
                self._selected_index = data.get('index', -1)
                self._apply_spot_highlight(self._selected_index)
                self.sigPointClicked.emit(data)

    def _on_scatter_hovered(self, scatter, points, ev):
        if points:
            spot = points[0]
            data = spot.data()
            if data:
                self.sigPointHovered.emit(data)
        else:
            self.sigPointHovered.emit({})

    def draw_background_shape(self, shape_type: str, x_start: float, x_end: float, y_start: float, y_end: float, diameter: float):
        """Draw circular or rectangular scan boundary overlay behind points."""
        self.remove_background_shape()

        pen = pg.QtGui.QPen(pg.QtGui.QColor(74, 158, 255, 180), 1.5, pg.QtCore.Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        brush = pg.QtGui.QBrush(pg.QtGui.QColor(0, 80, 180, 20))

        if "quarter" in shape_type.lower():
            rx = abs(x_end - x_start)
            ry = abs(y_end - y_start)
            theta_x = 0.0 if x_end >= x_start else np.pi
            if x_end >= x_start:
                theta_y = 0.5 * np.pi if y_end >= y_start else -0.5 * np.pi
            else:
                theta_y = 0.5 * np.pi if y_end >= y_start else 1.5 * np.pi
            thetas = np.linspace(theta_x, theta_y, 65)
            path = pg.QtGui.QPainterPath(pg.QtCore.QPointF(x_start, y_start))
            for t in thetas:
                path.lineTo(x_start + rx * np.cos(t), y_start + ry * np.sin(t))
            path.closeSubpath()
            self._bg_overlay = pg.QtWidgets.QGraphicsPathItem(path)
        elif shape_type.lower() == "circle" or "circle" in shape_type.lower():
            r = diameter / 2.0
            self._bg_overlay = pg.QtWidgets.QGraphicsEllipseItem(-r, -r, diameter, diameter)
        else:
            x_min = min(x_start, x_end)
            y_min = min(y_start, y_end)
            dx = abs(x_end - x_start)
            dy = abs(y_end - y_start)
            self._bg_overlay = pg.QtWidgets.QGraphicsRectItem(x_min, y_min, dx, dy)

        self._bg_overlay.setPen(pen)
        self._bg_overlay.setBrush(brush)
        self._bg_overlay.setZValue(-100) # Draw behind the scatter points
        self.pw.addItem(self._bg_overlay)

    def remove_background_shape(self):
        """Remove background shape overlay if it exists."""
        if self._bg_overlay is not None:
            self.pw.removeItem(self._bg_overlay)
            self._bg_overlay = None

    def _apply_spot_highlight(self, selected_index: int):
        """Highlight the selected spot directly on the scatter plot for exact centering."""
        base_size = self.scatter.opts.get('size', 18)
        normal_pen = pg.mkPen(width=1, color='w')
        selected_pen = pg.mkPen("#ffff00", width=2.5)
        for pt in self.scatter.points():
            pt_data = pt.data()
            is_sel = bool(pt_data and pt_data.get('index', -1) == selected_index)
            pt.setPen(selected_pen if is_sel else normal_pen)
            pt.setSize(base_size + 4 if is_sel else base_size)

    def remove_highlight(self):
        """Clear selection highlight from all scatter spots."""
        if self._highlight_item is not None:
            self.pw.removeItem(self._highlight_item)
            self._highlight_item = None
        self._apply_spot_highlight(-1)

    def update_points(self, points_data: List[dict], selected_index: int, metric: str, colormap_name: str,
                      auto_scale: bool = True, min_val: Optional[float] = None, max_val: Optional[float] = None):
        """
        Update scatter plot spots colored dynamically by metric and colormap.
        points_data: List of dicts, each having {'x', 'y', 'peak_wavelength', 'peak_intensity', 'integrated_intensity', 'index'}
        """
        self._points_data = points_data
        self._selected_index = selected_index

        if not points_data:
            self.scatter.clear()
            self.remove_highlight()
            self.colorbar.setVisible(False)
            return

        # Extract values for color mapping
        values = np.array([p[metric] for p in points_data])
        
        # Calculate auto-limits if requested or if manual limits are not set
        if auto_scale or min_val is None or max_val is None:
            min_val = np.min(values) if len(values) > 0 else 0.0
            max_val = np.max(values) if len(values) > 0 else 1.0

        if colormap_name in ('grey', 'gray'):
            cmap = pg.ColorMap([0.0, 1.0], [(0, 0, 0, 255), (255, 255, 255, 255)])
        else:
            try:
                cmap = pg.colormap.get(colormap_name)
            except Exception:
                cmap = pg.colormap.get('viridis')

        # Clip values to the custom range to avoid normalization going out of bounds
        clipped_values = np.clip(values, min_val, max_val)

        # Normalize and map to QColors
        if max_val != min_val:
            normalized = (clipped_values - min_val) / (max_val - min_val)
        else:
            normalized = np.ones_like(values) * 0.5

        base_size = self.scatter.opts.get('size', 18)
        normal_pen = pg.mkPen(width=1, color='w')
        selected_pen = pg.mkPen("#ffff00", width=2.5)

        spots = []
        for p, norm_val in zip(points_data, normalized):
            color = cmap.mapToQColor(norm_val)
            is_sel = (p.get('index', -1) == selected_index)
            spots.append({
                'pos': (p['x'], p['y']),
                'brush': pg.QtGui.QBrush(color),
                'pen': selected_pen if is_sel else normal_pen,
                'size': base_size + 4 if is_sel else base_size,
                'data': p
            })

        self.scatter.setData(spots)

        # Update and show colorbar map and levels (skip setLevels while user is dragging)
        if not self._updating_from_colorbar:
            self.colorbar.blockSignals(True)
            self.colorbar.setColorMap(cmap)
            self.colorbar.setLevels((min_val, max_val))
            self.colorbar.blockSignals(False)
        self.colorbar.setVisible(True)

    def clear(self):
        """Clear all spots, highlights, and overlays."""
        self.scatter.clear()
        self.remove_background_shape()
        self.remove_highlight()
        self.colorbar.setVisible(False)
        self._points_data = []
        self._selected_index = -1

    def cleanup(self):
        """Release PyQtGraph PlotWidget and ViewBox references cleanly."""
        _cleanup_plot_host(self)

    def closeEvent(self, event):
        self.cleanup()
        super().closeEvent(event)


class PolarPlotWidget(QWidget):
    """Interactive PyQtGraph polar plot for polarization-resolved measurements."""

    point_clicked = pyqtSignal(int)  # history index
    SERIES_COLORS = [
        "#00e5ff",
        "#ff5252",
        "#69f0ae",
        "#ffd740",
        "#e040fb",
        "#ff9100",
        "#40c4ff",
        "#ff80ab",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)

        self.pw = pg.PlotWidget()
        self.pw.setBackground("#111111")
        self.pw.setAspectLocked(True)
        self.pw.showAxis("left", False)
        self.pw.showAxis("bottom", False)
        self.pw.setMouseEnabled(x=True, y=True)
        layout.addWidget(self.pw)

        self._grid_items: List[Any] = []
        self._extra_curves: List[pg.PlotDataItem] = []
        self._legend: Optional[pg.LegendItem] = None
        self._selected_index: int = -1
        self._last_r_max: Optional[float] = None
        self.curve = pg.PlotDataItem(pen=pg.mkPen(self.SERIES_COLORS[0], width=2))
        self.curve.setZValue(10)
        self.pw.addItem(self.curve)

        self.scatter = pg.ScatterPlotItem(size=9, hoverable=True)
        self.scatter.setZValue(20)
        self.scatter.sigClicked.connect(self._on_scatter_clicked)
        self.pw.addItem(self.scatter)

        self.pw.scene().sigMouseClicked.connect(self._on_scene_clicked)

        self._draw_grid(1.0, reset_range=True)
        self._last_r_max = None

    def _on_scene_clicked(self, ev) -> None:
        """Clear selection highlight when left-clicking empty space in the plot."""
        if ev.button() != pg.QtCore.Qt.MouseButton.LeftButton:
            return
        scene_pos = ev.scenePos()
        vb = self.pw.getPlotItem().vb
        if not vb.sceneBoundingRect().contains(scene_pos):
            return
        view_pos = vb.mapSceneToView(scene_pos)
        if len(self.scatter.pointsAt(view_pos)) == 0 and self._selected_index != -1:
            self._selected_index = -1
            self.point_clicked.emit(-1)

    def _on_scatter_clicked(self, _scatter, points):
        if len(points) > 0:
            data = points[0].data()
            if isinstance(data, dict) and "index" in data:
                self._selected_index = int(data["index"])
                self.point_clicked.emit(self._selected_index)

    def _clear_grid(self) -> None:
        for item in self._grid_items:
            self.pw.removeItem(item)
        self._grid_items.clear()

    def _draw_grid(self, r_max: float, reset_range: bool = True) -> None:
        self._clear_grid()
        r_max = max(float(r_max), 1e-12)
        self._last_r_max = r_max
        ring_pen = pg.mkPen("#3d3d3d", width=1, style=Qt.PenStyle.DashLine)
        outer_pen = pg.mkPen("#666666", width=1.2)
        spoke_pen = pg.mkPen("#333333", width=1)
        thetas = np.linspace(0.0, 2.0 * np.pi, 181)

        for frac in (0.25, 0.5, 0.75, 1.0):
            r = r_max * frac
            pen = outer_pen if frac == 1.0 else ring_pen
            ring = pg.PlotDataItem(r * np.cos(thetas), r * np.sin(thetas), pen=pen)
            ring.setZValue(-20)
            self.pw.addItem(ring)
            self._grid_items.append(ring)

            lbl = pg.TextItem(f"{r:.3g}", color="#9a9a9a", anchor=(0.5, 1.1))
            lbl.setPos(r * np.cos(np.deg2rad(45.0)), r * np.sin(np.deg2rad(45.0)))
            lbl.setZValue(-10)
            self.pw.addItem(lbl)
            self._grid_items.append(lbl)

        for deg in range(0, 360, 30):
            rad = np.deg2rad(deg)
            spoke = pg.PlotDataItem(
                [0.0, r_max * np.cos(rad)],
                [0.0, r_max * np.sin(rad)],
                pen=spoke_pen,
            )
            spoke.setZValue(-20)
            self.pw.addItem(spoke)
            self._grid_items.append(spoke)

            lbl_r = r_max * 1.12
            lbl = pg.TextItem(f"{deg}°", color="#cccccc", anchor=(0.5, 0.5))
            lbl.setPos(lbl_r * np.cos(rad), lbl_r * np.sin(rad))
            lbl.setZValue(-10)
            self.pw.addItem(lbl)
            self._grid_items.append(lbl)

        if reset_range:
            lim = r_max * 1.24
            self.pw.setXRange(-lim, lim, padding=0.0)
            self.pw.setYRange(-lim, lim, padding=0.0)

    def _clear_extra_curves(self) -> None:
        for item in self._extra_curves:
            self.pw.removeItem(item)
        self._extra_curves.clear()
        if self._legend is not None:
            self._legend.clear()
            self._legend.hide()
            scene = self._legend.scene()
            if scene is not None:
                scene.removeItem(self._legend)
            self._legend = None

    def update_polar_data(
        self,
        angles_deg: List[float],
        values: List[float],
        indices: Optional[List[int]] = None,
        selected_index: int = -1,
    ) -> None:
        """Plot (angle_deg, intensity) points sorted by angle on polar axes."""
        if not angles_deg or not values or len(angles_deg) != len(values):
            self.clear()
            return

        idx_list = indices if indices is not None and len(indices) == len(angles_deg) else list(range(len(angles_deg)))
        self.update_polar_series(
            [{"angles_deg": angles_deg, "values": values, "indices": idx_list, "label": ""}],
            selected_index=selected_index,
        )

    def update_polar_series(
        self,
        series_list: List[Dict[str, Any]],
        selected_index: int = -1,
    ) -> None:
        """Plot one or more polarization series in distinct colors on polar axes."""
        valid_series = [
            s
            for s in series_list
            if s.get("angles_deg") and s.get("values") and len(s["angles_deg"]) == len(s["values"])
        ]
        if not valid_series:
            self.clear()
            return

        self._selected_index = selected_index
        self._clear_extra_curves()

        prepared = []
        global_max = 0.0
        for s_idx, s in enumerate(valid_series):
            angles_deg = s["angles_deg"]
            values = s["values"]
            idx_list = s.get("indices")
            if not idx_list or len(idx_list) != len(angles_deg):
                idx_list = list(range(len(angles_deg)))
            rows = sorted(
                zip(angles_deg, values, idx_list),
                key=lambda item: float(item[0]) % 360.0,
            )
            sorted_angles = np.array([float(r[0]) for r in rows], dtype=np.float64)
            sorted_vals = np.array([max(0.0, float(r[1])) for r in rows], dtype=np.float64)
            if sorted_vals.size > 0:
                global_max = max(global_max, float(np.max(sorted_vals)))
            color = self.SERIES_COLORS[s_idx % len(self.SERIES_COLORS)]
            prepared.append((rows, sorted_angles, sorted_vals, color, str(s.get("label", ""))))

        r_max = global_max if global_max > 0.0 else 1.0
        r_max *= 1.05
        if self._last_r_max is None or not np.isclose(r_max, self._last_r_max, rtol=1e-6, atol=1e-12):
            self._draw_grid(r_max, reset_range=True)

        show_legend = len(prepared) > 1 and any(p[4] for p in prepared)
        if show_legend:
            self._legend = pg.LegendItem(offset=(10, 10))
            self._legend.setParentItem(self.pw.getPlotItem())

        spots = []
        sel_brush = pg.mkBrush("#ffeb3b")
        normal_pen = pg.mkPen("#ffffff", width=1)
        sel_pen = pg.mkPen("#ff9800", width=2)

        for s_idx, (rows, sorted_angles, sorted_vals, color, lbl) in enumerate(prepared):
            rads = np.deg2rad(sorted_angles)
            xs = sorted_vals * np.cos(rads)
            ys = sorted_vals * np.sin(rads)

            if sorted_angles.size >= 3:
                mod_angles = np.sort(np.mod(sorted_angles, 360.0))
                span = float(mod_angles[-1] - mod_angles[0])
                if span >= 300.0:
                    xs_line = np.append(xs, xs[0])
                    ys_line = np.append(ys, ys[0])
                else:
                    xs_line, ys_line = xs, ys
            else:
                xs_line, ys_line = xs, ys

            pen = pg.mkPen(color, width=2)
            if s_idx == 0:
                self.curve.setPen(pen)
                self.curve.setData(xs_line, ys_line)
                curve_item = self.curve
            else:
                curve_item = pg.PlotDataItem(xs_line, ys_line, pen=pen)
                curve_item.setZValue(10)
                self.pw.addItem(curve_item)
                self._extra_curves.append(curve_item)

            if self._legend is not None and lbl:
                self._legend.addItem(curve_item, lbl)

            normal_brush = pg.mkBrush(color)
            for (_, val, hist_idx), x_v, y_v, ang in zip(rows, xs, ys, sorted_angles):
                is_sel = hist_idx == selected_index
                spots.append(
                    {
                        "pos": (float(x_v), float(y_v)),
                        "size": 12 if is_sel else 8,
                        "brush": sel_brush if is_sel else normal_brush,
                        "pen": sel_pen if is_sel else normal_pen,
                        "data": {"index": hist_idx, "angle": float(ang), "value": float(val)},
                    }
                )
        self.scatter.setData(spots)

    def clear(self) -> None:
        self._selected_index = -1
        self._last_r_max = None
        self._clear_extra_curves()
        self.curve.setData([], [])
        self.scatter.setData([])
        self._draw_grid(1.0, reset_range=True)
        self._last_r_max = None

    def cleanup(self) -> None:
        _cleanup_plot_host(self)

    def closeEvent(self, event) -> None:
        self.cleanup()
        super().closeEvent(event)
