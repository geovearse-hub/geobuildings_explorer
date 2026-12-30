"""Plays a camera tour in the QGIS 3D view and, if asked, records it as a video with a title band."""
from __future__ import annotations

import os
import time

from qgis.core import QgsVector3D
from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, QObject, QPoint, QRect, QTimer, Qt
from qgis.PyQt.QtGui import QColor, QFont, QGuiApplication, QImage, QLinearGradient, QPainter
from qgis.PyQt.QtWidgets import QDialog, QLabel, QPushButton, QVBoxLayout

from ..core import tour
from ..core.avi import MjpegAvi
from ..core.i18n import is_rtl, tr

SETTLE_MS, WARMUP_MS, MAX_WIDTH = 180, 2500, 1920


def draw_titles(image: QImage, title: str, subtitle: str, footer: str, rtl: bool) -> None:
    """A dark band at the bottom with the area name, the facts and the developer."""
    w, h = image.width(), image.height()
    band = max(90, h // 6)
    painter = QPainter(image)
    shade = QLinearGradient(0, h - band * 1.5, 0, h)
    shade.setColorAt(0.0, QColor(5, 10, 24, 0))
    shade.setColorAt(1.0, QColor(5, 10, 24, 235))
    painter.fillRect(QRect(0, h - int(band * 1.5), w, int(band * 1.5)), shade)
    painter.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
    margin = w // 30
    start = Qt.AlignmentFlag.AlignRight if rtl else Qt.AlignmentFlag.AlignLeft
    end = Qt.AlignmentFlag.AlignLeft if rtl else Qt.AlignmentFlag.AlignRight
    flags = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignAbsolute
    for text, top, height, size, colour, side in ((title, h - band, band * 0.55, band * 0.34, "#ffffff", start),
                                                  (subtitle, h - band * 0.45, band * 0.35, band * 0.19, "#2dd4c4", start),
                                                  (footer, h - band * 0.45, band * 0.35, band * 0.17, "#c7d3e8", end)):
        font = QFont(painter.font())
        font.setPixelSize(max(11, int(size)))
        font.setBold(colour == "#ffffff")
        painter.setFont(font)
        painter.setPen(QColor(colour))
        painter.drawText(QRect(margin, int(top), w - 2 * margin, int(height)), int(flags | side), text)
    painter.end()


def is_blank(image: QImage) -> bool:
    """True when a capture shows one single colour, as happens when the system refuses screen capture."""
    seen = {image.pixel(x * (image.width() - 1) // 15, y * (image.height() - 1) // 15) for x in range(16) for y in range(16)}
    return len(seen) < 2


def jpeg_bytes(image: QImage) -> bytes:
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    image.save(buffer, "JPG", 92)
    return bytes(data)


def grab_screen(canvas) -> QImage:
    """The 3D view as it appears on the screen (it must not be covered)."""
    origin = canvas.mapToGlobal(QPoint(0, 0))
    screen = canvas.screen() or QGuiApplication.primaryScreen()
    corner = screen.geometry().topLeft()
    return screen.grabWindow(0, origin.x() - corner.x(), origin.y() - corner.y(), canvas.width(), canvas.height()).toImage()


class Tour(QObject):
    """One run of a preset. `on_done(path_or_None, error_or_None)` is called exactly once."""

    def __init__(self, canvas, centre: QgsVector3D, reach: float, preset: str, seconds: int, path: str = "",
                 titles=("", "", ""), on_done=None, grab=grab_screen, settle_ms: int = SETTLE_MS, warmup_ms: int = WARMUP_MS):
        super().__init__()
        self.canvas, self.centre, self.reach = canvas, centre, reach
        self.preset, self.seconds, self.path, self.titles = preset, seconds, path, titles
        self.on_done, self.grab, self.settle_ms, self.warmup_ms = on_done, grab, settle_ms, warmup_ms
        self.total = seconds * tour.FPS
        self.frame, self.video, self.dialog, self.active = 0, None, None, False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)

    def _move(self, u: float) -> None:
        share, pitch, heading = tour.pose(self.preset, u)
        self.canvas.cameraController().setLookingAtPoint(self.centre, self.reach * share, pitch, heading)

    def start(self) -> None:
        self.active = True
        self._move(0.0)
        if self.path:
            self._show_progress()
            self.timer.setSingleShot(True)
            self.timer.start(self.warmup_ms)          # let tiles and textures load before the first picture
        else:
            self.started = time.monotonic()
            self.timer.start(30)

    def _show_progress(self) -> None:
        self.dialog = QDialog()
        self.dialog.setWindowTitle("GeoBuildings Explorer")
        self.dialog.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        layout = QVBoxLayout(self.dialog)
        self.progress = QLabel(tr("جارٍ التسجيل… لا تغطِّ نافذة 3D."))
        layout.addWidget(self.progress)
        stop = QPushButton(tr("إيقاف وحفظ"))
        stop.clicked.connect(lambda _=False: self.stop())
        layout.addWidget(stop)
        self.dialog.rejected.connect(self.stop)
        self.dialog.adjustSize()
        self.dialog.move(self._beside_the_view(self.dialog.sizeHint()))
        self.dialog.show()

    def _beside_the_view(self, size) -> QPoint:
        """A screen corner that does not overlap the 3D view, so the progress box is not filmed."""
        screen = QGuiApplication.primaryScreen().availableGeometry()
        if not hasattr(self.canvas, "mapToGlobal"):
            return screen.topLeft()
        screen = (self.canvas.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        view = QRect(self.canvas.mapToGlobal(QPoint(0, 0)), self.canvas.size())
        xs = (screen.left() + 12, screen.right() - size.width() - 12)
        ys = (screen.top() + 40, screen.bottom() - size.height() - 40)
        corners = [QPoint(x, y) for y in ys for x in xs]
        return next((c for c in corners if not view.intersects(QRect(c, size))), corners[0])

    def _tick(self) -> None:
        try:
            if not self.path:
                u = (time.monotonic() - self.started) / self.seconds
                self._move(u)
                if u >= 1:
                    self._finish()
                return
            self._record_frame()
        except (RuntimeError, AttributeError, OSError) as exc:      # the view was closed, or the file cannot be written
            self._finish(str(exc))

    def _record_frame(self) -> None:
        image = self.grab(self.canvas).convertToFormat(QImage.Format.Format_RGB32)
        image.setDevicePixelRatio(1.0)     # draw in real pixels (Windows display scaling would push the titles outside)
        if self.video is None:
            if image.width() < 64 or image.height() < 64 or is_blank(image):
                self._finish(tr("تعذّر التقاط صورة نافذة 3D. اجعلها ظاهرة بالكامل، وعلى macOS اسمح لـ QGIS بتسجيل الشاشة."))
                return
            width = min(MAX_WIDTH, image.width()) // 2 * 2
            height = image.height() * width // image.width() // 2 * 2
            self.size = (width, height)
            folder = os.path.dirname(self.path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            self.video = MjpegAvi(self.path, width, height, tour.FPS)
        image = image.scaled(self.size[0], self.size[1], Qt.AspectRatioMode.IgnoreAspectRatio,
                             Qt.TransformationMode.SmoothTransformation)
        draw_titles(image, *self.titles, rtl=is_rtl())
        self.video.add(jpeg_bytes(image))
        self.frame += 1
        self.progress.setText(tr("جارٍ التسجيل… %d%% — لا تغطِّ نافذة 3D.") % (self.frame * 100 // self.total))
        if self.frame >= self.total:
            self._finish()
            return
        self._move(self.frame / max(1, self.total - 1))
        self.timer.start(self.settle_ms)

    def stop(self) -> None:
        self._finish()

    def _finish(self, error: str = None) -> None:
        if not self.active:
            return
        self.active = False
        self.timer.stop()
        saved = None
        if self.video is not None:
            self.video.close()
            saved = self.path if self.frame else None
        if self.dialog is not None:
            self.dialog.hide()
            self.dialog.deleteLater()
        if self.on_done:
            self.on_done(saved, error)
