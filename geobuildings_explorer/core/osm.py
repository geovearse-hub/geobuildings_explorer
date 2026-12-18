"""OpenStreetMap buildings through the Overpass API. Pure Python (no Qt, no QGIS), so it is unit-testable.

The network call itself is injected (`fetcher`), so the same code runs under QGIS (QgsBlockingNetworkRequest)
and in tests (a fake).
"""
from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple
from urllib.parse import quote, urlparse

from .geom import rect_intersects_ring
from .i18n import tr

Point = Tuple[float, float]
# the public instances listed on the OpenStreetMap wiki (Overpass_API page); tried in turn when one fails
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://ovp.dresel.systems/api/interpreter",
    "https://maps.vk.com/osm/tools/overpass/api/interpreter",
]
BUSY_WAIT_FACTOR = 5        # a busy server (429/504) is left alone for 5 x BACKOFF_BASE = 15 s, the cool-down its docs describe
USER_AGENT = "GeoBuildingsExplorer/0.3 (QGIS plugin; https://www.linkedin.com/in/khaled-elserafy-4317b22a4/)"
TILE_DEG = 0.06
CACHE_DAYS = 7
BACKOFF_BASE = 3.0          # seconds; doubled after every failed try (tests lower it)

TYPE_AR = {
    "غير مصنّف": {"yes"},
    "سكني": {"residential", "house", "apartments", "detached", "semidetached_house", "terrace", "bungalow", "dormitory", "villa"},
    "تجاري": {"commercial", "retail", "office", "supermarket", "kiosk", "hotel", "mall"},
    "صناعي": {"industrial", "warehouse", "factory", "manufacture", "storage_tank", "service"},
    "تعليمي": {"school", "university", "college", "kindergarten"},
    "صحي": {"hospital", "clinic"},
    "ديني": {"mosque", "church", "religious", "cathedral", "chapel", "temple", "synagogue", "shrine"},
    "زراعي": {"farm", "farm_auxiliary", "barn", "greenhouse", "stable", "cowshed", "agricultural"},
    "حكومي": {"government", "civic", "public", "fire_station", "police"},
}
_TYPE_LOOKUP = {value: ar for ar, values in TYPE_AR.items() for value in values}


@dataclass
class RawBuilding:
    id: str
    source: str
    polygons: List[List[List[Point]]]     # polygon -> [outer ring, hole, ...]; rings are open (no repeated first point)
    tags: Dict[str, str] = field(default_factory=dict)
    height: Optional[float] = None       # set directly by sources that carry it (Microsoft); OSM parses the tag
    conf: Optional[float] = None         # footprint confidence 0..1 (Microsoft, Google); None when unknown

    @property
    def type_ar(self) -> str:
        return _TYPE_LOOKUP.get(self.tags.get("building", "yes"), tr("غير مصنّف"))

    @property
    def levels(self) -> Optional[int]:
        m = re.match(r"\s*(\d+)", self.tags.get("building:levels", ""))
        return int(m.group(1)) if m else None

    @property
    def height_m(self) -> Optional[float]:
        if self.height is not None:
            return self.height
        m = re.match(r"\s*(\d+(?:[.,]\d+)?)", self.tags.get("height", ""))
        return float(m.group(1).replace(",", ".")) if m else None


class FetchError(Exception):
    def __init__(self, message: str, retriable: bool = True):
        super().__init__(message)
        self.retriable = retriable
        self.wait: Optional[float] = None     # seconds to wait before the next try; None = the normal back-off
        self.status = 0                        # HTTP status when there was one
        self.too_large = False                 # the file exceeds the size limit (do not try other layouts)


class Cancelled(Exception):
    pass


# --------------------------------------------------------------------------- query + parsing
TILE_TIMEOUT = 90          # seconds the server may spend on one tile
COUNT_TIMEOUT = 25         # the cheap "how many buildings are there?" question
SINGLE_TIMEOUT = 150        # the one-request mode for sparse areas
CLIENT_MARGIN_S = 20       # the client gives up this long after the server's own deadline


def build_query(south: float, west: float, north: float, east: float, timeout: Optional[int] = None) -> str:
    bbox = "(%.6f,%.6f,%.6f,%.6f)" % (south, west, north, east)
    return '[out:json][timeout:%d];(way["building"]%s;relation["building"]%s;);out body geom;' % (timeout or TILE_TIMEOUT, bbox, bbox)


