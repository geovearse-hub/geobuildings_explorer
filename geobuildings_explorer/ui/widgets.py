"""Reusable right-to-left building blocks. Everything here uses only qgis.PyQt."""
from __future__ import annotations

from qgis.PyQt.QtCore import (QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, QTimer,
                              QVariantAnimation, pyqtSignal)
from qgis.PyQt.QtGui import QColor, QFontMetrics, QLinearGradient, QPainter, QPen
from qgis.PyQt.QtWidgets import (QAbstractButton, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel,
                                 QSizePolicy, QSlider, QVBoxLayout, QWidget)

from ..core.i18n import is_rtl, tr
from .theme import C, font, icon_pixmap, qc, rgba

AA = QPainter.RenderHint.Antialiasing
RTL = Qt.LayoutDirection.RightToLeft


def set_prop(widget: QWidget, name: str, value) -> None:
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)
    widget.update()


def rtl_text(text: str) -> str:
    """Latin-first strings otherwise start a left-to-right paragraph inside an Arabic layout."""
    return "\u200f" + text if is_rtl() and text and text[0].isascii() and text[0].isalpha() else text


def leading_align() -> Qt.AlignmentFlag:
    """Visual edge where a line starts in the current language, for left-to-right text kept inside the layout."""
    return Qt.AlignmentFlag.AlignRight if is_rtl() else Qt.AlignmentFlag.AlignLeft


def label(text: str = "", role: str | None = None, wrap: bool = False, ltr: bool = False) -> QLabel:
    text = tr(text)
    lab = QLabel(text if ltr else rtl_text(text))
    if role:
        lab.setProperty("role", role)
    lab.setWordWrap(wrap)
    if ltr:
        lab.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        lab.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
    return lab


def chip(text: str, tone: str = "teal") -> QLabel:
    lab = QLabel(tr(text))
    lab.setProperty("chip", tone)
    lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
    lab.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
    lab.setFixedHeight(24)
    return lab


def set_chip(lab: QLabel, text: str, tone: str) -> None:
    lab.setText(tr(text))
    set_prop(lab, "chip", tone)


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    return line


def vbox(margins=(0, 0, 0, 0), spacing=0) -> QVBoxLayout:
    lay = QVBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return lay


def hbox(margins=(0, 0, 0, 0), spacing=0) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setContentsMargins(*margins)
    lay.setSpacing(spacing)
    return lay


def clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        if item.widget() is not None:
            item.widget().deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def transparent(*widgets: QWidget) -> None:
    for w in widgets:
        w.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)


# --------------------------------------------------------------------------- icons
class IconBadge(QWidget):
    def __init__(self, name: str, color: str = C.TEAL, size: int = 40, icon_size: int = 20, parent=None):
        super().__init__(parent)
        self._name, self._color, self._icon = name, color, icon_size
        self.setFixedSize(size, size)

    def set_icon(self, name: str, color: str | None = None) -> None:
        self._name = name
        if color:
            self._color = color
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(qc(self._color, 70), 1))
        p.setBrush(qc(self._color, 36))
        p.drawRoundedRect(r, r.width() * 0.3, r.width() * 0.3)
        pm = icon_pixmap(self._name, self._color, self._icon)
        p.drawPixmap(QPointF((self.width() - self._icon) / 2, (self.height() - self._icon) / 2), pm)


