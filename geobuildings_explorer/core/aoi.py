"""Area of interest (AOI): pure Python, no Qt and no QGIS, so it can be tested anywhere.

Coordinates are always WGS 84 longitude/latitude in degrees.
"""
from __future__ import annotations

import math
import zlib
from dataclasses import dataclass, field
from typing import List, Optional, Tuple
from .i18n import tr

Point = Tuple[float, float]  # (lon, lat)
EARTH_RADIUS_KM = 6371.0088
MAX_AREA_KM2 = 2500.0       # above this the preview warns that extraction will be slow
MIN_AREA_KM2 = 0.0001

SOURCE_LABELS = {
    "polygon": "رُسمت بمضلع على الخريطة",
    "rectangle": "رُسمت بمستطيل على الخريطة",
    "extent": "من امتداد الخريطة الحالي",
    "layer": "من طبقة في المشروع",
    "coordinates": "من إحداثيات مدخلة يدوياً",
    "preset": "منطقة جاهزة",
}


def ring_area_km2(ring: List[Point]) -> float:
    """Spherical polygon area (Chamberlain-Duquette); within ~0.3 % of the ellipsoidal value."""
    n = len(ring)
    if n < 3:
        return 0.0
    total = 0.0
    for i in range(n):
        lon1, lat1 = ring[i]
        lon2, lat2 = ring[(i + 1) % n]
        total += math.radians(lon2 - lon1) * (2 + math.sin(math.radians(lat1)) + math.sin(math.radians(lat2)))
    return abs(total) * EARTH_RADIUS_KM ** 2 / 2


def ring_perimeter_km(ring: List[Point]) -> float:
    total = 0.0
    for i in range(len(ring)):
        lon1, lat1 = map(math.radians, ring[i])
        lon2, lat2 = map(math.radians, ring[(i + 1) % len(ring)])
        h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        total += 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))
    return total


def ring_to_wkt(ring: List[Point]) -> str:
    pts = list(ring) + [ring[0]]
    return "POLYGON((%s))" % ", ".join("%.7f %.7f" % p for p in pts)


@dataclass
class Aoi:
    ring: List[Point]                     # outline used for preview and quick filtering
    area_km2: float
    perimeter_km: float
    wkt: str = ""                         # exact geometry (may be a MultiPolygon with holes)
    source: str = "polygon"
    label: str = ""
    extra: dict = field(default_factory=dict)

    @classmethod
    def from_ring(cls, ring, source="polygon", label="", area_km2=None, perimeter_km=None, wkt=None):
        ring = [(float(x), float(y)) for x, y in ring]
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring = ring[:-1]
        return cls(ring, ring_area_km2(ring) if area_km2 is None else area_km2,
                   ring_perimeter_km(ring) if perimeter_km is None else perimeter_km,
                   wkt or (ring_to_wkt(ring) if len(ring) >= 3 else ""), source, label)

    @classmethod
    def from_bbox(cls, west, south, east, north, source="coordinates", label=""):
        ring = [(west, south), (east, south), (east, north), (west, north)]
        return cls.from_ring(ring, source, label)

    @property
    def bbox(self) -> Tuple[float, float, float, float]:
        xs, ys = [p[0] for p in self.ring], [p[1] for p in self.ring]
        return min(xs), min(ys), max(xs), max(ys)

    @property
    def center(self) -> Tuple[float, float]:
        w, s, e, n = self.bbox
        return (s + n) / 2, (w + e) / 2     # (lat, lon)

    @property
    def width_km(self) -> float:
        w, s, e, n = self.bbox
        return (e - w) * 111.32 * math.cos(math.radians((s + n) / 2))

    @property
    def too_large(self) -> bool:
        return self.area_km2 > MAX_AREA_KM2

    def validate(self) -> Optional[str]:
        """Returns an Arabic error message, or None when the AOI is usable."""
        if len(self.ring) < 3:
            return tr("المنطقة تحتاج إلى ثلاث نقاط على الأقل.")
        w, s, e, n = self.bbox
        if not (-180 <= w < e <= 180 and -90 <= s < n <= 90):
            return tr("حدود المنطقة خارج النطاق الصحيح لخطوط الطول (±180) ودوائر العرض (±90).")
        if self.area_km2 < MIN_AREA_KM2:
            return tr("المنطقة صغيرة جداً أو مسطّحة، اختر منطقة أكبر.")
        return None


class CustomArea:
    """Adapts an Aoi to the attribute set the pages read from an AreaPreset."""

    def __init__(self, aoi: Aoi):
        self.aoi = aoi
        self.west, self.south, self.east, self.north = aoi.bbox
        self.ring = aoi.ring
        self.seed = zlib.crc32(repr(tuple(round(v, 4) for v in aoi.bbox)).encode()) % 997
        self.width_km = aoi.width_km
        self.height_km = (self.north - self.south) * 110.57
        self.area_km2 = aoi.area_km2
        self.perimeter_km = aoi.perimeter_km

    @property
    def name(self) -> str:
        return self.aoi.label or tr("منطقة مخصصة")

    @property
    def region(self) -> str:
        return tr(SOURCE_LABELS.get(self.aoi.source, ""))

    @property
    def center_text(self) -> str:
        lat, lon = self.aoi.center
        return "%.4f, %.4f" % (lat, lon)


def parse_number(text: str) -> Optional[float]:
    """Accepts Western or Arabic-Indic digits and the Arabic decimal separator."""
    table = {ord(c): str(i) for i, c in enumerate("٠١٢٣٤٥٦٧٨٩")}
    table.update({ord(c): str(i) for i, c in enumerate("۰۱۲۳۴۵۶۷۸۹")})
    table.update({ord("٫"): ".", ord("،"): ".", ord(","): "."})
    try:
        return float(text.strip().translate(table))
    except ValueError:
        return None
