"""Result model and statistics. Pure Python."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from . import data
from .aoi import Aoi
from .geom import Point, point_in_ring

SIZE_BINS = [("أقل من 25", 0, 25), ("25–50", 25, 50), ("50–100", 50, 100), ("100–200", 100, 200),
             ("200–500", 200, 500), ("أكثر من 500", 500, float("inf"))]
ZONE_NAMES = [("الشمال الغربي", "الشمال الأوسط", "الشمال الشرقي"), ("الجنوب الغربي", "الجنوب الأوسط", "الجنوب الشرقي")]


@dataclass
class Building:
    id: str
    source: str
    polygons: List[List[List[Point]]]
    type_ar: str
    area_m2: float
    perimeter_m: float
    centroid: Point
    levels: Optional[int] = None
    height_m: Optional[float] = None
    confidence: Optional[float] = None
    tags: Dict[str, str] = field(default_factory=dict)


@dataclass
class ResultSet:
    aoi: Aoi
    buildings: List[Building]
    raw_count: int = 0
    duplicates: int = 0
    outside: int = 0
    too_small: int = 0
    too_large: int = 0
    missing_tiles: int = 0
    tiles: int = 0
    output_path: str = ""
    area_name: str = ""
    failed_sources: tuple = ()      # sources that could not be read; the result then lacks their buildings
    created: float = field(default_factory=time.time)

    @property
    def total(self) -> int:
        return len(self.buildings)

    @property
    def footprint_km2(self) -> float:
        return sum(b.area_m2 for b in self.buildings) / 1e6

    def map_footprints(self, limit: int = 60000) -> List[Tuple[str, List[Point]]]:
        """(source, outer ring) pairs for drawing; thinned evenly when there are more than `limit`."""
        step = max(1, -(-len(self.buildings) // limit))
        return [(b.source, poly[0]) for b in self.buildings[::step] for poly in b.polygons]

    def records(self, n: int = 10) -> List[tuple]:
        out = []
        for b in self.buildings[:n]:
            out.append((b.id, b.source, b.area_m2, "—", b.type_ar, str(b.levels) if b.levels else "—",
                        "%.4f, %.4f" % (b.centroid[1], b.centroid[0])))
        return out


@dataclass
class ResultStats:
    total: int
    raw: int
    duplicates: int
    footprint_km2: float
    avg_area: float
    density: int
    area_km2: float
    by_source: List[Tuple[str, str, int]]       # kind, name, count
    by_type: List[Tuple[str, int]]
    sizes: List[Tuple[str, int]]
    zones: List[Tuple[str, int, float, int]]    # name, count, km2, avg m2
    sample: bool = False


def _zone_fractions(aoi: Aoi, rows: int = 2, cols: int = 3, n: int = 14) -> List[List[float]]:
    xs, ys = [p[0] for p in aoi.ring], [p[1] for p in aoi.ring]
    w, e, s, nn = min(xs), max(xs), min(ys), max(ys)
    out = []
    for r in range(rows):
        row = []
        for c in range(cols):
            x0, x1 = w + (e - w) * c / cols, w + (e - w) * (c + 1) / cols
            y1, y0 = nn - (nn - s) * r / rows, nn - (nn - s) * (r + 1) / rows
            hits = sum(point_in_ring(x0 + (x1 - x0) * (i + .5) / n, y0 + (y1 - y0) * (j + .5) / n, aoi.ring)
                       for i in range(n) for j in range(n))
            row.append(hits / (n * n))
        out.append(row)
    return out


def _in_cell(p: Point, x0: float, x1: float, y0: float, y1: float, last_col: bool, top_row: bool) -> bool:
    """Half-open cell test, closed on the outer east/north edges so no building falls between cells."""
    x_ok = x0 <= p[0] < x1 or (last_col and p[0] == x1)
    y_ok = y0 <= p[1] < y1 or (top_row and p[1] == y1)
    return x_ok and y_ok


def compute_stats(result: ResultSet) -> ResultStats:
    bs, aoi = result.buildings, result.aoi
    total = len(bs)
    area = sum(b.area_m2 for b in bs)
    sizes = [(label, sum(1 for b in bs if lo <= b.area_m2 < hi)) for label, lo, hi in SIZE_BINS]
    types: Dict[str, int] = {}
    sources: Dict[str, int] = {}
    for b in bs:
        types[b.type_ar] = types.get(b.type_ar, 0) + 1
        sources[b.source] = sources.get(b.source, 0) + 1
    by_type = sorted(types.items(), key=lambda kv: -kv[1])
    names = {"microsoft": "Microsoft", "google": "Google", "osm": "OpenStreetMap", "overture": "Overture"}
    by_source = [(k, names.get(k, k), v) for k, v in sorted(sources.items(), key=lambda kv: -kv[1])]

    fractions = _zone_fractions(aoi)
    total_fraction = sum(sum(r) for r in fractions) or 1.0
    xs, ys = [p[0] for p in aoi.ring], [p[1] for p in aoi.ring]
    w, e, s, n = min(xs), max(xs), min(ys), max(ys)
    zones = []
    for r in range(2):
        for c in range(3):
            frac = fractions[r][c]
            if frac <= 0.02:
                continue
            x0, x1 = w + (e - w) * c / 3, w + (e - w) * (c + 1) / 3
            y1, y0 = n - (n - s) * r / 2, n - (n - s) * (r + 1) / 2
            inside = [b for b in bs if _in_cell(b.centroid, x0, x1, y0, y1, c == 2, r == 0)]
            km2 = aoi.area_km2 * frac / total_fraction
            avg = round(sum(b.area_m2 for b in inside) / len(inside)) if inside else 0
            zones.append((ZONE_NAMES[r][c], len(inside), km2, avg))
    return ResultStats(
        total=total, raw=result.raw_count, duplicates=result.duplicates, footprint_km2=area / 1e6,
        avg_area=area / total if total else 0.0, density=round(total / aoi.area_km2) if aoi.area_km2 else 0,
        area_km2=aoi.area_km2, by_source=by_source, by_type=by_type, sizes=sizes, zones=zones)


def sample_stats() -> ResultStats:
    return ResultStats(
        total=data.UNIQUE_BUILDINGS, raw=data.RAW_BUILDINGS, duplicates=data.DUPLICATES_REMOVED,
        footprint_km2=data.FOOTPRINT_AREA_KM2, avg_area=data.FOOTPRINT_AREA_KM2 * 1e6 / data.UNIQUE_BUILDINGS,
        density=round(data.UNIQUE_BUILDINGS / data.PRESETS[0].area_km2), area_km2=data.PRESETS[0].area_km2,
        by_source=list(data.CONTRIBUTION), by_type=[], sizes=list(data.SIZE_DISTRIBUTION),
        zones=[(n, c, k, a) for n, c, k, a in data.ZONES], sample=True)
