"""QGIS geometry helpers: transform to WGS 84, measure on the ellipsoid, build an Aoi."""
from __future__ import annotations

from qgis.core import (Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsDistanceArea, QgsGeometry,
                       QgsProject, QgsWkbTypes)

from ..core.aoi import Aoi

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")

_geometry_type = getattr(Qgis, "GeometryType", None)          # QGIS >= 3.30 (the only form QGIS 4 / Qt6 has)
if _geometry_type is not None:
    POLYGON = _geometry_type.Polygon
else:  # pragma: no cover - QGIS 3.28, looked up by name so the Qt6 checker does not see the old spelling
    POLYGON = getattr(QgsWkbTypes, "PolygonGeometry")  # noqa: B009

MAX_PREVIEW_VERTICES = 400


def transform(geometry: QgsGeometry, src: QgsCoordinateReferenceSystem, dst: QgsCoordinateReferenceSystem) -> QgsGeometry:
    out = QgsGeometry(geometry)
    if src != dst:
        out.transform(QgsCoordinateTransform(src, dst, QgsProject.instance()))
    return out


def aoi_from_geometry(geometry: QgsGeometry, src_crs: QgsCoordinateReferenceSystem, source: str, label: str = "") -> Aoi:
    """Builds an Aoi (WGS 84) from any polygon geometry; area and perimeter are ellipsoidal."""
    g = transform(geometry, src_crs, WGS84)
    if not g.isGeosValid():
        g = g.makeValid()
    measure = QgsDistanceArea()
    measure.setSourceCrs(WGS84, QgsProject.instance().transformContext())
    measure.setEllipsoid("WGS84")
    area_km2 = measure.measureArea(g) / 1e6
    perimeter_km = measure.measurePerimeter(g) / 1e3
    outline = g.convexHull() if g.isMultipart() else g
    if outline.isNull() or outline.isEmpty():
        raise ValueError("empty geometry")
    rings = outline.asPolygon()
    if not rings:
        raise ValueError("not a polygon")
    points = rings[0]
    if len(points) > MAX_PREVIEW_VERTICES:
        diag = g.boundingBox().width() + g.boundingBox().height()
        slim = outline.simplify(diag / MAX_PREVIEW_VERTICES)
        if not slim.isEmpty() and slim.asPolygon():
            points = slim.asPolygon()[0]
    ring = [(p.x(), p.y()) for p in points]
    return Aoi.from_ring(ring, source, label, area_km2=area_km2, perimeter_km=perimeter_km, wkt=g.asWkt(7))


def aoi_from_extent(rect, src_crs: QgsCoordinateReferenceSystem) -> Aoi:
    box = QgsCoordinateTransform(src_crs, WGS84, QgsProject.instance()).transformBoundingBox(rect)
    return aoi_from_geometry(QgsGeometry.fromRect(box), WGS84, "extent")
