from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import QAbstractItemView, QFrame, QHeaderView, QTableWidget, QTableWidgetItem

from ...core import data
from ...core.data import fmt_int
from ..footprint_map import FootprintMap
from ..theme import C, SOURCE_COLOR
from ..widgets import CheckBox, SectionCard, chip, hbox, label, leading_align, set_chip
from .base import Page, SHORT_NAME
from ...core.i18n import tr

COLUMNS = ("المعرّف", "المصدر", "المساحة (م²)", "الثقة", "النوع", "الطوابق", "المركز")
ROW_H = 38


class PreviewPage(Page):
    def build(self):
        card = SectionCard(tr("الخريطة"), "eye", tr("البصمات المستخرجة فوق المنطقة المحددة"), C.TEAL)
        self.count_chip = chip("", "teal")
        card.add_header_widget(self.count_chip)

        bar = QFrame()
        bar.setObjectName("Inset")
        bl = hbox((16, 8, 16, 8), 22)
        bar.setLayout(bl)
        self.map = FootprintMap(seed=7)
        self.map.setMinimumHeight(400)
        self.src_checks = {}
        self._src_on = {}
        for kind in ("microsoft", "google", "osm", "overture"):
            cb = CheckBox(SHORT_NAME[kind], True)
            cb.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            cb.toggled.connect(lambda on, k=kind: self.map.set_options(**{k: on}))
            bl.addWidget(cb)
            self.src_checks[kind] = cb
            self._src_on[kind] = True
        bl.addStretch(1)
        for text, flag, on in ((tr("تلوين حسب المصدر"), "color_by_source", True), (tr("حدود المنطقة"), "show_area", True), (tr("الشبكة"), "show_grid", True)):
            cb = CheckBox(text, on)
            cb.toggled.connect(lambda v, f=flag: self.map.set_options(**{f: v}))
            bl.addWidget(cb)
        card.body.addWidget(bar)
        card.body.addWidget(self.map, 1)
        self.root.addWidget(card)

        self.table_card = SectionCard(tr("جدول الخصائص"), "table", tr("عيّنة من أول السجلات"), C.MICROSOFT)
        self.rows_chip = chip("", "info")
        self.table_card.add_header_widget(self.rows_chip)
        t = QTableWidget(0, len(COLUMNS))
        t.setHorizontalHeaderLabels([tr(c) for c in COLUMNS])
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        t.setShowGrid(False)
        t.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        t.horizontalHeader().setHighlightSections(False)
        t.horizontalHeader().setMinimumSectionSize(48)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(len(COLUMNS) - 1, QHeaderView.ResizeMode.ResizeToContents)   # the centre never gets elided
        t.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        t.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.table = t
        self._rows_key = "unset"
        self.table_card.body.addWidget(t)
        self.empty_note = label(tr("لا توجد سجلات بعد. ستظهر عيّنة من المباني المستخرجة هنا."), "muted", wrap=True)
        self.table_card.body.addWidget(self.empty_note)
        self.root.addWidget(self.table_card)

    def _fill(self, rows, total):
        t = self.table
        t.setRowCount(len(rows))
        for r, (rid, kind, area, conf, typ, floors, centre) in enumerate(rows):
            t.setRowHeight(r, ROW_H)
            shown = rid if len(rid) <= 24 else rid[:12] + "\u2026" + rid[-6:]       # an Overture id is a 36-character UUID
            values = (shown, SHORT_NAME.get(kind, kind), "%.1f" % area, conf, tr(typ), floors, centre)
            for c, text in enumerate(values):
                if c in (0, 1, 2, 3, 6):  # Latin text and numbers: keep their own left-to-right order
                    text = "\u202a" + text + "\u202c"
                item = QTableWidgetItem(text)
                item.setTextAlignment(leading_align() | Qt.AlignmentFlag.AlignVCenter)
                if c == 1:
                    item.setForeground(QColor(SOURCE_COLOR.get(kind, C.TEXT)))
                if c == 4 and typ == "غير مصنّف":
                    item.setForeground(QColor(C.MUTE))
                if c == 0 and shown != rid:
                    item.setToolTip(rid)
                t.setItem(r, c, item)
        t.setFixedHeight(40 + ROW_H * len(rows) + 4 if rows else 0)
        t.setVisible(bool(rows))
        self.empty_note.setVisible(not rows)
        set_chip(self.rows_chip, tr("%d من %s سجلاً") % (len(rows), fmt_int(total)) if rows else tr("بلا سجلات"), "info")

    def refresh(self):
        s = self.session
        a = s.area
        key = ("sample",) if s.sample else ("real", id(s.job.result))
        if key != self._rows_key:
            self._rows_key = key
            if s.sample:
                self._fill(data.RECORDS, data.UNIQUE_BUILDINGS)
            else:
                res = s.job.result
                self._fill(res.records(10) if res else [], res.total if res else 0)
        total = data.UNIQUE_BUILDINGS if s.sample else (s.job.result.total if s.job.result else 0)
        set_chip(self.count_chip, tr("%s مبنى") % fmt_int(total) if total else tr("لا نتائج بعد"), "teal" if total else "info")
        self.map.set_footprints(s.footprints())
        self.map.configure(seed=a.seed, width_km=a.width_km, caption=a.name, ring=s.map_ring())
        for kind, cb in self.src_checks.items():
            on = s.enabled[kind] and (s.sample or kind in data.AVAILABLE_SOURCES)
            cb.setEnabled(on)
            if on != self._src_on[kind]:      # a source was switched on or off: its box and its buildings follow it
                self._src_on[kind] = on
                cb.blockSignals(True)
                cb.setChecked(on)
                cb.blockSignals(False)
                self.map.set_options(**{kind: on})