def build_count_query(south: float, west: float, north: float, east: float, timeout: Optional[int] = None) -> str:
    bbox = "(%.6f,%.6f,%.6f,%.6f)" % (south, west, north, east)
    return '[out:json][timeout:%d];(way["building"]%s;relation["building"]%s;);out count;' % (timeout or COUNT_TIMEOUT, bbox, bbox)


def count_from_doc(doc: dict) -> Optional[int]:
    """Number of buildings reported by an `out count;` answer; None when the answer is not one."""
    for el in doc.get("elements", []):
        if el.get("type") == "count":
            try:
                tags = el.get("tags", {})
                return int(tags["total"]) if "total" in tags else int(tags.get("ways", 0)) + int(tags.get("relations", 0))
            except (ValueError, TypeError):
                return None
    return None


def query_timeout(query: str, default: int = TILE_TIMEOUT) -> int:
    m = re.search(r"\[timeout:(\d+)\]", query)
    return int(m.group(1)) if m else default


def tiles_for_ring(ring: List[Point], tile_deg: float = TILE_DEG) -> List[Tuple[float, float, float, float]]:
    """(south, west, north, east) tiles that touch the polygon, row by row from the north."""
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    w, e, s, n = min(xs), max(xs), min(ys), max(ys)
    tiles = []
    y = n
    while y > s:
        y0 = max(s, y - tile_deg)
        x = w
        while x < e:
            x1 = min(e, x + tile_deg)
            if rect_intersects_ring(x, y0, x1, y, ring):
                tiles.append((y0, x, y, x1))
            x = x1
        y = y0
    return tiles


def _pts(geometry: list) -> List[Point]:
    return [(g["lon"], g["lat"]) for g in geometry]


def assemble_rings(segments: List[List[Point]]) -> List[List[Point]]:
    """Joins way pieces that share end points into closed rings (open ring result)."""
    segs = [list(s) for s in segments if len(s) > 1]
    rings = []
    while segs:
        cur = segs.pop(0)
        progressed = True
        while cur[0] != cur[-1] and progressed:
            progressed = False
            for i, s in enumerate(segs):
                if s[0] == cur[-1]:
                    cur += s[1:]
                elif s[-1] == cur[-1]:
                    cur += s[-2::-1]
                elif s[-1] == cur[0]:
                    cur = s[:-1] + cur
                elif s[0] == cur[0]:
                    cur = s[:0:-1] + cur
                else:
                    continue
                segs.pop(i)
                progressed = True
                break
        if cur[0] == cur[-1] and len(cur) >= 4:
            rings.append(cur[:-1])
    return rings


def _first_inside(inner: List[Point], outer: List[Point]) -> bool:
    from .geom import point_in_ring
    return point_in_ring(inner[0][0], inner[0][1], outer)


def parse_overpass(doc: dict, source: str = "osm") -> List[RawBuilding]:
    out = []
    for el in doc.get("elements", []):
        tags = el.get("tags") or {}
        if "building" not in tags:
            continue
        if el.get("type") == "way":
            pts = _pts(el.get("geometry") or [])
            if len(pts) >= 4 and pts[0] == pts[-1]:
                out.append(RawBuilding("w%d" % el["id"], source, [[pts[:-1]]], tags))
        elif el.get("type") == "relation":
            outers = [_pts(m["geometry"]) for m in el.get("members", []) if m.get("role") == "outer" and m.get("geometry")]
            inners = [_pts(m["geometry"]) for m in el.get("members", []) if m.get("role") == "inner" and m.get("geometry")]
            outer_rings = assemble_rings(outers)
            inner_rings = assemble_rings(inners)
            polygons = []
            for o in outer_rings:
                holes = [h for h in inner_rings if _first_inside(h, o)]
                polygons.append([o] + holes)
            if polygons:
                out.append(RawBuilding("r%d" % el["id"], source, polygons, tags))
    return out


