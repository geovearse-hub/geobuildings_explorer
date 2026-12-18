from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QFrame

from ..charts import RingProgress
from ..footprint_map import FootprintMap
from ..theme import C
from ..widgets import IconBadge, SectionCard, chip, clear_layout, hbox, label, set_chip, vbox
from .base import Dot, Page, SourceList, fact
from ...core.i18n import tr

LEVEL = {"info": C.MICROSOFT, "success": C.SUCCESS, "warning": C.WARNING, "error": C.DANGER}
STATUS_TONE = {"running": "teal", "done": "success", "stopped": "warning", "failed": "danger", "idle": "info"}
LOG_LINES = 14


class StepRow(QFrame):
    def __init__(self, index: int, step, parent=None):
        super().__init__(parent)
        self.setObjectName("Row")
        lay = hbox((8, 8, 8, 8), 12)
        self.setLayout(lay)
        self.icon = IconBadge("clock", C.MUTE, 34, 17)
        lay.addWidget(self.icon, 0, Qt.AlignmentFlag.AlignTop)
        col = vbox(spacing=1)
        self.title = label("%d. %s" % (index, tr(step.title)), "h3")
        col.addWidget(self.title)
        col.addWidget(label(step.detail, "small", wrap=True))
        lay.addLayout(col, 1)
        self.duration = label("", "small")
        lay.addWidget(self.duration, 0, Qt.AlignmentFlag.AlignTop)

    def update_step(self, step, job_running: bool) -> None:
        state = step.state
        if state == "done":
            self.icon._color = C.SUCCESS
            self.icon.set_icon("check")
        elif state == "running":
            self.icon._color = C.TEAL if job_running else C.WARNING
            self.icon.set_icon("pulse" if job_running else "pause")
        elif state == "failed":
            self.icon._color = C.DANGER
            self.icon.set_icon("close")
        else:
            self.icon._color = C.MUTE
            self.icon.set_icon("clock")
        self.title.setStyleSheet("QLabel { color: %s; }" % (C.MUTE if state == "pending" else C.TEXT))
        self.duration.setText("%d%%" % round(step.progress * 100) if state == "running" and job_running else tr(step.duration))


class ProcessingPage(Page):
    def build(self):
        self._job = None
        self._log_len = -1
        top = hbox(spacing=16)
        summary = SectionCard(tr("ملخص التقدّم"), "pulse", tr("نظرة سريعة على المهمة الجارية"), C.TEAL)
        head = hbox(spacing=20)
        self.ring = RingProgress(0.0, tr("التقدّم الكلي"), 156)
        head.addWidget(self.ring)
        col = vbox(spacing=8)
        self.status_chip = chip("", "teal")
        col.addWidget(self.status_chip, 0, Qt.AlignmentFlag.AlignLeft)  # AlignLeft = leading edge
        f1, self.f_elapsed = fact(tr("الوقت المنقضي"), "", ltr=True)
        f2, self.f_eta = fact(tr("الوقت المتبقي المتوقع"))
        f3, self.f_items = fact(tr("العناصر المعالَجة"))
        for f in (f1, f2, f3):
            col.addWidget(f)
        head.addLayout(col, 1)
        summary.body.addLayout(head)
        self.sources = SourceList()
        summary.body.addWidget(self.sources)
        top.addWidget(summary, 5)

        mapcard = SectionCard(tr("المنطقة قيد المعالجة"), "map", None, C.MICROSOFT)
        self.map = FootprintMap(seed=7)
        self.map.setMinimumHeight(360)
        mapcard.body.addWidget(self.map, 1)
        top.addWidget(mapcard, 6)
        self.root.addLayout(top)

        bottom = hbox(spacing=16)
        self.steps_card = SectionCard(tr("مراحل المعالجة"), "layers", tr("خمس مراحل متتابعة"), C.GOOGLE)
        self.step_rows = []
        bottom.addWidget(self.steps_card, 5)
        self.log_card = SectionCard(tr("سجل العمليات"), "code", tr("آخر الأحداث بحسب وقت وقوعها"), C.OSM)
        bottom.addWidget(self.log_card, 6)
        self.root.addLayout(bottom)

    def _rebuild_steps(self, job):
        clear_layout(self.steps_card.body)
        self.step_rows = []
        for i, st in enumerate(job.steps, 1):
            row = StepRow(i, st)
            self.steps_card.body.addWidget(row)
            self.step_rows.append(row)

    def _rebuild_log(self, job):
        clear_layout(self.log_card.body)
        entries = job.log[-LOG_LINES:]
        if not entries:
            self.log_card.body.addWidget(label(tr("لم يبدأ أي إجراء بعد."), "muted"))
        for time, level, text in entries:
            row = hbox(spacing=10)
            t = label(time, "small", ltr=True)
            t.setFixedWidth(62)
            row.addWidget(t, 0, Qt.AlignmentFlag.AlignTop)
            row.addWidget(Dot(LEVEL.get(level, C.MICROSOFT), 9), 0, Qt.AlignmentFlag.AlignTop)
            msg = label(text, None, wrap=True)
            msg.setStyleSheet("QLabel { font-size: 13px; }")
            row.addWidget(msg, 1)
            self.log_card.body.addLayout(row)
        self._log_len = len(job.log)

    def refresh(self):
        job = self.session.job
        if job is not self._job:
            self._job = job
            self._rebuild_steps(job)
            self._log_len = -1
        set_chip(self.status_chip, job.status_text, STATUS_TONE[job.status])
        self.ring.set_value(job.overall(), tr("التقدّم الكلي") if job.running else job.status_text)
        self.f_elapsed.setText(job.elapsed_text())
        self.f_eta.setText(tr(job.eta_text))
        self.f_items.setText(tr(job.processed_text))
        self.sources.sync(job.sources)
        for row, st in zip(self.step_rows, job.steps):
            row.update_step(st, job.running)
        if len(job.log) != self._log_len:
            self._rebuild_log(job)
        a = self.session.area
        self.map.set_footprints(self.session.footprints())
        self.map.configure(seed=a.seed, width_km=a.width_km, caption=a.name, ring=self.session.map_ring())
        self.map.set_scanning(job.running)
