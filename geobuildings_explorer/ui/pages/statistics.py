from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QGridLayout, QPushButton

from ...core.data import fmt_int
from ..charts import BarChart, DonutChart
from ..theme import C, SOURCE_COLOR, icon
from ..widgets import BarProgress, SectionCard, StatCard, clear_layout, hbox, label, leading_align, vbox
from .base import Dot, Page, SHORT_NAME
from ...core.i18n import tr

TYPE_COLORS = [C.TEAL, C.MICROSOFT, C.GOOGLE, C.OSM, C.DANGER]
OTHER_COLOR = C.MUTE


def _density(zone) -> int:
    return round(zone[1] / zone[2]) if zone[2] else 0


class StatisticsPage(Page):
    def build(self):
        self._key = "unset"
        self.holder = vbox(spacing=18)
        self.root.addLayout(self.holder)

    # ------------------------------------------------------------------ states
    def _empty(self):
        card = SectionCard(tr("لا توجد نتائج بعد"), "barchart", tr("ستظهر الإحصائيات هنا بعد اكتمال أول عملية استخراج"), C.TEAL)
        card.body.addWidget(label(tr("حدّد المنطقة، ثم اضغط «بدء استخراج المباني». عند اكتمال المهمة تظهر هنا أعداد المباني ومساحاتها وتوزيعها."), "muted", wrap=True))
        btn = QPushButton(tr("بدء استخراج المباني"))
        btn.setObjectName("Primary")
        btn.setIcon(icon("play", C.INK, 18))
        btn.setMinimumHeight(46)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(lambda: self.shell.start_extraction())
        card.body.addWidget(btn, 0, Qt.AlignmentFlag.AlignLeft)
        self.holder.addWidget(card)

    def _populate(self, st):
        avg = st.avg_area
        cards = hbox(spacing=14)
        cards.addWidget(StatCard("building", tr("المباني الفريدة"), fmt_int(st.total), tr("من %s عنصراً خاماً") % fmt_int(st.raw), C.TEAL), 1)
        cards.addWidget(StatCard("ruler", tr("متوسط مساحة المبنى"), tr("%d م²") % round(avg), tr("المساحة الكلية %.1f كم²") % st.footprint_km2, C.GOOGLE), 1)
        if st.sample:
            cards.addWidget(StatCard("archive", tr("نسبة التكرار"), "%.1f%%" % (st.duplicates / st.raw * 100), tr("أُزيل %s مبنى مكرراً") % fmt_int(st.duplicates), C.DANGER), 1)
        else:
            excluded = max(0, st.raw - st.duplicates - st.total)
            cards.addWidget(StatCard("archive", tr("المباني المستبعدة"), fmt_int(excluded), tr("خارج الحدود أو خارج نطاق المساحة، بعد إزالة %s تكراراً") % fmt_int(st.duplicates), C.DANGER), 1)
        cards.addWidget(StatCard("hex", tr("كثافة المباني"), fmt_int(st.density), tr("مبنى لكل كيلومتر مربع"), C.OSM), 1)
        self.holder.addLayout(cards)

        row = hbox(spacing=16)
        if st.sample or not st.by_type or len(st.by_source) > 1:
            title, sub, segs, center, caption = tr("مساهمة المصادر"), tr("المباني الفريدة بعد الدمج"), \
                [(n, v, SOURCE_COLOR[k]) for k, n, v in st.by_source], fmt_int(st.total), tr("مبنى فريد")
            legend_rows = [(SOURCE_COLOR[k], SHORT_NAME.get(k, n), v, True) for k, n, v in st.by_source]
        else:
            top, rest = st.by_type[:5], st.by_type[5:]
            items = list(top) + ([(tr("أخرى"), sum(v for _, v in rest))] if rest else [])
            colors = [C.MUTE if n == "غير مصنّف" else TYPE_COLORS[i % len(TYPE_COLORS)] for i, (n, _) in enumerate(items)]
            if rest:
                colors[-1] = OTHER_COLOR
            segs = [(tr(n), v, c) for (n, v), c in zip(items, colors)]
            only = st.by_source[0][0] if len(st.by_source) == 1 else ""
            title, sub, center, caption = tr("التوزيع حسب نوع المبنى"), tr("كما هو مصنّف في Overture") if only == "overture" else tr("كما هو موسوم في OpenStreetMap"), fmt_int(st.total), tr("مبنى")
            legend_rows = [(c, tr(n), v, False) for (n, v), c in zip(items, colors)]
        donut_card = SectionCard(title, "layers", sub, C.MICROSOFT)
        body = hbox(spacing=18)
        body.addWidget(DonutChart(segs, center, caption), 1)
        legend = vbox(spacing=10)
        legend.addStretch(1)
        total = sum(v for *_, v, _l in legend_rows) or 1
        for color, name, value, latin in legend_rows:
            r = hbox(spacing=9)
            r.addWidget(Dot(color, 11))
            col = vbox(spacing=0)
            col.addWidget(label(name, "h3", ltr=latin))
            col.addWidget(label(tr("%s مبنى · %.1f%%") % (fmt_int(value), value / total * 100), "small"))
            r.addLayout(col)
            legend.addLayout(r)
        legend.addStretch(1)
        body.addLayout(legend, 1)
        donut_card.body.addLayout(body)
        row.addWidget(donut_card, 5)

        size_card = SectionCard(tr("التوزيع حسب مساحة المبنى (م²)"), "barchart", tr("عدد المباني في كل فئة مساحية"), C.TEAL)
        size_card.body.addWidget(BarChart([(tr(name), count) for name, count in st.sizes]), 1)
        row.addWidget(size_card, 6)
        self.holder.addLayout(row)

        zones = SectionCard(tr("التوزيع حسب النطاق"), "map", tr("كثافة المباني لكل كيلومتر مربع داخل كل نطاق"), C.GOOGLE)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        grid.setVerticalSpacing(11)
        for col, text in enumerate((tr("النطاق"), tr("المباني"), tr("المساحة (كم²)"), tr("متوسط المبنى (م²)"), tr("الكثافة (مبنى/كم²)"))):
            grid.addWidget(label(text, "small"), 0, col)
        peak = max((_density(z) for z in st.zones), default=1) or 1
        for i, z in enumerate(st.zones, 1):
            name, count, km2, avg_m2 = z
            grid.addWidget(label(name, "h3"), i, 0)
            for c, text in ((1, fmt_int(count)), (2, "%.1f" % km2), (3, str(avg_m2))):
                num = label(text, "mono")
                num.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
                num.setAlignment(leading_align() | Qt.AlignmentFlag.AlignVCenter)
                grid.addWidget(num, i, c)
            cell = hbox(spacing=10)
            cell.addWidget(BarProgress(_density(z) / peak, C.TEAL if _density(z) == peak else C.TEAL_LO, 8), 1)
            v = label(fmt_int(_density(z)), "mono")
            v.setFixedWidth(52)
            v.setLayoutDirection(Qt.LayoutDirection.LeftToRight)
            cell.addWidget(v)
            grid.addLayout(cell, i, 4)
        for c, stretch in enumerate((3, 2, 2, 2, 5)):
            grid.setColumnStretch(c, stretch)
        zones.body.addLayout(grid)
        self.holder.addWidget(zones)

    # ------------------------------------------------------------------ view
    def refresh(self):
        s = self.session
        key = ("sample",) if s.sample else ("real", id(s.job.result))
        if key == self._key:
            return
        self._key = key
        clear_layout(self.holder)
        st = s.stats()
        if st is None:
            self._empty()
        else:
            self._populate(st)
