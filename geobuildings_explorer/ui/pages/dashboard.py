from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFrame

from ...core import data
from ...core.data import fmt_int
from ..charts import RingProgress
from ..footprint_map import FootprintMap
from ..theme import C, SOURCE_COLOR
from ..widgets import SectionCard, StatCard, chip, clear_layout, hbox, label, set_chip, vbox
from .base import Dot, JobRow, Page, SHORT_NAME, SourceList, fact
from ...core.i18n import tr


class DashboardPage(Page):
    def build(self):
        hero = QFrame()
        hero.setObjectName("Hero")
        hl = hbox((22, 22, 22, 22), 26)
        hero.setLayout(hl)

        col = vbox(spacing=10)
        col.addWidget(label(tr("المنطقة الحالية"), "small"))
        self.area_name = label("", "title")
        col.addWidget(self.area_name)
        self.region = label("", "muted")
        col.addWidget(self.region)
        col.addSpacing(6)
        facts = hbox(spacing=10)
        f1, self.f_area = fact(tr("المساحة التقريبية"))
        f2, self.f_perimeter = fact(tr("المحيط"))
        f3, self.f_center = fact(tr("المركز (خط العرض، خط الطول)"), ltr=True)
        for f in (f1, f2, f3):
            facts.addWidget(f, 1)
        col.addLayout(facts)
        col.addSpacing(4)
        legend = hbox(spacing=16)
        self.legend = {}
        for kind in ("microsoft", "google", "osm", "overture"):
            dot = Dot(SOURCE_COLOR[kind], 10)
            text = label(SHORT_NAME[kind], "muted", ltr=True)
            legend.addWidget(dot)
            legend.addWidget(text)
            self.legend[kind] = (dot, text)
        legend.addStretch(1)
        col.addLayout(legend)
        col.addStretch(1)
        status = hbox(spacing=16)
        self.ring = RingProgress(0.0, tr("التقدّم الكلي"), 122)
        status.addWidget(self.ring)
        st = vbox(spacing=6)
        self.status_chip = chip(tr("قيد المعالجة"), "teal")
        st.addWidget(self.status_chip, 0, Qt.AlignmentFlag.AlignLeft)  # AlignLeft = leading edge
        self.stage = label("", "h3")
        st.addWidget(self.stage)
        self.stage_detail = label("", "small", wrap=True)
        st.addWidget(self.stage_detail)
        status.addLayout(st, 1)
        col.addLayout(status)
        hl.addLayout(col, 4)

        self.map = FootprintMap(seed=7)
        self.map.setMinimumHeight(330)
        hl.addWidget(self.map, 5)
        self.root.addWidget(hero)

        cards = hbox(spacing=14)
        self.c_unique = StatCard("building", tr("المباني الفريدة"), "—", "", C.TEAL)
        self.c_sources = StatCard("layers", tr("المصادر المفعّلة"), "—", "", C.MICROSOFT)
        self.c_area = StatCard("ruler", tr("مساحة البصمات"), "—", "", C.GOOGLE)
        self.c_progress = StatCard("pulse", tr("التقدّم الكلي"), "0%", "", C.SUCCESS)
        for c in (self.c_unique, self.c_sources, self.c_area, self.c_progress):
            cards.addWidget(c, 1)
        self.root.addLayout(cards)

        row = hbox(spacing=14)
        src = SectionCard(tr("تقدّم المصادر"), "database", tr("حالة التنزيل والقص لكل مصدر"), C.MICROSOFT)
        self.rows = SourceList()
        src.body.addWidget(self.rows)
        row.addWidget(src, 1)
        jobs = SectionCard(tr("آخر المهام"), "clock", tr("المهام الأخيرة على هذا الجهاز"), C.TEAL)
        self.jobs_body = jobs.body
        self._jobs_key = None
        row.addWidget(jobs, 1)
        self.root.addLayout(row)

    def _sync_jobs(self):
        s = self.session
        rows = data.RECENT_JOBS if s.sample else s.history_rows()
        if rows == self._jobs_key:
            return
        self._jobs_key = list(rows)
        clear_layout(self.jobs_body)
        if not rows:
            self.jobs_body.addWidget(label(tr("لا توجد مهام بعد. ستظهر هنا المهام التي تنفّذها في هذه الجلسة."), "muted", wrap=True))
        for title, sub, count, status_text, done in rows:
            self.jobs_body.addWidget(JobRow(title, sub, count, status_text, done))

    def refresh(self):
        s = self.session
        a = s.area
        self.area_name.setText(a.name)
        self.region.setText(a.region)
        self.f_area.setText(tr("%.1f كم²") % a.area_km2)
        self.f_perimeter.setText(tr("%.1f كم") % a.perimeter_km)
        self.f_center.setText(a.center_text)
        self.map.set_footprints(s.footprints())
        self.map.configure(seed=a.seed, width_km=a.width_km, caption=a.name, ring=s.map_ring())
        active = len(s.active_sources())
        self.c_sources.set_value(tr("%d من %d") % (active, len(data.SOURCES)), " · ".join(SHORT_NAME[x.kind] for x in s.active_sources()) or tr("لم يُحدَّد أي مصدر"))
        job = s.job
        self.c_unique.set_value(fmt_int(job.unique_count) if job.unique_count else "—",
                                (tr("بعد إزالة %s مبنى مكرراً") % fmt_int(job.duplicates)) if job.sample else
                                (tr("من %s مبنى خاماً") % fmt_int(job.raw_count) if job.raw_count else tr("لم يكتمل الاستخراج بعد")))
        self.c_area.set_value(tr("%.1f كم²") % job.footprint_km2 if job.footprint_km2 else "—",
                              tr("نحو %d%% من مساحة المنطقة") % round(job.footprint_km2 / a.area_km2 * 100) if job.footprint_km2 else "")
        for kind, (dot, text) in self.legend.items():
            on = s.enabled[kind]
            dot.set_state(alpha=255 if on else 70)
            text.setStyleSheet("QLabel { color: %s; }" % (C.TEXT if on else C.LINE))
            self.map.set_options(**{kind: on})
        self.rows.sync(job.sources, s.enabled)
        tone = {"running": "teal", "done": "success", "stopped": "warning", "failed": "danger"}.get(job.status, "info")
        set_chip(self.status_chip, job.status_text, tone)
        self.ring.set_value(job.overall(), tr("التقدّم الكلي") if job.running else job.status_text)
        self.c_progress.set_value("%d%%" % round(job.overall() * 100), job.stage_text())
        self.stage.setText(job.stage_text())
        self.stage_detail.setText(job.stage_detail())
        self._sync_jobs()
        self.map.set_scanning(job.running)
