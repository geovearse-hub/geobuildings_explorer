"""Page base class and small shared row widgets."""
from __future__ import annotations

from qgis.PyQt.QtCore import QRectF, Qt
from qgis.PyQt.QtGui import QPainter
from qgis.PyQt.QtWidgets import QFrame, QWidget

from ...core.data import SOURCES, fmt_int
from ..theme import C, SOURCE_COLOR, qc
from ..widgets import BarProgress, chip, clear_layout, hbox, label, leading_align, set_chip, vbox
from ...core.i18n import tr

SOURCE_BY_KIND = {s.kind: s for s in SOURCES}
SHORT_NAME = {"microsoft": "Microsoft", "google": "Google", "osm": "OpenStreetMap", "overture": "Overture"}


class Dot(QWidget):
    def __init__(self, color: str, size: int = 10, parent=None):
        super().__init__(parent)
        self._color, self._alpha = color, 255
        self.setFixedSize(size, size)

    def set_state(self, color: str | None = None, alpha: int = 255) -> None:
        if color:
            self._color = color
        self._alpha = alpha
        self.update()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(qc(self._color, self._alpha))
        p.drawEllipse(QRectF(self.rect()))


class Page(QWidget):
    """Every page gets the shared session and the shell (main window: notify, go, host, begin_pick)."""

    def __init__(self, session, shell):
        super().__init__()
        self.session, self.shell = session, shell
        self.notify, self.go, self.host = shell.notify, shell.go, shell.host
        self.root = vbox((28, 24, 28, 28), 18)
        self.setLayout(self.root)
        self.build()
        self.root.addStretch(1)
        self.session.changed.connect(self.on_changed)
        self.refresh()

    def build(self) -> None:  # pragma: no cover - overridden
        pass

    def refresh(self) -> None:
        pass

    def on_changed(self, _key: str) -> None:
        self.refresh()


def fact(caption: str, value: str = "", ltr: bool = False):
    """Small inset block: muted caption over a value. Returns (frame, value_label)."""
    frame = QFrame()
    frame.setObjectName("Inset")
    lay = vbox((14, 10, 14, 10), 2)
    frame.setLayout(lay)
    lay.addWidget(label(caption, "small"))
    val = label(value, "h3", ltr=ltr)
    if ltr:  # keep Latin values flush with the Arabic caption above them
        val.setAlignment(leading_align() | Qt.AlignmentFlag.AlignVCenter)
    lay.addWidget(val)
    return frame, val


class SourceProgressRow(QWidget):
    def __init__(self, kind: str, english: str, total: int, pct: int, status: str, parent=None):
        super().__init__(parent)
        self.kind = kind
        lay = vbox(spacing=7)
        self.setLayout(lay)
        top = hbox(spacing=9)
        self.dot = Dot(SOURCE_COLOR[kind], 10)
        top.addWidget(self.dot)
        self.name = label(english, "h3", ltr=True)
        top.addWidget(self.name)
        top.addStretch(1)
        self.status = chip(status, "info")
        top.addWidget(self.status)
        lay.addLayout(top)
        self.bar = BarProgress(0.0, SOURCE_COLOR[kind], 8)
        lay.addWidget(self.bar)
        bottom = hbox()
        self.count = label("", "small")
        bottom.addWidget(self.count)
        bottom.addStretch(1)
        self.percent = label("", "small")
        self.percent.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        bottom.addWidget(self.percent)
        lay.addLayout(bottom)
        self.update_state(total, pct / 100, status, "done" if pct >= 100 else "running")

    def update_state(self, total: int, progress: float, status_text: str, state: str) -> None:
        tone = {"done": "success", "failed": "danger", "stopped": "warning", "waiting": "mute"}.get(state, "info")
        set_chip(self.status, status_text, tone)
        self.bar.set_value(progress)
        self.count.setText(tr("%s مبنى") % fmt_int(total) if total else "—")
        self.percent.setText("%d%%" % round(progress * 100))

    def set_active(self, on: bool) -> None:
        self.dot.set_state(alpha=255 if on else 70)
        self.bar.set_value(self.bar._value, SOURCE_COLOR[self.kind] if on else C.LINE)
        self.name.setStyleSheet("" if on else "QLabel { color: %s; }" % C.MUTE)


class SourceList(QWidget):
    """Progress rows for the sources of a job; rebuilt only when the set of sources changes."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._lay = vbox(spacing=16)
        self.setLayout(self._lay)
        self._rows = {}

    def sync(self, sources: dict, enabled: dict | None = None) -> None:
        if list(self._rows) != list(sources):
            clear_layout(self._lay)
            self._rows = {}
            for kind, st in sources.items():
                row = SourceProgressRow(kind, st.english, st.total, 0, st.status_text)
                self._lay.addWidget(row)
                self._rows[kind] = row
        for kind, st in sources.items():
            row = self._rows[kind]
            row.update_state(st.total, st.progress, st.status_text, st.state)
            if enabled is not None:
                row.set_active(enabled.get(kind, True))


class JobRow(QFrame):
    def __init__(self, title: str, subtitle: str, count: str, status: str, complete: bool, parent=None):
        super().__init__(parent)
        self.setObjectName("Row")
        lay = hbox((10, 9, 10, 9), 12)
        self.setLayout(lay)
        col = vbox(spacing=1)
        col.addWidget(label(title, "h3"))
        col.addWidget(label(subtitle, "small"))
        lay.addLayout(col, 1)
        right = vbox(spacing=4)
        c = label(count, "mono")
        c.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        c.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
        right.addWidget(c, 0, Qt.AlignmentFlag.AlignLeft)
        tone = "success" if complete else ("teal" if status == "قيد المعالجة" else "warning")
        right.addWidget(chip(status, tone), 0, Qt.AlignmentFlag.AlignLeft)
        lay.addLayout(right)


def choose_save_path(parent, current: str, title: str, name_filter: str) -> str:
    """Native save dialog; returns '' when cancelled."""
    from qgis.PyQt.QtWidgets import QFileDialog
    path, _ = QFileDialog.getSaveFileName(parent, title, current, name_filter)
    return path or ""