class IconLabel(QLabel):
    def __init__(self, name: str, color: str = C.MUTE, size: int = 18, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.setPixmap(icon_pixmap(name, color, size))

    def set_icon(self, name: str, color: str) -> None:
        self.setPixmap(icon_pixmap(name, color, self.width()))


# --------------------------------------------------------------------------- cards
class Card(QFrame):
    def __init__(self, parent=None, name: str = "Card"):
        super().__init__(parent)
        self.setObjectName(name)


class SectionCard(Card):
    """Card with an icon + title header and a body layout."""

    def __init__(self, title: str, icon_name: str | None = None, subtitle: str | None = None,
                 color: str = C.TEAL, parent=None):
        super().__init__(parent)
        outer = vbox((20, 18, 20, 20), 16)
        self.setLayout(outer)
        head = hbox(spacing=12)
        if icon_name:
            head.addWidget(IconBadge(icon_name, color, 38, 19), 0, Qt.AlignmentFlag.AlignTop)
        col = vbox(spacing=2)
        self.title_label = label(title, "h2")
        col.addWidget(self.title_label)
        if subtitle:
            col.addWidget(label(subtitle, "small", wrap=True))
        head.addLayout(col, 1)
        self.header = head
        outer.addLayout(head)
        self.body = vbox(spacing=12)
        outer.addLayout(self.body, 1)

    def add_header_widget(self, w: QWidget) -> None:
        self.header.addWidget(w, 0, Qt.AlignmentFlag.AlignTop)


class StatCard(Card):
    def __init__(self, icon_name: str, caption: str, value: str, hint: str = "", color: str = C.TEAL, parent=None):
        super().__init__(parent)
        lay = vbox((18, 16, 18, 16), 8)
        self.setLayout(lay)
        top = hbox(spacing=10)
        top.addWidget(IconBadge(icon_name, color, 34, 17))
        top.addWidget(label(caption, "muted"), 1)
        lay.addLayout(top)
        self.value = label(value, "num")   # label() translates its text
        self.value.setStyleSheet("QLabel { font-size: 30px; font-weight: 700; color: %s; }" % C.TEXT)
        lay.addWidget(self.value)
        self.hint = label(hint, "small", wrap=True)
        self.hint.setStyleSheet("QLabel { color: %s; font-size: 12px; }" % color)
        lay.addWidget(self.hint)
        lay.addStretch(1)

    def set_value(self, text: str, hint: str | None = None) -> None:
        self.value.setText(tr(text))
        if hint is not None:
            self.hint.setText(tr(hint))


class Tile(QFrame):
    """Selectable row/tile. Emits clicked; the owner keeps exclusivity."""
    clicked = pyqtSignal()

    def __init__(self, icon_name: str, title: str, hint: str = "", color: str = C.TEAL,
                 trailing: QWidget | None = None, obj: str = "Tile", parent=None):
        super().__init__(parent)
        self.setObjectName(obj)
        self.setProperty("selected", False)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        lay = hbox((14, 11, 14, 11), 12)
        self.setLayout(lay)
        self.badge = IconBadge(icon_name, color, 38, 19)
        lay.addWidget(self.badge)
        col = vbox(spacing=1)
        self.title = label(title, "h3")
        col.addWidget(self.title)
        self.hint = label(hint, "small", wrap=True)
        if hint:
            col.addWidget(self.hint)
        lay.addLayout(col, 1)
        self.trailing = trailing
        if trailing is not None:
            lay.addWidget(trailing)
        transparent(self.badge, self.title, self.hint)
        if trailing is not None:
            transparent(trailing)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)

    def set_selected(self, on: bool) -> None:
        set_prop(self, "selected", bool(on))


# --------------------------------------------------------------------------- controls
def dim(widget, enabled: bool, tip: str = "") -> None:
    """Enables or greys out a whole control (used for options that are not available yet)."""
    widget.setEnabled(enabled)
    widget.setGraphicsEffect(None if enabled else _opacity(widget, 0.42))
    widget.setToolTip("" if enabled else tip)


def _opacity(parent, value):
    effect = QGraphicsOpacityEffect(parent)
    effect.setOpacity(value)
    return effect


class Switch(QAbstractButton):
    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(46, 26)
        self._t = 1.0 if checked else 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._tick)
        self.toggled.connect(self._on_toggled)

    def set_checked_silent(self, on: bool) -> None:
        """Sets the state from outside without emitting `toggled`, and without animating."""
        self.blockSignals(True)
        self.setChecked(on)
        self.blockSignals(False)
        self._anim.stop()
        self._t = 1.0 if on else 0.0
        self.update()

    def _tick(self, value):
        self._t = float(value)
        self.update()

    def _on_toggled(self, on):
        self._anim.stop()
        self._anim.setStartValue(self._t)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        w, h = self.width(), self.height()
        t = self._t
        off, on = QColor(C.LINE), QColor(C.TEAL)
        track = QColor(int(off.red() + (on.red() - off.red()) * t), int(off.green() + (on.green() - off.green()) * t),
                       int(off.blue() + (on.blue() - off.blue()) * t))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(track)
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        d = h - 8
        x = 4 + (w - d - 8) * t
        p.setBrush(QColor(C.INK) if t > 0.5 else QColor(C.TEXT))
        p.drawEllipse(QRectF(x, 4, d, d))
        if self.hasFocus():
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qc(C.TEAL_HI, 140), 1.5))
            p.drawRoundedRect(QRectF(0.75, 0.75, w - 1.5, h - 1.5), h / 2, h / 2)


