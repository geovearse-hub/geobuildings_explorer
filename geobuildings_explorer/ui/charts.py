"""Custom-painted charts. They are always drawn left-to-right: axes carry Latin numbers and ranges."""
from __future__ import annotations

from typing import List, Sequence, Tuple

from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt
from qgis.PyQt.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

from ..core.data import fmt_int
from .theme import C, font, qc

AA = QPainter.RenderHint.Antialiasing


class DonutChart(QWidget):
    """segments: (name, value, colour). Centre shows a big number and a caption."""

    def __init__(self, segments: Sequence[Tuple[str, float, str]], center: str = "", caption: str = "", parent=None):
        super().__init__(parent)
        self.segments, self.center, self.caption = list(segments), center, caption
        self.setMinimumSize(200, 200)
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(230, 230)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        side = min(self.width(), self.height()) - 10
        thick = side * 0.15
        rect = QRectF((self.width() - side) / 2 + thick / 2, (self.height() - side) / 2 + thick / 2,
                      side - thick, side - thick)
        total = sum(v for _, v, _ in self.segments) or 1
        angle = 90.0
        gap = 2.2
        for _name, value, color in self.segments:
            span = 360.0 * value / total
            pen = QPen(QColor(color), thick)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawArc(rect, int((angle - gap / 2) * 16), int(-(span - gap) * 16))
            angle -= span
        p.setPen(QColor(C.TEXT))
        p.setFont(font(int(side * 0.135), "bold"))
        inner = rect.adjusted(thick, thick, -thick, -thick)
        p.drawText(QRectF(inner.x(), inner.center().y() - side * 0.14, inner.width(), side * 0.17),
                   Qt.AlignmentFlag.AlignCenter, self.center)
        p.setPen(QColor(C.MUTE))
        p.setFont(font(max(11, int(side * 0.058))))
        p.drawText(QRectF(inner.x(), inner.center().y() + side * 0.03, inner.width(), side * 0.1),
                   Qt.AlignmentFlag.AlignCenter, self.caption)


class RingProgress(QWidget):
    def __init__(self, value: float = 0.0, caption: str = "", diameter: int = 150, parent=None):
        super().__init__(parent)
        self._value, self._caption = value, caption
        self.setFixedSize(diameter, diameter)

    def set_value(self, value: float, caption: str | None = None) -> None:
        self._value = max(0.0, min(1.0, value))
        if caption is not None:
            self._caption = caption
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        side = min(self.width(), self.height())
        thick = max(9.0, side * 0.085)
        rect = QRectF(thick / 2 + 2, thick / 2 + 2, side - thick - 4, side - thick - 4)
        p.setPen(QPen(qc(C.LINE, 200), thick))
        p.drawEllipse(rect)
        if self._value > 0:
            pen = QPen(QColor(C.TEAL), thick)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(pen)
            p.drawArc(rect, 90 * 16, int(-360 * 16 * self._value))
        p.setPen(QColor(C.TEXT))
        p.setFont(font(int(side * 0.22), "bold"))
        p.drawText(QRectF(0, side * 0.30, side, side * 0.24), Qt.AlignmentFlag.AlignCenter,
                   "%d%%" % round(self._value * 100))
        p.setPen(QColor(C.MUTE))
        p.setFont(font(max(11, int(side * 0.085))))
        p.drawText(QRectF(0, side * 0.55, side, side * 0.14), Qt.AlignmentFlag.AlignCenter, self._caption)


class BarChart(QWidget):
    """Vertical bars with value labels. items: (category, value)."""

    def __init__(self, items: Sequence[Tuple[str, float]], parent=None):
        super().__init__(parent)
        self.items: List[Tuple[str, float]] = list(items)
        self.setMinimumHeight(230)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        w, h = self.width(), self.height()
        top, bottom = 26, 30
        plot_h = h - top - bottom
        n = len(self.items)
        if not n:
            return
        peak = max(v for _, v in self.items) or 1
        slot = w / n
        bar_w = min(slot * 0.56, 64)
        # guide lines
        p.setPen(QPen(qc(C.LINE, 120), 1, Qt.PenStyle.DashLine))
        for i in range(4):
            y = top + plot_h * i / 3
            p.drawLine(QPointF(0, y), QPointF(w, y))
        for i, (name, value) in enumerate(self.items):
            cx = slot * (i + 0.5)
            bh = max(4.0, plot_h * value / peak)
            rect = QRectF(cx - bar_w / 2, top + plot_h - bh, bar_w, bh)
            is_peak = value == peak
            grad = QLinearGradient(rect.topLeft(), rect.bottomLeft())
            grad.setColorAt(0, QColor(C.TEAL_HI if is_peak else C.TEAL))
            grad.setColorAt(1, qc(C.TEAL_LO, 150 if is_peak else 110))
            path = QPainterPath()
            path.addRoundedRect(rect, 7, 7)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(grad)
            p.drawPath(path)
            p.setPen(QColor(C.TEXT if is_peak else "#B9C7E4"))
            p.setFont(font(12, "semi"))
            p.drawText(QRectF(cx - slot / 2, rect.top() - 22, slot, 18), Qt.AlignmentFlag.AlignCenter, fmt_int(value))
            p.setPen(QColor(C.MUTE))
            p.setFont(font(12))
            p.drawText(QRectF(cx - slot / 2, h - bottom + 6, slot, 20), Qt.AlignmentFlag.AlignCenter, name)
