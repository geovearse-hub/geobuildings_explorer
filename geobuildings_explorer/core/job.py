"""State of one extraction job. Pure Python: the worker fills it, the pages only read it."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from . import data
from .i18n import tr

STATUS_TEXT = {"idle": "جاهزة", "running": "قيد المعالجة", "done": "اكتملت", "stopped": "متوقفة", "failed": "فشلت"}
SOURCE_STATUS = {"waiting": "في الانتظار", "running": "قيد التنزيل", "done": "اكتمل", "failed": "فشل", "stopped": "متوقف"}


@dataclass
class SourceState:
    kind: str
    english: str
    total: int = 0
    progress: float = 0.0
    state: str = "waiting"

    @property
    def status_text(self) -> str:
        return tr(SOURCE_STATUS[self.state])


class JobState:
    def __init__(self, area_name: str = ""):
        self.area_name = area_name
        self.status = "idle"
        self.steps: List[data.Step] = data.make_steps()
        for s in self.steps:
            s.state, s.progress, s.duration = "pending", 0.0, "—"
        self.sources: Dict[str, SourceState] = {}
        self.log: List[tuple] = []
        self.started: Optional[float] = None
        self.finished: Optional[float] = None
        self.processed_text = "—"
        self.eta_text = "—"
        self.raw_count = 0
        self.unique_count = 0
        self.duplicates = 0
        self.footprint_km2 = 0.0
        self.error = ""
        self.result = None            # ResultSet once a real job succeeds
        self.sample = False
        self._step_started: Dict[int, float] = {}

    # ------------------------------------------------------------------ factory
    @classmethod
    def sample_job(cls) -> "JobState":
        job = cls(tr("مدينة دمنهور"))
        job.sample = True
        job.status = "running"
        job.steps = data.make_steps()
        job.sources = {k: SourceState(k, en, total, pct / 100, "done" if pct >= 100 else "running")
                       for k, en, total, pct, _ in data.SOURCE_PROGRESS}
        job.log = [(t, lvl, msg) for t, lvl, msg in data.LOG]
        job.raw_count, job.unique_count = data.RAW_BUILDINGS, data.UNIQUE_BUILDINGS
        job.duplicates, job.footprint_km2 = data.DUPLICATES_REMOVED, data.FOOTPRINT_AREA_KM2
        job.processed_text = tr("24,981 من 54,306")
        job.eta_text = tr("نحو 3 دقائق")
        job.started = time.time() - 272
        return job

    # ------------------------------------------------------------------ progress
    @property
    def running(self) -> bool:
        return self.status == "running"

    def overall(self) -> float:
        if self.status == "done":
            return 1.0
        return sum(s.weight * s.progress for s in self.steps)

    @property
    def status_text(self) -> str:
        return tr(STATUS_TEXT[self.status])

    def current_step(self) -> int:
        """Index of the step being worked on (or the one where it stopped); the last one when everything is done."""
        for i, st in enumerate(self.steps):
            if st.state != "done":
                return i
        return len(self.steps) - 1

    def stage_text(self) -> str:
        n = len(self.steps)
        i = self.current_step()
        return {"idle": tr("لم تبدأ المعالجة بعد"), "running": tr("المرحلة %d من %d") % (i + 1, n),
                "done": tr("اكتملت جميع المراحل"), "stopped": tr("توقفت عند المرحلة %d من %d") % (i + 1, n),
                "failed": tr("فشلت عند المرحلة %d من %d") % (i + 1, n)}[self.status]

    def stage_detail(self) -> str:
        if self.status == "idle":
            return tr("حدّد المنطقة ثم اضغط «بدء استخراج المباني».")
        if self.status == "failed" and self.error:
            return self.error
        return tr(self.steps[self.current_step()].title)

    def elapsed_seconds(self) -> int:
        if self.sample:
            return 272
        if self.started is None:
            return 0
        return int((self.finished or time.time()) - self.started)

    def elapsed_text(self) -> str:
        s = self.elapsed_seconds()
        return "%02d:%02d:%02d" % (s // 3600, s % 3600 // 60, s % 60)

    def set_step(self, index: int, state: str, progress: float = None) -> None:
        step = self.steps[index]
        now = time.time()
        if state == "running" and index not in self._step_started:
            self._step_started[index] = now
        if state in ("done", "failed") and index in self._step_started:
            step.duration = _duration(now - self._step_started[index])
        step.state = state
        if progress is not None:
            step.progress = max(0.0, min(1.0, progress))
        elif state == "done":
            step.progress = 1.0

    def add_log(self, level: str, message: str, when: str = None) -> None:
        self.log.append((when or time.strftime("%H:%M:%S"), level, message))

    def source(self, kind: str, english: str) -> SourceState:
        if kind not in self.sources:
            self.sources[kind] = SourceState(kind, english)
        return self.sources[kind]

    def estimate_eta(self) -> None:
        p = self.overall()
        if not self.running or p < 0.03:
            return
        remaining = self.elapsed_seconds() * (1 - p) / p
        self.eta_text = tr("أقل من دقيقة") if remaining < 60 else tr("نحو %d دقيقة") % round(remaining / 60)

    def apply(self, event: tuple) -> None:
        """Applies one event produced by the extraction worker (main thread only)."""
        kind = event[0]
        if kind == "step":
            _, index, state, progress = event
            self.set_step(index, state, progress)
        elif kind == "log":
            self.add_log(event[1], event[2])
        elif kind == "source":
            _, key, english, state, progress, total = event
            src = self.source(key, english)
            src.state, src.progress, src.total = state, progress, total
        elif kind == "counts":
            _, raw, unique, dup, km2, text = event
            self.raw_count, self.unique_count, self.duplicates = raw, unique, dup
            if km2 is not None:
                self.footprint_km2 = km2
            self.processed_text = text
        self.estimate_eta()

    def finish(self, status: str) -> None:
        self.status = status
        self.finished = time.time()
        self.eta_text = "—"


def _duration(seconds: float) -> str:
    seconds = int(round(seconds))
    return "%02d:%02d:%02d" % (seconds // 3600, seconds % 3600 // 60, seconds % 60)
