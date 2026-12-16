"""Microsoft Global ML Building Footprints. Pure Python.

The data is published as one gzip file per country and level-9 Bing tile ("quadkey"). Every line of a file is one
GeoJSON Feature with `height` and `confidence` (-1 means unknown). A manifest CSV (`dataset-links.csv`) lists the files.
The manifest moves between releases, so the newest link is discovered from the project's README.
"""
from __future__ import annotations

import csv
import hashlib
import io
import json
import math
import os
import re
import time
from dataclasses import dataclass
from typing import Callable, Dict, Iterator, List, Optional, Set, Tuple

from . import gz
from .geom import Point, rect_intersects_ring
from .osm import RawBuilding

SOURCE = "microsoft"
LEVEL = 9
README_URL = "https://raw.githubusercontent.com/microsoft/GlobalMLBuildingFootprints/main/README.md"
FALLBACK_MANIFEST = "https://bfppub.blob.core.windows.net/%24web/2026-08-13/dataset-links.csv"
MANIFEST_RE = re.compile(r"https?://[^\s)\]\"'<>]*dataset-links\.csv")
CACHE_DAYS = 7
MARGIN_DEG = 0.003      # a building is far smaller than this, so a first vertex this far outside the area can be skipped
_NUM = r"(-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?)"
_FIRST_POINT = re.compile(r'"coordinates"\s*:\s*\[+\s*' + _NUM + r"\s*,\s*" + _NUM)


@dataclass
class Entry:
    location: str
    quadkey: str
    url: str
    size: int = 0


# --------------------------------------------------------------------------- tiles
def tile_of(lon: float, lat: float, z: int = LEVEL) -> Tuple[int, int]:
    lat = max(-85.05112878, min(85.05112878, lat))
    n = 1 << z
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def tile_bounds(x: int, y: int, z: int = LEVEL) -> Tuple[float, float, float, float]:
    """(west, south, east, north) of a Web-Mercator tile."""
    n = 1 << z

    def lat(ty: float) -> float:
        return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * ty / n))))
    return x / n * 360.0 - 180.0, lat(y + 1), (x + 1) / n * 360.0 - 180.0, lat(y)


def quadkey(x: int, y: int, z: int = LEVEL) -> str:
    digits = []
    for i in range(z, 0, -1):
        mask = 1 << (i - 1)
        digits.append(str((1 if x & mask else 0) + (2 if y & mask else 0)))
    return "".join(digits)


def quadkeys_for_ring(ring: List[Point], z: int = LEVEL) -> List[str]:
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    x0, y1 = tile_of(min(xs), min(ys), z)
    x1, y0 = tile_of(max(xs), max(ys), z)
    out = []
    for ty in range(y0, y1 + 1):
        for tx in range(x0, x1 + 1):
            w, s, e, n = tile_bounds(tx, ty, z)
            if rect_intersects_ring(w, s, e, n, ring):
                out.append(quadkey(tx, ty, z))
    return out


# --------------------------------------------------------------------------- manifest
def latest_manifest_url(readme_text: str) -> str:
    """The README lists several manifests (one per release). The newest has the latest date in its path."""
    urls = MANIFEST_RE.findall(readme_text or "")
    if not urls:
        return FALLBACK_MANIFEST
    def release(url: str) -> str:
        m = re.search(r"\d{4}-\d{2}-\d{2}", url)
        return m.group(0) if m else ""
    return max(urls, key=release)


def parse_manifest(text: str, wanted: Set[str]) -> Dict[str, List[Entry]]:
    reader = csv.reader(io.StringIO(text))
    try:
        header = [h.strip().lower() for h in next(reader)]
    except StopIteration:
        raise ValueError("empty manifest")
    try:
        iq, iu = header.index("quadkey"), header.index("url")
    except ValueError:
        raise ValueError("manifest has no QuadKey/Url columns")
    il = header.index("location") if "location" in header else None
    isz = header.index("size") if "size" in header else None
    out: Dict[str, List[Entry]] = {}
    for row in reader:
        if len(row) <= max(iq, iu):
            continue
        qk = row[iq].strip().zfill(LEVEL)
        if qk in wanted:
            size = row[isz].strip() if isz is not None and len(row) > isz else ""
            out.setdefault(qk, []).append(Entry(row[il].strip() if il is not None else "", qk, row[iu].strip(),
                                                _parse_size(size)))
    return out


