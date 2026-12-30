"""Writes a ResultSet to disk (GPKG, SHP, GeoJSON, CSV, FileGDB) with QgsVectorFileWriter and loads it into the project."""
from __future__ import annotations

import os
from typing import Callable, Optional, Set

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsField, QgsFields,
                       QgsFillSymbol, QgsGeometry, QgsProject, QgsSingleSymbolRenderer, QgsVectorFileWriter,
                       QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType, QVariant

from ..core.stats import ResultSet
from ..core.i18n import tr

FORMATS = {"gpkg": ("GPKG", ".gpkg"), "shp": ("ESRI Shapefile", ".shp"), "geojson": ("GeoJSON", ".geojson"),
           "csv": ("CSV", ".csv"), "gdb": ("OpenFileGDB", ".gdb")}
EPSG = [4326, 3857, 32636, 22992]
NEW_TYPES = Qgis.versionInt() >= 33800


class WriteError(Exception):
    pass


def available_formats() -> Set[str]:
    drivers = {d.driverName for d in QgsVectorFileWriter.ogrDriverList()}
    return {key for key, (driver, _) in FORMATS.items() if driver in drivers}


def normalise_path(path: str, fmt: str) -> str:
    path = os.path.expanduser((path or "").strip())
    ext = FORMATS[fmt][1]
    if not path:
        raise WriteError(tr("اختر مسار ملف الإخراج أولاً."))
    return path if path.lower().endswith(ext) else os.path.splitext(path)[0] + ext


def _field(name: str, kind: str, length: int = 0) -> QgsField:
    if NEW_TYPES:
        t = {"s": QMetaType.Type.QString, "d": QMetaType.Type.Double, "i": QMetaType.Type.Int}[kind]
    else:
        t = {"s": QVariant.String, "d": QVariant.Double, "i": QVariant.Int}[kind]
    return QgsField(name, t, "", length)


def _fields(settings: dict, fmt: str, has_confidence: bool = False):
    """Returns the QgsFields and a function that builds the attribute list of one building."""
    spec = [("id", "s"), ("type", "s")]
    if settings.get("f_source", True):
        spec.append(("source", "s"))
    if settings.get("f_area", True):
        spec.append(("area_m2", "d"))
    if settings.get("f_perimeter", True):
        spec.append(("perim_m", "d"))
    if settings.get("f_conf", True) and has_confidence:
        spec.append(("confidence", "d"))
    if settings.get("f_height"):
        spec += [("height_m", "d"), ("levels", "i")]
    if settings.get("f_tags"):
        spec.append(("osm_tags", "s"))
    fields = QgsFields()
    for name, kind in spec:
        fields.append(_field(name, kind, 254 if (fmt == "shp" and kind == "s") else 0))
    names = [n for n, _ in spec]

    def values(b):
        row = {"id": b.id, "type": tr(b.type_ar), "source": b.source, "area_m2": round(b.area_m2, 2),
               "perim_m": round(b.perimeter_m, 2), "confidence": round(b.confidence, 3) if b.confidence is not None else None, "height_m": b.height_m, "levels": b.levels,
               "osm_tags": "; ".join("%s=%s" % kv for kv in sorted(b.tags.items()))[:250]}
        return [row[n] for n in names]
    return fields, values


def _wkt(building) -> str:
    polys = []
    for rings in building.polygons:
        parts = []
        for ring in rings:
            pts = list(ring) + [ring[0]]
            parts.append("(" + ", ".join("%.8f %.8f" % p for p in pts) + ")")
        polys.append("(" + ", ".join(parts) + ")")
    return "MULTIPOLYGON(" + ", ".join(polys) + ")"


def _enum(cls, scoped, legacy):
    try:
        return getattr(getattr(cls, scoped[0]), scoped[1])
    except AttributeError:
        return getattr(cls, legacy)


