"""Optional official logos on the source cards.

Each logo belongs to its owner and has its own usage rules. The files live in `resources/logos/`, named after the source
and in SVG or PNG:  microsoft.png, google.svg, osm.png, overture.png ...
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


def _channel(px: int, shift: int) -> int:
    return (px >> shift) & 255


def _background(image: QImage):
    """The light flat background colour of a raster logo (its four corners agree and are near white), else None."""
    corners = [image.pixel(x, y) for x in (0, image.width() - 1) for y in (0, image.height() - 1)]
    first = corners[0]
    if _channel(first, 24) < 240 or min(_channel(first, sh) for sh in (0, 8, 16)) < 225:
        return None
    for px in corners[1:]:
        if any(abs(_channel(px, sh) - _channel(first, sh)) > 8 for sh in (0, 8, 16)):
            return None
    return first


def _blank(px: int, bg) -> bool:
    """A pixel that is empty (transparent) or the same as the flat background."""
    if _channel(px, 24) < 16:
        return True
    return bg is not None and all(abs(_channel(px, sh) - _channel(bg, sh)) <= 14 for sh in (0, 8, 16))


def _tidy(image: QImage) -> QImage:
    """Display-only clean-up of a raster logo (the file is never changed): the empty margin around it is cut away so it
    fills its tile, and a flat off-white background is drawn as the tile's own white."""
    image = image.convertToFormat(QImage.Format.Format_ARGB32)
    if max(image.width(), image.height()) > 400:
        image = image.scaled(400, 400, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
    w, h = image.width(), image.height()
    bg = _background(image)
    cols = range(w)
    rows = range(h)
    top = next((y for y in rows if any(not _blank(image.pixel(x, y), bg) for x in cols)), None)
    if top is None:
        return image                       # nothing but background: leave it alone
    bottom = next(y for y in reversed(rows) if any(not _blank(image.pixel(x, y), bg) for x in cols))
    left = next(x for x in cols if any(not _blank(image.pixel(x, y), bg) for y in range(top, bottom + 1)))
    right = next(x for x in reversed(cols) if any(not _blank(image.pixel(x, y), bg) for y in range(top, bottom + 1)))
    image = image.copy(left, top, right - left + 1, bottom - top + 1)
    if bg is not None:
        white = 0xFFFFFFFF
        for y in range(image.height()):
            for x in range(image.width()):
                if _blank(image.pixel(x, y), bg):
                    image.setPixel(x, y, white)
    return image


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
    return _tidy(image).scaled(box, box, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)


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
        pad = round(self.width() * 0.11)
        box = self.width() - 2 * pad
        pm = logo_pixmap(self.kind, box, self.devicePixelRatioF())
        if pm is not None:
            w, h = pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()
            p.drawPixmap(round((self.width() - w) / 2), round((self.height() - h) / 2), pm)


def source_badge(kind: str, color: str, size: int = 42) -> QWidget:
    """The source's logo when its file exists and can be read, otherwise the plain building icon in the source colour."""
    if logo_pixmap(kind, max(1, size - 2 * round(size * 0.11))) is not None:
        return LogoBadge(kind, size)
    return IconBadge("building", color, size, size // 2)
