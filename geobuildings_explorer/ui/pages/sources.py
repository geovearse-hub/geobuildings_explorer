from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFrame

from ...core import data
from ...core.data import fmt_int
from ..theme import C, SOURCE_COLOR
from ..widgets import (BarProgress, Card, IconBadge, IconLabel, Switch, chip, dim, divider, hbox, label, set_prop,
                       vbox)
from .base import Page


class SourceCard(QFrame):
    def __init__(self, info, on_toggle, sample=True, parent=None):
        super().__init__(parent)
        self.info = info
        self.available = sample or info.kind in data.AVAILABLE_SOURCES
        color = SOURCE_COLOR[info.kind]
        self.setObjectName("SourceCard")
        self.setProperty("active", True)
        lay = vbox((20, 18, 20, 20), 12)
        self.setLayout(lay)

        head = hbox(spacing=12)
        head.addWidget(IconBadge("building", color, 42, 21), 0, Qt.AlignmentFlag.AlignTop)
        names = vbox(spacing=2)
        en = label(info.english, "h2", wrap=True, ltr=True)
        names.addWidget(en)
        names.addWidget(label(info.arabic, "muted", wrap=True))
        head.addLayout(names, 1)
        self.switch = Switch(True)
        self.switch.toggled.connect(on_toggle)
        if not self.available:
            dim(self.switch, False, "هذا المصدر سيتوفر في مرحلة قادمة.")
        head.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(head)

        origin = hbox(spacing=8)
        origin.addWidget(chip(info.origin_label, "info" if info.origin_icon == "sparkle" else "success"))
        if not self.available:
            origin.addWidget(chip("قريباً", "warning"))
        origin.addStretch(1)
        lay.addLayout(origin)
        lay.addWidget(label(info.description, "muted", wrap=True))
        lay.addWidget(divider())

        for caption, value, ltr in (("الترخيص", info.license, False), ("التغطية", info.coverage, False),
                                    ("الصيغة", info.file_format, False), ("عدد المباني", fmt_int(info.count) if sample else ("يُحدَّد بعد الاستخراج" if self.available else "غير متاح بعد"), sample)):
            r = hbox(spacing=10)
            r.addWidget(label(caption, "small"))
            r.addStretch(1)
            v = label(value, "h3", wrap=True)
            if ltr:
                v.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            r.addWidget(v)
            lay.addLayout(r)
        lay.addWidget(divider())

        q = hbox(spacing=8)
        q.addWidget(label("جودة البيانات", "small"))
        q.addStretch(1)
        q.addWidget(chip(info.quality_label, "success" if info.quality >= 80 else "warning"))
        score = label("%d من 100" % info.quality, "small")
        q.addWidget(score)
        lay.addLayout(q)
        self.bar = BarProgress(info.quality / 100, color, 8)
        lay.addWidget(self.bar)
        lay.addSpacing(2)
        for text in info.highlights:
            h = hbox(spacing=8)
            h.addWidget(IconLabel("check", color, 16))
            h.addWidget(label(text, None, wrap=True), 1)
            lay.addLayout(h)
        lay.addStretch(1)

    def set_active(self, on: bool) -> None:
        on = bool(on) and self.available
        set_prop(self, "active", bool(on))
        if self.switch.isChecked() != on or self.switch._t != (1.0 if on else 0.0):
            self.switch.set_checked_silent(on)


class SourcesPage(Page):
    def build(self):
        row = hbox(spacing=16)
        self.cards = {}
        for info in data.SOURCES:
            card = SourceCard(info, lambda on, k=info.kind: self.session.set_source(k, on), self.session.sample)
            row.addWidget(card, 1)
            self.cards[info.kind] = card
        self.root.addLayout(row)

        summary = Card()
        sl = hbox((20, 14, 20, 14), 18)
        summary.setLayout(sl)
        sl.addWidget(IconBadge("check", C.SUCCESS, 36, 18))
        self.count_label = label("", "h2")
        sl.addWidget(self.count_label)
        sl.addStretch(1)
        self.raw_label = label("", "muted")
        sl.addWidget(self.raw_label)
        self.hint_chip = chip("", "success")
        sl.addWidget(self.hint_chip)
        self.root.addWidget(summary)

    def refresh(self):
        s = self.session
        active = s.active_sources()
        for kind, card in self.cards.items():
            card.set_active(s.enabled[kind])
        self.count_label.setText("المصادر المحددة: %d من %d" % (len(active), len(data.SOURCES)))
        if s.sample:
            self.raw_label.setText("إجمالي المباني الخام: %s" % fmt_int(sum(x.count for x in active)))
        else:
            self.raw_label.setText("يُحسب عدد المباني الفعلي بعد الاستخراج")
        if not active:
            self.hint_chip.setText("اختر مصدراً واحداً على الأقل")
            set_prop(self.hint_chip, "chip", "danger")
        elif len(active) == 1:
            self.hint_chip.setText("مصدر واحد: دون دمج")
            set_prop(self.hint_chip, "chip", "warning")
        else:
            self.hint_chip.setText("سيجري الدمج وإزالة التكرار")
            set_prop(self.hint_chip, "chip", "success")
