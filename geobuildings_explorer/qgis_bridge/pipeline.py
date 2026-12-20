"""Runs an extraction in a QgsTask and feeds a JobState on the main thread."""
from __future__ import annotations

import os
import queue
import traceback
from typing import Callable

from qgis.core import QgsApplication, QgsFeedback, QgsTask
from qgis.PyQt.QtCore import QObject, QTimer

from ..core import extract, osm
from ..core.job import JobState
from . import writer
from .geos import geos_overlap
from .network import QgisDownloader, QgisFetcher
from .overture import OvertureReader
from ..core.i18n import tr

DRAIN_MS = 200


def cache_folder() -> str:
    from qgis.core import QgsApplication as App
    return os.path.join(App.qgisSettingsDirPath(), "geobuildings_cache")


class ExtractionTask(QgsTask):
    def __init__(self, request: extract.Request, events: "queue.Queue", feedback: QgsFeedback, fetcher=None, downloader=None, overture_reader=None):
        flag = getattr(QgsTask, "CanCancel", None) or QgsTask.Flag.CanCancel
        super().__init__("GeoBuildings Explorer: " + (request.area_name or tr("استخراج المباني")), flag)
        self.request, self.events, self.feedback = request, events, feedback
        self.fetcher = fetcher or QgisFetcher(feedback)
        self.downloader = downloader or QgisDownloader(feedback)
        self.overture_reader = overture_reader or OvertureReader()
        self.result = None
        self.error = ""
        self.on_done: Callable = None

    def _emit(self, event: tuple) -> None:
        self.events.put(event)
        if event[0] == "source":
            self.setProgress(event[4] * 100)

    def _cancelled(self) -> bool:
        return self.isCanceled() or self.feedback.isCanceled()

    def _save(self, result, progress):
        s = self.request.settings
        path = writer.write_result(result, s["output_path"], "gpkg", s["layer_name"], writer.EPSG[s["crs_index"]], s, progress)
        return path

    def run(self) -> bool:
        try:
            self.result = extract.run_extraction(self.request, self.fetcher, self._emit, self._cancelled, save=self._save,
                                                   download=self.downloader, overlap_area=geos_overlap, overture_reader=self.overture_reader)
            return True
        except osm.Cancelled:
            return False
        except (extract.ExtractionError, writer.WriteError) as exc:
            self.error = str(exc)
        except Exception as exc:  # noqa: BLE001 - never let a worker exception vanish silently
            self.error = tr("خطأ غير متوقع: %s") % exc
            self.events.put(("log", "error", traceback.format_exc().strip().splitlines()[-1]))
        return False

    def finished(self, ok: bool) -> None:
        if self.on_done is not None:
            self.on_done(self, ok)


class ExtractionController(QObject):
    """Owns the task and a timer that moves worker events into the JobState."""

    def __init__(self, iface, request: extract.Request, job: JobState, on_update: Callable[[], None],
                 on_finished: Callable[[JobState], None], fetcher=None, downloader=None, overture_reader=None, parent=None):
        super().__init__(parent)
        self.iface, self.request, self.job = iface, request, job
        self.on_update, self.on_finished = on_update, on_finished
        self.events: "queue.Queue" = queue.Queue()
        self.feedback = QgsFeedback()
        request.cache_dir = request.cache_dir or cache_folder()
        self.task = ExtractionTask(request, self.events, self.feedback, fetcher, downloader, overture_reader)
        self.task.on_done = self._done
        self.timer = QTimer(self)
        self.timer.setInterval(DRAIN_MS)
        self.timer.timeout.connect(self._tick)
        self.finished_flag = False

    def start(self) -> None:
        self.timer.start()
        QgsApplication.taskManager().addTask(self.task)

    def stop(self) -> None:
        self.feedback.cancel()
        self.task.cancel()

    @property
    def active(self) -> bool:
        return not self.finished_flag

    def _drain(self) -> bool:
        changed = False
        while True:
            try:
                self.job.apply(self.events.get_nowait())
                changed = True
            except queue.Empty:
                return changed

    def _tick(self) -> None:
        if self._drain():
            self.on_update()

    def _settle_sources(self, state: str) -> None:
        for src in self.job.sources.values():
            if src.state in ("running", "waiting"):
                src.state = state

    def _done(self, task: ExtractionTask, ok: bool) -> None:
        self.timer.stop()
        self._drain()
        job = self.job
        if ok:
            result = task.result
            job.result = result
            job.unique_count, job.raw_count, job.duplicates = result.total, result.raw_count, result.duplicates
            job.footprint_km2 = result.footprint_km2
            job.processed_text = tr("%s مبنى") % format(result.total, ",")
            for i in range(len(job.steps)):
                job.set_step(i, "done")
            if result.output_path and self.request.settings.get("add_to_map"):
                try:
                    s = self.request.settings
                    writer.add_to_project(self.iface, result.output_path, "gpkg", s["layer_name"], s["layer_name"] or "Buildings")
                    job.add_log("success", tr("أُضيفت الطبقة إلى مشروع QGIS."))
                except Exception as exc:  # noqa: BLE001
                    job.add_log("warning", tr("تم الحفظ لكن تعذّرت إضافة الطبقة إلى المشروع: %s") % exc)
            job.finish("done")
        elif task.error:
            self._settle_sources("failed")
            job.error = task.error
            job.add_log("error", task.error)
            for i, step in enumerate(job.steps):
                if step.state == "running":
                    job.set_step(i, "failed")
            job.finish("failed")
        else:
            self._settle_sources("stopped")
            job.add_log("warning", tr("أوقف المستخدم العملية قبل اكتمالها، ولم تُحفظ أي نتائج."))
            job.finish("stopped")
        self.finished_flag = True
        self.on_update()
        self.on_finished(job)
