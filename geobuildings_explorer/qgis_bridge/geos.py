"""Polygon overlap through QGIS' GEOS (exact for any shape), used by the source-merging step."""
from __future__ import annotations

from qgis.core import QgsGeometry, QgsPointXY


def _geometry(poly) -> QgsGeometry:
    rings = [[QgsPointXY(x, y) for x, y in ring + [ring[0]]] for ring in poly]
    return QgsGeometry.fromPolygonXY(rings)


def geos_overlap(a, b) -> float:
    """Intersection area in square degrees of two polygons given as [outer ring, hole, ...]."""
    ga, gb = _geometry(a), _geometry(b)
    if not ga.isGeosValid():
        ga = ga.makeValid()
    if not gb.isGeosValid():
        gb = gb.makeValid()
    inter = ga.intersection(gb)
    return 0.0 if inter is None or inter.isEmpty() else inter.area()