def _parse_size(text: str) -> int:
    """Sizes appear as bytes or as '12.3MB'."""
    m = re.match(r"\s*([\d.]+)\s*([KMG]?B?)?", text or "", re.I)
    if not m:
        return 0
    unit = {"K": 1e3, "M": 1e6, "G": 1e9}.get((m.group(2) or "").upper()[:1], 1)
    return int(float(m.group(1)) * unit)


# --------------------------------------------------------------------------- files
class FileCache:
    """Downloaded files, kept for a few days so repeated runs over the same area are fast."""

    def __init__(self, folder: str, days: int = CACHE_DAYS, prefix: str = "ms"):
        self.folder, self.days, self.prefix = folder, days, prefix

    def path_for(self, url: str, suffix: str = "") -> str:
        return os.path.join(self.folder, "%s_%s%s" % (self.prefix, hashlib.sha256(url.encode("utf-8")).hexdigest()[:20], suffix))

    def fresh(self, path: str) -> bool:
        try:
            return os.path.getsize(path) > 0 and time.time() - os.path.getmtime(path) <= self.days * 86400
        except OSError:
            return False

    def purge_old(self) -> None:
        try:
            for name in os.listdir(self.folder):
                path = os.path.join(self.folder, name)
                if time.time() - os.path.getmtime(path) > self.days * 86400:
                    os.remove(path)
        except OSError:
            pass


def _ring(coords) -> Optional[List[Point]]:
    pts = [(float(c[0]), float(c[1])) for c in coords]
    if len(pts) > 1 and pts[0] == pts[-1]:
        pts = pts[:-1]
    return pts if len(pts) >= 3 else None


def _polygons(geometry: dict) -> List[List[List[Point]]]:
    kind, coords = geometry.get("type"), geometry.get("coordinates") or []
    polys = coords if kind == "MultiPolygon" else [coords] if kind == "Polygon" else []
    out = []
    for poly in polys:
        rings = [r for r in (_ring(c) for c in poly) if r]
        if rings:
            out.append(rings)
    return out


def iter_file(path: str, qk: str, bbox: Tuple[float, float, float, float],
              progress: Optional[Callable[[float], None]] = None,
              cancelled: Callable[[], bool] = lambda: False) -> Iterator[RawBuilding]:
    """Yields the buildings of one downloaded file that may touch `bbox` (west, south, east, north)."""
    west, south, east, north = bbox
    size = max(1, os.path.getsize(path))
    with open(path, "rb") as raw:
        text = gz.open_text(raw)
        for n, line in enumerate(text):
            if n % 5000 == 0:
                if cancelled():
                    return
                if progress:
                    progress(min(1.0, raw.tell() / size))
            line = line.strip()
            if not line:
                continue
            m = _FIRST_POINT.search(line)
            if m and not (west - MARGIN_DEG <= float(m.group(1)) <= east + MARGIN_DEG
                          and south - MARGIN_DEG <= float(m.group(2)) <= north + MARGIN_DEG):
                continue
            try:
                feature = json.loads(line)
            except ValueError:
                continue
            polygons = _polygons(feature.get("geometry") or {})
            if not polygons:
                continue
            props = feature.get("properties") or {}
            height, conf = props.get("height"), props.get("confidence")
            yield RawBuilding("%s-%d" % (qk, n), SOURCE, polygons, {},
                              height=float(height) if isinstance(height, (int, float)) and height > 0 else None,
                              conf=float(conf) if isinstance(conf, (int, float)) and 0 <= conf <= 1 else None)
    if progress:
        progress(1.0)