class CheckBox(QAbstractButton):
    def __init__(self, text: str, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setText(tr(text))
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(font(14))
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)

    def sizeHint(self):
        return QSize(QFontMetrics(self.font()).horizontalAdvance(self.text()) + 38, 28)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        p.setLayoutDirection(self.layoutDirection())  # base direction for mixed Arabic/Latin text
        rtl = self.layoutDirection() == RTL
        box = 20
        bx = self.width() - box - 1 if rtl else 1
        rect = QRectF(bx, (self.height() - box) / 2, box, box)
        on = self.isChecked()
        p.setPen(QPen(QColor(C.TEAL if on else C.MUTE), 1.4))
        p.setBrush(qc(C.TEAL, 255) if on else qc(C.NAVY))
        p.drawRoundedRect(rect.adjusted(0.7, 0.7, -0.7, -0.7), 6, 6)
        if on:
            p.drawPixmap(QPointF(rect.x() + 3, rect.y() + 3), icon_pixmap("check", C.INK, 14, 2.6))
        p.setPen(QColor(C.TEXT))
        p.setFont(self.font())
        text_rect = QRectF(0, 0, self.width() - box - 10, self.height())
        if rtl:
            p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())  # leading edge = right in RTL
        else:
            text_rect.moveLeft(box + 10)
            p.drawText(text_rect, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text())


class BarProgress(QWidget):
    """Thin progress bar. Fills from the right edge in a right-to-left layout."""

    def __init__(self, value: float = 0.0, color: str | None = None, height: int = 8, parent=None):
        super().__init__(parent)
        self._value, self._color = value, color
        self.setFixedHeight(height)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_value(self, value: float, color: str | None = None) -> None:
        self._value = max(0.0, min(1.0, value))
        if color:
            self._color = color
        self.update()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(AA)
        w, h = self.width(), self.height()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(C.LINE, 150))
        p.drawRoundedRect(QRectF(0, 0, w, h), h / 2, h / 2)
        fw = w * self._value
        if fw <= 0:
            return
        x = w - fw if self.layoutDirection() == RTL else 0
        if self._color:
            p.setBrush(QColor(self._color))
        else:
            grad = QLinearGradient(x, 0, x + fw, 0)
            grad.setColorAt(0, QColor(C.TEAL_LO))
            grad.setColorAt(1, QColor(C.TEAL_HI))
            p.setBrush(grad)
        p.drawRoundedRect(QRectF(x, 0, max(fw, h), h), h / 2, h / 2)


class SliderRow(QFrame):
    """Title + description + live value + slider. Values snap to `step`."""
    valueChanged = pyqtSignal(object)

    def __init__(self, title: str, desc: str, lo, hi, step, value, fmt=lambda v: str(v), parent=None):
        super().__init__(parent)
        self._lo, self._step, self._fmt = lo, step, fmt
        self._is_int = isinstance(step, int) and isinstance(lo, int)
        lay = vbox(spacing=6)
        self.setLayout(lay)
        top = hbox(spacing=10)
        col = vbox(spacing=1)
        col.addWidget(label(title, "h3"))
        col.addWidget(label(desc, "small", wrap=True))
        top.addLayout(col, 1)
        self.value_label = label("", "teal")
        self.value_label.setStyleSheet("QLabel { color: %s; font-size: 16px; font-weight: 700; }" % C.TEAL_HI)
        self.value_label.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        top.addWidget(self.value_label, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(top)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        self.slider.setRange(0, int(round((hi - lo) / step)))
        self.slider.setFixedHeight(26)
        self.slider.setCursor(Qt.CursorShape.PointingHandCursor)
        lay.addWidget(self.slider)
        self.set_value(value)
        self.slider.valueChanged.connect(self._on_slider)

    def _value_at(self, i: int):
        v = self._lo + i * self._step
        return int(v) if self._is_int else round(v, 2)

    def _on_slider(self, i: int):
        v = self._value_at(i)
        self.value_label.setText(self._fmt(v))
        self.valueChanged.emit(v)

    def set_value(self, value) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(int(round((value - self._lo) / self._step)))
        self.slider.blockSignals(False)
        self.value_label.setText(self._fmt(self._value_at(self.slider.value())))


class SettingRow(QFrame):
    """Title/description on the start side, control on the end side."""

    def __init__(self, title: str, desc: str, control: QWidget, parent=None):
        super().__init__(parent)
        lay = hbox(spacing=16)
        self.setLayout(lay)
        col = vbox(spacing=1)
        col.addWidget(label(title, "h3"))
        if desc:
            col.addWidget(label(desc, "small", wrap=True))
        lay.addLayout(col, 1)
        lay.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)