# --------------------------------------------------------------------------- cache + fetching
class TileCache:
    def __init__(self, folder: str, days: int = CACHE_DAYS):
        self.folder, self.days = folder, days

    def _path(self, query: str) -> str:
        return os.path.join(self.folder, "osm_%s.json.gz" % hashlib.sha256(query.encode("utf-8")).hexdigest()[:20])

    def get(self, query: str) -> Optional[dict]:
        path = self._path(query)
        try:
            if time.time() - os.path.getmtime(path) > self.days * 86400:
                return None
            with gzip.open(path, "rt", encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return None

    def put(self, query: str, doc: dict) -> None:
        try:
            os.makedirs(self.folder, exist_ok=True)
            with gzip.open(self._path(query), "wt", encoding="utf-8") as fh:
                json.dump(doc, fh)
        except OSError:
            pass


Fetcher = Callable[[str, bytes], bytes]


def with_retries(call: Callable[[int], object], tries: int = 3, sleep: Callable[[float], None] = time.sleep,
                 on_retry: Optional[Callable[[int, int, str], None]] = None,
                 cancelled: Callable[[], bool] = lambda: False):
    """Runs `call(attempt)` until it returns, backing off between tries. FetchError(retriable=False) stops at once.
    `call` may raise FetchError or ValueError (an unreadable response counts as a retriable failure)."""
    last = "unknown error"
    for attempt in range(tries):
        if cancelled():
            raise Cancelled()
        try:
            return call(attempt)
        except FetchError as exc:
            last, pause = str(exc), exc.wait
            if not exc.retriable:
                raise
        except ValueError as exc:   # e.g. an HTML error page instead of JSON
            last, pause = "invalid response (%s)" % exc, None
        if attempt + 1 < tries:
            if on_retry:
                on_retry(attempt + 2, tries, last)
            sleep(pause if pause is not None else min(2 ** attempt * BACKOFF_BASE, 15))
    raise FetchError(last, False)


def describe_body(raw: bytes, limit: int = 110) -> str:
    """What a server said, flattened to one short readable line (HTML tags removed)."""
    text = re.sub(r"<[^>]*>", " ", raw.decode("utf-8", "replace"))
    return re.sub(r"\s+", " ", text).strip()[:limit]


_BUSY = re.compile(r"too busy|rate.?limit|too many requests|try again|timed? ?out|runtime error|dispatcher|out of memory", re.I)


def fetch_overpass(fetcher: Fetcher, query: str, tries: int = 5, sleep: Callable[[float], None] = time.sleep,
                   on_retry: Optional[Callable[[int, int, str], None]] = None,
                   cancelled: Callable[[], bool] = lambda: False) -> dict:
    """POSTs the query, rotating endpoints and backing off. Raises FetchError after the last try.

    A busy server is not asked again at once: the next try goes to another instance, and only after every instance has been
    tried does the client wait out the cool-down. Whatever a failing server answered is put into the error text."""
    body = ("data=" + quote(query, safe="")).encode("utf-8")
    n = len(OVERPASS_ENDPOINTS)

    def call(attempt: int) -> dict:
        endpoint = OVERPASS_ENDPOINTS[attempt % n]
        host = urlparse(endpoint).netloc or endpoint
        cool_down = BUSY_WAIT_FACTOR * BACKOFF_BASE if (attempt + 1) % n == 0 else 0.0

        def failure(text: str, busy: bool, status: int = 0, retriable: bool = True) -> FetchError:
            exc = FetchError("%s — %s" % (host, text), retriable)
            exc.status = status
            exc.wait = cool_down if busy else None
            return exc
        try:
            raw = fetcher(endpoint, body)
        except FetchError as exc:
            raise failure(str(exc), exc.status in (429, 504), exc.status, exc.retriable)
        try:
            doc = json.loads(raw.decode("utf-8"))
        except ValueError:
            seen = describe_body(raw)
            raise failure(tr("ردّ فارغ") if not seen else tr("ردّ غير مفهوم: «%s»") % seen, bool(_BUSY.search(seen)))
        remark = str(doc.get("remark", ""))
        if "runtime error" in remark or "out of memory" in remark:
            raise failure(remark[:120], True)
        return doc

    return with_retries(call, tries, sleep, on_retry, cancelled)


def fetch_tile(fetcher: Fetcher, tile: Tuple[float, float, float, float], cache: Optional[TileCache] = None, **kwargs) -> dict:
    return fetch_query(fetcher, build_query(*tile), cache, **kwargs)


def fetch_query(fetcher: Fetcher, query: str, cache: Optional[TileCache] = None, **kwargs) -> dict:
    if cache is not None:
        hit = cache.get(query)
        if hit is not None:
            return hit
    doc = fetch_overpass(fetcher, query, **kwargs)
    if cache is not None:
        cache.put(query, doc)
    return doc
