"""
Tests for multi-marker support, labeling, coordinates, and removal in PlotWidget and ImagePlotWidget.
"""

import sys
from unittest.mock import MagicMock
if 'pylablib' not in sys.modules:
    sys.modules['pylablib'] = MagicMock()
    sys.modules['pylablib.devices'] = MagicMock()

import numpy as np
import pytest
from micropl.qt import QApplication, Qt
from micropl.gui.plot import PlotWidget, ImagePlotWidget, MarkerLine, MARKER_COLORS


@pytest.fixture(scope="module")
def app():
    instance = QApplication.instance()
    if instance is None:
        instance = QApplication([])
    return instance


def test_plot_widget_multi_markers(app):
    pw = PlotWidget()
    try:
        assert len(pw._markers) == 0

        # 1. Add XY markers
        added = pw.add_marker("xy")
        assert len(added) == 2
        assert len(pw._markers) == 2
        assert pw._markers[0].marker_name == "X1"
        assert pw._markers[1].marker_name == "Y1"
        assert pw._markers[0].marker_axis == "x"
        assert pw._markers[1].marker_axis == "y"
        assert pw._markers[0].marker_color == MARKER_COLORS[0]
        assert pw._markers[1].marker_color == MARKER_COLORS[0]

        # 2. Add individual X and Y markers
        mx2 = pw.add_marker("x")
        assert len(mx2) == 1
        assert mx2[0].marker_name == "X2"
        assert mx2[0].marker_color == MARKER_COLORS[1]

        my2 = pw.add_marker("y")
        assert len(my2) == 1
        assert my2[0].marker_name == "Y2"
        assert my2[0].marker_color == MARKER_COLORS[1]
        assert len(pw._markers) == 4

        # 3. Dynamic coordinate value update
        pw._markers[0].setPos(532.456)
        label_text = pw._markers[0].label.textItem.toPlainText()
        assert "532.46" in label_text

        # 4. Rename marker
        pw._markers[0].set_marker_name("Pump")
        assert "Pump: 532.46" in pw._markers[0].label.textItem.toPlainText()

        # 5. Remove single marker
        pw.remove_marker(pw._markers[0])
        assert len(pw._markers) == 3

        # Lowest available index for X should be 1 again
        mx_reused = pw.add_marker("x")
        assert mx_reused[0].marker_name == "X1"
        assert len(pw._markers) == 4

        # 6. Plot data with clear=True should preserve markers
        pw.plot(np.array([1, 2, 3]), np.array([10, 20, 30]), clear=True)
        assert len(pw._markers) == 4
        for m in pw._markers:
            assert m in pw._plot_item.items

        # 7. Clear all markers
        pw.remove_markers()
        assert len(pw._markers) == 0
    finally:
        pw.close()
        pw.deleteLater()
        app.processEvents()


def test_image_plot_widget_multi_markers(app):
    imw = ImagePlotWidget()
    try:
        imw.imshow(np.zeros((50, 50)))
        assert len(imw._markers) == 0

        # Add XY markers
        added = imw.add_marker("xy")
        assert len(added) == 2
        assert len(imw._markers) == 2
        assert imw._markers[0].marker_name == "X1"
        assert imw._markers[1].marker_name == "Y1"
        assert imw._markers[0] in imw.imv.getView().items
        assert imw._markers[1] in imw.imv.getView().items

        # Remove one marker
        m_to_remove = imw._markers[0]
        imw.remove_marker(m_to_remove)
        assert len(imw._markers) == 1
        assert m_to_remove not in imw.imv.getView().items

        # Clear all markers
        imw.remove_markers()
        assert len(imw._markers) == 0
    finally:
        imw.close()
        imw.deleteLater()
        app.processEvents()


def test_marker_line_companion_and_context(app):
    pw = PlotWidget()
    try:
        added = pw.add_marker("xy")
        mx, my = added[0], added[1]

        # Companion check
        assert mx._find_companion() is my
        assert my._find_companion() is mx

        # Individual X marker should not have companion
        mx2 = pw.add_marker("x")[0]
        assert mx2._find_companion() is None
    finally:
        pw.close()
        pw.deleteLater()
        app.processEvents()


def test_detect_laser_spot():
    from micropl.gui.plot import detect_laser_spot

    # 1. None and empty image
    assert detect_laser_spot(None) is None
    assert detect_laser_spot(np.array([])) is None

    # 2. Flat uniform image (no spot)
    assert detect_laser_spot(np.ones((50, 50)) * 100) is None

    # 3. Known Gaussian spot
    W, H = 200, 200
    true_x, true_y = 125.4, 78.6
    xx, yy = np.meshgrid(np.arange(W), np.arange(H), indexing='ij')
    frame = 50 + 2000 * np.exp(-((xx - true_x)**2 + (yy - true_y)**2) / (2 * 4.0**2))
    det = detect_laser_spot(frame)
    assert det is not None
    assert abs(det[0] - true_x) < 0.1
    assert abs(det[1] - true_y) < 0.1


def test_image_plot_detect_and_mark_laser(app):
    imw = ImagePlotWidget()
    try:
        # 1. No image yet
        assert imw.detect_and_mark_laser() is None

        # 2. Synthetic laser spot on image (transposed in imshow)
        # Camera frame (rows=100, cols=200) with laser at col=140.5, row=60.2
        frame = np.zeros((100, 200))
        yy, xx = np.meshgrid(np.arange(100), np.arange(200), indexing='ij')
        frame = 50 + 5000 * np.exp(-((xx - 140.5)**2 + (yy - 60.2)**2) / (2 * 5.0**2))
        imw.imshow(frame)

        coords = imw.detect_and_mark_laser()
        assert coords is not None
        assert abs(coords[0] - 140.5) < 0.2
        assert abs(coords[1] - 60.2) < 0.2

        # Markers should be added with name Laser-X and Laser-Y
        laser_x = next(m for m in imw._markers if m.marker_name == "Laser-X")
        laser_y = next(m for m in imw._markers if m.marker_name == "Laser-Y")
        assert abs(laser_x.getPos()[0] - 140.5) < 0.2
        assert abs(laser_y.getPos()[1] - 60.2) < 0.2

        # 3. Calling again when laser moves should update existing markers without adding duplicates
        frame_moved = np.zeros((100, 200))
        frame_moved = 50 + 5000 * np.exp(-((xx - 50.0)**2 + (yy - 80.0)**2) / (2 * 5.0**2))
        imw.imshow(frame_moved)

        coords2 = imw.detect_and_mark_laser()
        assert coords2 is not None
        assert abs(coords2[0] - 50.0) < 0.2
        assert abs(coords2[1] - 80.0) < 0.2

        # Should still only have 2 markers total
        assert len(imw._markers) == 2
        assert abs(laser_x.getPos()[0] - 50.0) < 0.2
        assert abs(laser_y.getPos()[1] - 80.0) < 0.2
    finally:
        imw.close()
        imw.deleteLater()
        app.processEvents()



