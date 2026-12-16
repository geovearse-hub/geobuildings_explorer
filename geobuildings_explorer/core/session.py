"""Shared interface state. Pages read from it and write to it; nothing here runs extraction."""
import os
import time

from qgis.PyQt.QtCore import QObject, pyqtSignal

from . import data
from .aoi import Aoi, CustomArea
from .job import JobState
from .stats import compute_stats, sample_stats

DEFAULT_SETTINGS = {
    "min_area": 15, "max_area": 10000, "min_conf": 0.70, "overlap": 50, "tolerance": 0.5,
    "simplify": True, "regularize": True, "use_cache": True, "add_to_map": True,
    "merge_index": 0, "crs_index": 0, "batch_index": 1,
    "output_path": os.path.join(os.path.expanduser("~"), "GeoBuildings", "Buildings.gpkg"),
    "layer_name": "Buildings",
    "f_area": True, "f_perimeter": True, "f_conf": True, "f_source": True,
    "f_height": False, "f_tags": False,
}


_NO_FOOTPRINTS = []


class Session(QObject):
    changed = pyqtSignal(str)

    def __init__(self, parent=None, sample: bool = True):
        super().__init__(parent)
        self.sample = sample                 # True: stage-1 preview with demo numbers; False: real work inside QGIS
        self.history = []                    # finished jobs of this session: (title, subtitle, count, status, done)
        self.exports = []                    # exports of this session: (name, description, when, icon)
        self._cache = (None, None, None)
        self.area_index = 0
        self.area_method = "polygon"
        self.custom_area = None
        self.enabled = {s.kind: (sample or s.kind == "osm") for s in data.SOURCES}   # real mode: Microsoft is opt-in (large downloads)
        self.settings = dict(DEFAULT_SETTINGS)
        self.job = JobState.sample_job() if sample else JobState()
        self.real_run = False
        self.export_format = "gpkg"

    @property
    def area(self):
        return self.custom_area or data.PRESETS[self.area_index]

    def current_aoi(self) -> Aoi:
        return self.custom_area.aoi if self.custom_area else data.PRESETS[self.area_index].to_aoi()

    def active_sources(self):
        return [s for s in data.SOURCES if self.enabled[s.kind]]

    def set_custom_aoi(self, aoi: Aoi):
        self.custom_area = CustomArea(aoi)
        self.changed.emit("area")

    def clear_custom_aoi(self):
        self.custom_area = None
        self.changed.emit("area")

    def set_area(self, index):
        self.custom_area = None
        self.area_index = index
        self.changed.emit("area")

    def set_method(self, key):
        self.area_method = key
        self.changed.emit("method")

    def set_source(self, kind, on):
        self.enabled[kind] = bool(on)
        self.changed.emit("sources")

    def set_setting(self, key, value):
        self.settings[key] = value
        self.changed.emit("settings:" + key)

    def reset_settings(self):
        self.settings = dict(DEFAULT_SETTINGS)
        self.changed.emit("settings")

    @property
    def processing(self) -> bool:
        return self.job.running

    def set_processing(self, on):
        """Preview mode only: flips the sample job between running and stopped."""
        self.job.status = "running" if on else "stopped"
        self.changed.emit("processing")

    def map_ring(self):
        """Outline for the map widgets: real areas always have one; the stock octagon is only for the preview."""
        return self.area.ring or (None if self.sample else self.current_aoi().ring)

    def footprints(self):
        """Footprints of the finished job for the map widgets; None means 'draw the demo picture'."""
        if self.sample:
            return None
        result = self.job.result
        if result is None:
            return _NO_FOOTPRINTS
        if self._cache[0] is not result:
            self._cache = (result, result.map_footprints(), compute_stats(result))
        return self._cache[1]

    def stats(self):
        if self.sample:
            return sample_stats()
        result = self.job.result
        if result is None:
            return None
        self.footprints()
        return self._cache[2]

    def finish_job(self, job):
        n = job.unique_count
        sub = "%s، %s" % ("مصدر OpenStreetMap", time.strftime("%H:%M"))
        text = {"done": "%s مبنى" % format(n, ","), "stopped": "أُوقفت يدوياً", "failed": "فشلت"}.get(job.status, "")
        self.history.insert(0, (job.area_name or self.area.name, sub, text, {"done": "مكتملة", "stopped": "متوقفة", "failed": "فشلت"}.get(job.status, ""), job.status == "done"))
        del self.history[8:]
        self.changed.emit("job")

    def add_export(self, name, description, icon_name):
        self.exports.insert(0, (name, description, time.strftime("%H:%M"), icon_name))
        del self.exports[8:]
        self.changed.emit("export")

    def set_job(self, job):
        self.job = job
        self.real_run = True
        self.changed.emit("job")

    def set_export_format(self, key):
        self.export_format = key
        self.changed.emit("export")