# --------------------------------------------------------------------------- navigation
class NavButton(QAbstractButton):
    def __init__(self, icon_name: str, title: str, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(50)
        self.setMouseTracking(True)
        self._icon, self._title = icon_name, tr(title)
        self._badge, self._tone, self._hover = "", "mute", False
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)

    def set_badge(self, text: str, tone: str = "mute") -> None:
        self._badge, self._tone = text, tone
        self.update()

    def enterEvent(self, event):
        self._hover = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event):
        self._hover = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event):
        from .theme import TONE_COLOR
        p = QPainter(self)
        p.setRenderHint(AA)
        p.setLayoutDirection(self.layoutDirection())
        W, H = self.width(), self.height()
        rtl = self.layoutDirection() == RTL

        def fx(x, w):  # design in LTR, mirror for RTL
            return W - x - w if rtl else x

        body = QRectF(10, 3, W - 20, H - 6)
        sel = self.isChecked()
        if sel:
            p.setPen(QPen(qc(C.TEAL, 95), 1))
            p.setBrush(qc(C.TEAL, 30))
            p.drawRoundedRect(body, 12, 12)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(C.TEAL))
            p.drawRoundedRect(QRectF(W - 3 if rtl else 0, 14, 3, H - 28), 1.5, 1.5)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("#FFFFFF", 10))
            p.drawRoundedRect(body, 12, 12)
        ix = fx(24, 22)
        p.drawPixmap(QPointF(ix, (H - 22) / 2), icon_pixmap(self._icon, C.TEAL_HI if sel else C.MUTE, 22))
        badge_w = 0
        if self._badge:
            bf = font(11, "semi")
            fm = QFontMetrics(bf)
            badge_w = fm.horizontalAdvance(self._badge) + 18
            bx = fx(W - 22 - badge_w, badge_w)
            color = TONE_COLOR.get(self._tone, C.MUTE)
            p.setPen(QPen(qc(color, 90), 1))
            p.setBrush(qc(color, 34))
            p.drawRoundedRect(QRectF(bx, (H - 22) / 2, badge_w, 22), 11, 11)
            p.setPen(QColor(color))
            p.setFont(bf)
            p.drawText(QRectF(bx, (H - 22) / 2, badge_w, 22), Qt.AlignmentFlag.AlignCenter, self._badge)
        tw = W - 24 - 22 - 12 - 22 - (badge_w + 8 if badge_w else 0)
        tx = fx(24 + 22 + 12, tw)
        p.setPen(QColor(C.TEXT if sel else "#B9C7E4"))
        p.setFont(font(15, "semi" if sel else "regular"))
        p.drawText(QRectF(tx, 0, tw, H), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)


# --------------------------------------------------------------------------- toast
class Toast(QFrame):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setStyleSheet(
            "QFrame#Toast { background: %s; border: 1px solid %s; border-radius: 12px; }" % (C.CARD_HI, rgba(C.TEAL, 0.55)))
        lay = hbox((16, 12, 18, 12), 10)
        self.setLayout(lay)
        self._icon = IconLabel("info", C.TEAL_HI, 20)
        lay.addWidget(self._icon)
        self._text = label("")
        self._text.setStyleSheet("QLabel { font-size: 14px; font-weight: 600; }")
        lay.addWidget(self._text)
        self._fx = QGraphicsOpacityEffect(self)
        self._fx.setOpacity(0.0)
        self.setGraphicsEffect(self._fx)
        self._anim = QPropertyAnimation(self._fx, b"opacity", self)
        self._anim.setDuration(220)
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._anim.finished.connect(self._after_anim)
        self._hiding = False
        self.hide()

    def show_message(self, text: str, tone: str = "info") -> None:
        icon_name, color = {"info": ("info", C.TEAL_HI), "warning": ("warning", C.WARNING),
                            "success": ("check", C.SUCCESS), "error": ("close", C.DANGER)}.get(tone, ("info", C.TEAL_HI))
        self._icon.set_icon(icon_name, color)
        self._text.setText(tr(text))
        self.adjustSize()
        self.reposition()
        self._hiding = False
        self.show()
        self.raise_()
        self._anim.stop()
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(1.0)
        self._anim.start()
        self._timer.start(6500 if tone in ("error", "warning") else 3500)

    def clear(self) -> None:
        """Drops the message that is showing (it would stay in the old language)."""
        self._timer.stop()
        self._anim.stop()
        self._fx.setOpacity(0.0)
        self._text.setText("")
        self.hide()

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            self.move((parent.width() - self.width()) // 2, parent.height() - self.height() - 124)

    def _fade_out(self) -> None:
        self._hiding = True
        self._anim.stop()
        self._anim.setStartValue(self._fx.opacity())
        self._anim.setEndValue(0.0)
        self._anim.start()

    def _after_anim(self) -> None:
        if self._hiding:
            self.hide()
