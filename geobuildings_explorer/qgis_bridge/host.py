"""Real Host: connects the interface to QGIS (canvas tools, project layers, rubber band)."""
from __future__ import annotations

import os

from qgis.core import QgsGeometry, QgsNetworkAccessManager, QgsProject, QgsSettings, QgsVectorLayer
from qgis.gui import QgsRubberBand
from qgis.PyQt.QtCore import QTimer

from ..core import terms
from ..core.job import JobState
from ..core.view3d import STYLE_KEYS
from ..ui.host import Host
from .geometry import POLYGON, WGS84, aoi_from_extent, aoi_from_geometry, transform
from . import view3d, writer
from .pipeline import ExtractionController
from .tour import Tour
from .tools import PolygonTool, RectangleTool, style_band
from ..core.i18n import tr

MAX_LAYER_FEATURES = 20000


class QgisHost(Host):
    available = True

    def __init__(self, iface):
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self._tool = None
        self._previous = None
        self._band = None
        self._controller = None
        self._model = self._tour = None
        self.fetcher = None      # tests inject fakes; None means the QGIS network stack
        self.downloader = None
        self.overture_reader = None      # tests inject a reader on a local fake bucket; None means the real, public Overture data

    # ------------------------------------------------------------------ drawing
    def start_pick(self, mode, on_done, on_cancel):
        self._stop_tool()
        tool = RectangleTool(self.canvas) if mode == "rectangle" else PolygonTool(self.canvas)
        self._tool, self._previous = tool, self.canvas.mapTool()

        def finished(geometry):
            crs = self.canvas.mapSettings().destinationCrs()
            self._stop_tool()
            try:
                aoi = aoi_from_geometry(geometry, crs, mode)
            except Exception as exc:  # noqa: BLE001 - report instead of crashing QGIS
                self._warn(tr("تعذّر قياس المنطقة: %s") % exc)
                on_cancel()
                return
            QTimer.singleShot(0, lambda: on_done(aoi))

        def cancelled():
            self._stop_tool()
            QTimer.singleShot(0, on_cancel)

        tool.picked.connect(finished)
        tool.cancelled.connect(cancelled)
        self.canvas.setMapTool(tool)
        hint = terms.PICK_RECTANGLE_HINT if mode == "rectangle" else terms.PICK_POLYGON_HINT
        self.iface.messageBar().pushInfo(terms.APP_NAME, hint)
        return True

    def _stop_tool(self):
        tool, self._tool = self._tool, None
        if tool is None:
            return
        if self.canvas.mapTool() is tool:
            if self._previous is not None:
                self.canvas.setMapTool(self._previous)
            else:
                self.canvas.unsetMapTool(tool)
        tool.deleteLater()
        self._previous = None
        self.iface.messageBar().clearWidgets()

    def _warn(self, text):
        self.iface.messageBar().pushWarning(terms.APP_NAME, text)

    # ------------------------------------------------------------------ other area sources
    def canvas_extent_aoi(self):
        settings = self.canvas.mapSettings()
        return aoi_from_extent(settings.visibleExtent(), settings.destinationCrs())

    def polygon_layers(self):
        layers = [lyr for lyr in QgsProject.instance().mapLayers().values()
                  if isinstance(lyr, QgsVectorLayer) and lyr.isValid() and lyr.geometryType() == POLYGON]
        return sorted(((lyr.id(), lyr.name()) for lyr in layers), key=lambda x: x[1].lower())

    def aoi_from_layer(self, layer_id):
        layer = QgsProject.instance().mapLayer(layer_id)
        if not isinstance(layer, QgsVectorLayer):
            return None, terms.LAYER_EMPTY
        features = layer.selectedFeatures() if layer.selectedFeatureCount() else layer.getFeatures()
        geometries = []
        for i, feature in enumerate(features):
            if i >= MAX_LAYER_FEATURES:
                break
            g = feature.geometry()
            if g is not None and not g.isNull() and not g.isEmpty():
                geometries.append(g)
        if not geometries:
            return None, terms.LAYER_EMPTY
        merged = QgsGeometry.unaryUnion(geometries)
        try:
            return aoi_from_geometry(merged, layer.crs(), "layer", layer.name()), None
        except Exception:  # noqa: BLE001
            return None, terms.LAYER_EMPTY

    def locale_name(self):
        settings = QgsSettings()
        if settings.value("locale/overrideFlag", False, type=bool):
            return str(settings.value("locale/userLocale", ""))
        return ""

    def network_manager(self):
        return QgsNetworkAccessManager.instance()

    # ------------------------------------------------------------------ canvas outline
    def show_aoi(self, aoi, zoom=False):
        self.clear_aoi()
        crs = self.canvas.mapSettings().destinationCrs()
        geometry = transform(QgsGeometry.fromWkt(aoi.wkt), WGS84, crs)
        self._band = QgsRubberBand(self.canvas, POLYGON)
        style_band(self._band, 35)
        self._band.setToGeometry(geometry, None)
        if zoom:
            box = geometry.boundingBox()
            box.scale(1.25)
            self.canvas.setExtent(box)
        self.canvas.refresh()

    def clear_aoi(self):
        if self._band is not None:
            self._band.reset(POLYGON)
            self.canvas.scene().removeItem(self._band)
            self._band = None
            self.canvas.refresh()

    # ------------------------------------------------------------------ extraction and export
    def start_extraction(self, request, job: JobState, on_update, on_finished) -> bool:
        if self.extracting:
            return False
        self._controller = ExtractionController(self.iface, request, job, on_update, on_finished, fetcher=self.fetcher,
                                               downloader=self.downloader, overture_reader=self.overture_reader)
        self._controller.start()
        return True

    def stop_extraction(self):
        if self._controller is not None and self._controller.active:
            self._controller.stop()

    @property
    def extracting(self) -> bool:
        return self._controller is not None and self._controller.active

    def export_formats(self):
        return writer.available_formats()

    def export_result(self, result, fmt, path, layer_name, epsg, settings, add_to_map):
        """Returns (final_path, error_text)."""
        try:
            final = writer.write_result(result, path, fmt, layer_name, epsg, settings)
            if add_to_map:
                writer.add_to_project(self.iface, final, fmt, layer_name, layer_name or "Buildings")
            return final, None
        except writer.WriteError as exc:
            return None, str(exc)

    def build_3d(self, result, settings):
        self.stop_tour()
        try:
            info = view3d.build(self.iface, result, settings["output_path"], settings["v3_floor_h"], settings["v3_default_h"],
                                STYLE_KEYS[settings["v3_style"]], settings["v3_mark"],
                                (settings["v3_min_floors"], settings["v3_max_floors"]) if settings["v3_random"] else None,
                                settings["v3_quality"],
                                previous=(self._model or {}).get("canvas"))
            self._model = info
            return info, None
        except writer.WriteError as exc:
            return None, str(exc)

    def start_tour(self, preset, seconds, record, titles, on_done):
        """Plays (or records) a camera tour of the last 3D model. Returns an error text, or None when it started."""
        if self._tour is not None and self._tour.active:
            return tr("الجولة تعمل بالفعل.")
        model = self._model
        if not model or model.get("canvas") is None:
            return tr("أنشئ العرض ثلاثي الأبعاد أولاً.")
        try:
            canvas = model["canvas"]
            if not any(c == canvas for c in self.iface.mapCanvases3D()):      # the person closed the view
                return tr("أنشئ العرض ثلاثي الأبعاد أولاً.")
            view3d.show_view(self.iface)
            centre, reach = view3d.framing(canvas, model["layer"])
            path = os.path.splitext(model["path"])[0] + "_tour.avi" if record else ""
            self._tour = Tour(canvas, centre, reach, preset, seconds, path, titles, on_done)
            self._tour.start()
        except (RuntimeError, AttributeError):       # the view or the layer was removed meanwhile
            self._tour = None
            return tr("أنشئ العرض ثلاثي الأبعاد أولاً.")
        return None

    def stop_tour(self):
        if self._tour is not None and self._tour.active:
            self._tour.stop()

    def shutdown(self):
        self.stop_tour()
        self.stop_extraction()
        self._stop_tool()
        self.clear_aoi()
