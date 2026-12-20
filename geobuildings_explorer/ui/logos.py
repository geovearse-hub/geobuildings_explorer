"""Optional official logos on the source cards.

The plugin ships no logo: each belongs to its owner and has its own usage rules. Put the files you are allowed to use in
`resources/logos/`, named after the source and in SVG or PNG:  microsoft.svg, google.png, osm.svg, overture.png ...
A source with no file (or an unreadable one) keeps its plain icon, so nothing breaks when the folder is empty.
"""
from __future__ import annotations

import os

from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QColor, QImage, QPainter, QPixmap
from qgis.PyQt.QtWidgets import QWidget

try:
    from qgis.PyQt.QtSvg import QSvgRenderer
except ImportError:                      # a Qt without the SVG module: PNG logos still work
    QSvgRenderer = None

from .theme import RES_DIR
from .widgets import IconBadge

FOLDER = os.path.join(RES_DIR, "logos")
EXTENSIONS = (".svg", ".png")
TILE = "#FFFFFF"              # logos are drawn for light backgrounds, so each sits on a white tile
_cache = {}


def logo_path(kind: str) -> str:
    """The logo file of a source, or '' when there is none."""
    for ext in EXTENSIONS:
        path = os.path.join(FOLDER, kind + ext)
        if os.path.isfile(path):
            return path
    return ""


def _render(path: str, box: int) -> QImage:
    """The logo scaled to fit inside a box x box square (transparent around it); a null image when it cannot be read."""
    if path.lower().endswith(".svg"):
        if QSvgRenderer is None:
            return QImage()
        renderer = QSvgRenderer(path)
        if not renderer.isValid():
            return QImage()
        size = renderer.defaultSize()
        if size.width() <= 0 or size.height() <= 0:
            return QImage()
        scale = box / max(size.width(), size.height())
        w, h = max(1, round(size.width() * scale)), max(1, round(size.height() * scale))
        image = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
        image.fill(0)
        painter = QPainter(image)
        renderer.render(painter, QRectF(0, 0, w, h))
        painter.end()
        return image
    image = QImage(path)
    if image.isNull():
        return image
    return image.scaled(box, box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


def logo_pixmap(kind: str, box: int, ratio: float = 1.0):
    """A QPixmap of the logo that fits in `box` logical pixels, or None."""
    path = logo_path(kind)
    if not path:
        return None
    try:
        key = (path, os.path.getmtime(path), box, ratio)
    except OSError:
        return None
    if key not in _cache:
        image = _render(path, max(1, round(box * ratio)))
        pm = None
        if not image.isNull():
            pm = QPixmap.fromImage(image)
            pm.setDevicePixelRatio(ratio)
        _cache[key] = pm
    return _cache[key]


class LogoBadge(QWidget):
    """The logo of a source on a rounded white tile."""

    def __init__(self, kind: str, size: int = 44, parent=None):
        super().__init__(parent)
        self.kind = kind
        self.setFixedSize(size, size)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(TILE))
        p.drawRoundedRect(r, r.width() * 0.24, r.width() * 0.24)
        pad = round(self.width() * 0.16)
        box = self.width() - 2 * pad
        pm = logo_pixmap(self.kind, box, self.devicePixelRatioF())
        if pm is not None:
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.drawPixmap(round((self.width() - w) / 2), round((self.height() - h) / 2), pm)


def source_badge(kind: str, color: str, size: int = 42) -> QWidget:
    """The source's logo when its file exists and can be read, otherwise the plain building icon in the source colour."""
    if logo_pixmap(kind, max(1, size - 2 * round(size * 0.16))) is not None:
        return LogoBadge(kind, size)
    return IconBadge("building", color, size, size // 2)
