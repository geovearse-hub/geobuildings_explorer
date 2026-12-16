"""Google Open Buildings v3 polygons. Pure Python.

One gzip CSV per S2 level-6 cell: `<token>_buildings.csv.gz`, columns
latitude, longitude, area_in_meters, confidence (0.65..1), geometry (WKT), full_plus_code."""
from __future__ import annotations

import csv
import os
import re
from typing import Callable, Iterator, List, Optional, Tuple

from . import gz
from .geom import Point
from .osm import RawBuilding

SOURCE = "google"
LEVEL = 6
BUCKET = "https://storage.googleapis.com/open-buildings-data/v3/"
# The same data twice: without and with a header line. Both are tried, in this order.
FOLDERS = ("polygons_s2_level_6_gzip_no_header", "polygons_s2_level_6_gzip")
MARGIN_DEG = 0.003
CACHE_DAYS = 30        # v3 is a frozen release, so its cell files do not go stale
_RING = re.compile(r"\(([^()]+)\)")
_POLY_SPLIT = re.compile(r"\)\s*\)\s*,\s*\(\s*\(")


def urls_for(token: str) -> List[str]:
    return ["%s%s/%s_buildings.csv.gz" % (BUCKET, folder, token) for folder in FOLDERS]


def _ring(text: str) -> Optional[List[Point]]:
    pts = []
    for pair in text.split(","):
        xy = pair.split()
        if len(xy) >= 2:
            pts.append((float(xy[0]), float(xy[1])))
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts if len(pts) >= 3 else None


def parse_wkt(wkt: str) -> List[List[List[Point]]]:
    """POLYGON / MULTIPOLYGON (lon lat) -> [[outer, hole...], ...]; anything else gives []."""
    wkt = wkt.strip()
    head = wkt[:12].upper()
    if head.startswith("MULTIPOLYGON"):
        body = wkt[wkt.index("(") + 1:wkt.rindex(")")].strip()
        parts = _POLY_SPLIT.split(body.strip("() "))
    elif head.startswith("POLYGON"):
        parts = [wkt[wkt.index("(") + 1:wkt.rindex(")")].strip("() ")]
    else:
        return []
    polygons = []
    for part in parts:
        rings = [r for r in (_ring(m) for m in re.split(r"\)\s*,\s*\(", part)) if r]
        if rings:
            polygons.append(rings)
    return polygons


def iter_file(path: str, token: str, bbox: Tuple[float, float, float, float],
              progress: Optional[Callable[[float], None]] = None,
              cancelled: Callable[[], bool] = lambda: False) -> Iterator[RawBuilding]:
    """Yields the buildings of one downloaded cell file whose centroid may fall inside `bbox`."""
    west, south, east, north = bbox
    size = max(1, os.path.getsize(path))
    with open(path, "rb") as raw:
        text = gz.open_text(raw)
        for n, line in enumerate(text):
            if n % 20000 == 0:
                if cancelled():
                    return
                if progress:
                    progress(min(1.0, raw.tell() / size))
            head = line.split(",", 2)
            if len(head) < 3:
                continue
            try:
                lat, lon = float(head[0]), float(head[1])
            except ValueError:
                continue                                  # the header line, or garbage
            if not (west - MARGIN_DEG <= lon <= east + MARGIN_DEG and south - MARGIN_DEG <= lat <= north + MARGIN_DEG):
                continue
            try:
                row = next(csv.reader([line]))
                polygons = parse_wkt(row[4])
                conf = float(row[3])
            except (ValueError, IndexError, StopIteration):
                continue
            if not polygons:
                continue
            code = row[5].strip() if len(row) > 5 and row[5].strip() else "%s-%d" % (token, n)
            yield RawBuilding(code, SOURCE, polygons, {}, conf=conf if 0 <= conf <= 1 else None)
    if progress:
        progress(1.0)
