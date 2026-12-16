"""Map tools used to draw the area of interest on the real QGIS canvas."""
from __future__ import annotations

from qgis.core import QgsGeometry, QgsPointXY, QgsRectangle
from qgis.gui import QgsMapTool, QgsRubberBand
from qgis.PyQt.QtCore import Qt, pyqtSignal
from qgis.PyQt.QtGui import QColor

from .geometry import POLYGON

TEAL = QColor(31, 209, 192)


def style_band(band: QgsRubberBand, fill_alpha: int = 55) -> None:
    band.setStrokeColor(TEAL)
    band.setFillColor(QColor(31, 209, 192, fill_alpha))
    band.setWidth(2)


class _PickTool(QgsMapTool):
    picked = pyqtSignal(object)   # QgsGeometry in the canvas CRS
    cancelled = pyqtSignal()

    def __init__(self, canvas):
        super().__init__(canvas)
        self._canvas = canvas
        self._band = QgsRubberBand(canvas, POLYGON)
        style_band(self._band)
        self.setCursor(Qt.CursorShape.CrossCursor)

    def _clear(self):
        self._band.reset(POLYGON)

    def deactivate(self):
        self._clear()
        super().deactivate()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._clear()
            self.cancelled.emit()
            event.accept()


class RectangleTool(_PickTool):
    def __init__(self, canvas):
        super().__init__(canvas)
        self._start = None

    def _draw(self, end):
        self._clear()
        x1, y1, x2, y2 = self._start.x(), self._start.y(), end.x(), end.y()
        for x, y in ((x1, y1), (x2, y1), (x2, y2)):
            self._band.addPoint(QgsPointXY(x, y), False)
        self._band.addPoint(QgsPointXY(x1, y2), True)

    def canvasPressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.mapPoint()
            self._draw(self._start)
        elif event.button() == Qt.MouseButton.RightButton:
            self._start = None
            self._clear()
            self.cancelled.emit()

    def canvasMoveEvent(self, event):
        if self._start is not None:
            self._draw(event.mapPoint())

    def canvasReleaseEvent(self, event):
        if self._start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        end, start, self._start = event.mapPoint(), self._start, None
        rect = QgsRectangle(start, end)
        if rect.isEmpty() or rect.width() == 0 or rect.height() == 0:
            self._clear()      # a plain click is not a rectangle; keep waiting
            return
        self._clear()
        self.picked.emit(QgsGeometry.fromRect(rect))


class PolygonTool(_PickTool):
    def __init__(self, canvas):
        super().__init__(canvas)
        self._points = []

    def _draw(self, cursor=None):
        self._clear()
        pts = list(self._points) + ([cursor] if cursor is not None else [])
        for i, p in enumerate(pts):
            self._band.addPoint(QgsPointXY(p), i == len(pts) - 1)

    def _finish(self):
        pts, self._points = self._points, []
        self._clear()
        if len(pts) >= 3:
            self.picked.emit(QgsGeometry.fromPolygonXY([[QgsPointXY(p) for p in pts]]))

    def canvasPressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._points.append(QgsPointXY(event.mapPoint()))
            self._draw()
        elif event.button() == Qt.MouseButton.RightButton:
            self._finish()

    def canvasDoubleClickEvent(self, event):
        if len(self._points) > 1:
            self._points.pop()      # the second click of the double-click added a duplicate vertex
        self._finish()

    def canvasMoveEvent(self, event):
        if self._points:
            self._draw(event.mapPoint())

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete) and self._points:
            self._points.pop()
            self._draw()
            event.accept()
        else:
            super().keyPressEvent(event)