def write_result(result: ResultSet, path: str, fmt: str, layer_name: str, epsg: int, settings: dict,
                 progress: Optional[Callable[[float], None]] = None) -> str:
    """Writes every building of `result`; returns the final path. Raises WriteError with an Arabic message."""
    if fmt not in FORMATS or fmt not in available_formats():
        raise WriteError(tr("هذه الصيغة غير متاحة في نسخة QGIS الحالية."))
    path = normalise_path(path, fmt)
    layer_name = (layer_name or "Buildings").strip() or "Buildings"
    folder = os.path.dirname(path)
    try:
        if folder:
            os.makedirs(folder, exist_ok=True)
    except OSError as exc:
        raise WriteError(tr("تعذّر إنشاء المجلد: %s") % exc)

    fields, values = _fields(settings, fmt, any(b.confidence is not None for b in result.buildings))
    crs = QgsCoordinateReferenceSystem.fromEpsgId(epsg)
    xform = None
    if epsg != 4326:
        xform = QgsCoordinateTransform(QgsCoordinateReferenceSystem.fromEpsgId(4326), crs, QgsProject.instance().transformContext())

    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = FORMATS[fmt][0]
    options.fileEncoding = "UTF-8"
    if fmt in ("gpkg", "gdb", "geojson"):
        options.layerName = layer_name
    exists = os.path.exists(path)
    action = "CreateOrOverwriteLayer" if (exists and fmt in ("gpkg", "gdb")) else "CreateOrOverwriteFile"
    options.actionOnExistingFile = _enum(QgsVectorFileWriter, ("ActionOnExistingFile", action), action)
    if fmt == "csv":
        options.layerOptions = ["GEOMETRY=AS_XY"]
    if fmt == "geojson":
        options.layerOptions = ["RFC7946=NO", "COORDINATE_PRECISION=8"]
    point = fmt == "csv"
    wkb = _enum(Qgis, ("WkbType", "Point" if point else "MultiPolygon"), "Point" if point else "MultiPolygon")
    writer = QgsVectorFileWriter.create(path, fields, wkb, crs, QgsProject.instance().transformContext(), options)
    if writer is None or writer.hasError() != QgsVectorFileWriter.WriterError.NoError:
        message = writer.errorMessage() if writer is not None else ""
        raise WriteError(tr("تعذّر إنشاء الملف. تأكد أن المسار قابل للكتابة وأن الملف غير مفتوح في برنامج آخر. %s") % message)

    total = max(1, len(result.buildings))
    for i, b in enumerate(result.buildings):
        feature = QgsFeature(fields)
        feature.setAttributes(values(b))
        geometry = QgsGeometry.fromWkt("POINT(%.8f %.8f)" % b.centroid) if point else QgsGeometry.fromWkt(_wkt(b))
        if xform is not None:
            geometry.transform(xform)
        feature.setGeometry(geometry)
        if not writer.addFeature(feature):
            raise WriteError(tr("فشلت كتابة أحد المباني: %s") % writer.errorMessage())
        if progress and i % 2000 == 0:
            progress(i / total)
    err, message = writer.hasError(), writer.errorMessage()
    del writer
    if err != QgsVectorFileWriter.WriterError.NoError:
        raise WriteError(tr("أُنهيت الكتابة بخطأ: %s") % message)
    if progress:
        progress(1.0)
    return path


def make_layer(path: str, fmt: str, layer_name: str, display_name: str) -> QgsVectorLayer:
    source = path
    if fmt in ("gpkg", "gdb"):
        source = "%s|layername=%s" % (path, layer_name)
    layer = QgsVectorLayer(source, display_name, "ogr")
    if not layer.isValid():
        raise WriteError(tr("تم الحفظ لكن تعذّر فتح الطبقة في QGIS."))
    return layer


def style_layer(layer: QgsVectorLayer) -> None:
    symbol = QgsFillSymbol.createSimple({"color": "31,209,192,95", "outline_color": "#0E8F89", "outline_width": "0.2"})
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))


def release_from_3d(layers) -> None:
    """Takes layers out of the open 3D views before they are removed from the project.

    QGIS (3.44 and 4.4) closes itself when a layer shown in a 3D view is deleted first and leaves the view afterwards."""
    from qgis import utils
    iface = getattr(utils, "iface", None)
    if iface is None or not layers or not hasattr(iface, "mapCanvases3D"):
        return
    gone = {layer.id() for layer in layers}
    for canvas in iface.mapCanvases3D():
        settings = canvas.mapSettings()
        if settings is None:
            continue
        shown = settings.layers()
        keep = [layer for layer in shown if layer.id() not in gone]
        if len(keep) != len(shown):
            settings.setLayers(keep)


def remove_stale_layers(path: str, layer_name: str) -> int:
    """Drops project layers that still point at the file/layer we just rewrote, so reruns do not pile up duplicates."""
    project = QgsProject.instance()
    norm = os.path.normcase(os.path.abspath(path))
    stale = [layer for layer in project.mapLayers().values()
             if os.path.normcase(os.path.abspath(layer.source().split("|")[0])) == norm
             and ("layername=%s" % layer_name in layer.source() or "|" not in layer.source())]
    release_from_3d(stale)
    for layer_id in [layer.id() for layer in stale]:
        project.removeMapLayer(layer_id)
    return len(stale)


def add_to_project(iface, path: str, fmt: str, layer_name: str, display_name: str):
    remove_stale_layers(path, layer_name)
    layer = make_layer(path, fmt, layer_name, display_name)
    if fmt != "csv":
        style_layer(layer)
    QgsProject.instance().addMapLayer(layer)
    return layer
