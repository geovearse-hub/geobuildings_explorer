"""Overture Maps buildings. Pure Python (no Qt, no QGIS, no GDAL), so it is unit-testable.

Overture publishes its buildings as GeoParquet on a public S3 bucket, one folder per release. Reading Parquet is the job of
GDAL (see qgis_bridge/overture.py); this module holds what does not need it: which release to read, how a row of the data
becomes a `RawBuilding`, and the small WKB reader for the geometry.

A "row" is the plain dict the reader yields:
    {"id": str, "wkb": bytes, "class": str|None, "subtype": str|None, "height": float|None, "num_floors": int|None,
     "sources": str|None (JSON text), "underground": bool}
"""
from __future__ import annotations

import json
import re
import struct
from typing import Dict, Iterator, List, Optional, Tuple

from . import osm
from .geom import Point
from .osm import RawBuilding

SOURCE = "overture"
BUCKET = "overturemaps-us-west-2"
RELEASES_PATH = "/vsis3/%s/release/" % BUCKET
FALLBACK_RELEASE = "2026-12-16.0"       # used only when the list of releases cannot be read
MIN_GDAL = 3100000                       # 3.10: spatial filters are pushed down into Parquet datasets; before it every request scans the world
MIN_GDAL_TEXT = "3.10"
MAX_BUILDINGS = 800_000                  # kept in memory as Python objects; more than this needs a smaller area
FIELDS = ("id", "class", "subtype", "height", "num_floors", "sources", "is_underground")   # the only columns that are read

_RELEASE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})\.(\d+)$")     # 2026-12-16.0 (the "-beta" test releases do not match)


class Unavailable(Exception):
    """Overture cannot be read in this QGIS (no GDAL Parquet driver, GDAL too old). The message is for the user."""


class ReadError(Exception):
    """The data could not be read (network, a missing release, a damaged file). The message is for the log."""


def newest_release(names) -> Optional[str]:
    """The latest release folder in a listing such as ['2026-11-19.0/', '2026-12-16.0/', 'index.html']; None if there is none."""
    found = []
    for name in names or ():
        m = _RELEASE.match(str(name).strip().rstrip("/"))
        if m:
            found.append((tuple(int(x) for x in m.groups()), str(name).strip().rstrip("/")))
    return max(found)[1] if found else None


def dataset_path(release: str, bucket: str = BUCKET) -> str:
    """The GDAL name of the whole buildings folder of one release, read as a single layer."""
    return "PARQUET:/vsis3/%s/release/%s/theme=buildings/type=building/" % (bucket, release)


# --------------------------------------------------------------------------- geometry
def parse_wkb(data) -> List[List[List[Point]]]:
    """Polygon / MultiPolygon (plain or ISO Z/M, either byte order) -> [[outer, hole, ...], ...]; rings are open, z and m are dropped.
    Anything else, or damaged data, gives []."""
    data = bytes(data or b"")
    try:
        polys, _ = _geometry(data, 0)
    except (struct.error, IndexError, ValueError):
        return []
    return polys


def _geometry(buf: bytes, pos: int):
    order = "<" if buf[pos] == 1 else ">"
    kind = struct.unpack_from(order + "I", buf, pos + 1)[0]
    pos += 5
    dims = 2
    if kind & 0x80000000 or kind & 0x40000000 or kind & 0x20000000:      # EWKB flags: z, m, srid
        dims += bool(kind & 0x80000000) + bool(kind & 0x40000000)
        if kind & 0x20000000:
            pos += 4
        kind &= 0x0FFFFFFF
    elif kind >= 1000:                                                   # ISO: 1003 = z, 2003 = m, 3003 = zm
        dims += {1: 1, 2: 1, 3: 2}[kind // 1000]
        kind %= 1000
    if kind == 3:
        rings, pos = _rings(buf, pos, order, dims)
        return ([rings] if rings else []), pos
    if kind == 6:
        count = struct.unpack_from(order + "I", buf, pos)[0]
        pos += 4
        out = []
        for _ in range(count):
            polys, pos = _geometry(buf, pos)
            out += polys
        return out, pos
    raise ValueError("not a polygon")


def _rings(buf: bytes, pos: int, order: str, dims: int):
    count = struct.unpack_from(order + "I", buf, pos)[0]
    pos += 4
    rings = []
    for _ in range(count):
        n = struct.unpack_from(order + "I", buf, pos)[0]
        pos += 4
        flat = struct.unpack_from(order + "%dd" % (n * dims), buf, pos)
        pos += 8 * n * dims
        pts = [(flat[i * dims], flat[i * dims + 1]) for i in range(n)]
        if len(pts) > 1 and pts[0] == pts[-1]:
            pts.pop()
        if len(pts) >= 3:
            rings.append(pts)
    # a polygon needs an outer ring; holes without one are meaningless
    return rings, pos


# --------------------------------------------------------------------------- attributes
# Overture's `class` values are the OSM building values, so the type table of osm.py already understands most of them; what it
# does not know falls back to the broad `subtype`.
SUBTYPE_TO_BUILDING = {
    "residential": "residential", "commercial": "commercial", "industrial": "industrial", "education": "school",
    "medical": "hospital", "religious": "religious", "agricultural": "farm", "civic": "government",
}
_EXTRA_CLASSES = {                       # Overture-only spellings of classes osm.py lists under another name
    "dwelling_house": "residential", "semi": "residential", "cabin": "residential", "hut": "residential", "allotment_house": "residential",
    "retail": "commercial", "warehouses": "warehouse", "shop": "commercial", "silo": "agricultural", "greenhouse": "greenhouse",
    "glasshouse": "greenhouse", "church": "religious", "mosque": "religious", "presbyterian": "religious", "monastery": "religious",
    "sports_centre": "commercial", "library": "government", "post_office": "government",
}


def building_tag(cls: Optional[str], subtype: Optional[str]) -> str:
    """The OSM-style `building=` value that gives the right Arabic type name through RawBuilding.type_ar."""
    cls = (cls or "").strip().lower()
    if cls:
        cls = _EXTRA_CLASSES.get(cls, cls)
        if cls in osm._TYPE_LOOKUP and cls != "yes":
            return cls
    return SUBTYPE_TO_BUILDING.get((subtype or "").strip().lower(), "yes")


def confidence_from(sources_json) -> Optional[float]:
    """Confidence (0..1) of the footprint when it comes from a machine-learning source, from the `sources` column; None when it has none."""
    if not sources_json:
        return None
    try:
        items = json.loads(sources_json) if isinstance(sources_json, (str, bytes)) else sources_json
    except ValueError:
        return None
    for item in items if isinstance(items, list) else ():
        value = item.get("confidence") if isinstance(item, dict) else None
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0.0 <= value <= 1.0:
            return float(value)
    return None


def _number(value, minimum: float = 0.0) -> Optional[float]:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > minimum and number == number else None


def to_raw(row: Dict) -> Optional[RawBuilding]:
    """One row of the data -> RawBuilding; None for rows that are not usable footprints (no geometry, underground)."""
    if row.get("underground"):
        return None
    polygons = parse_wkb(row.get("wkb"))
    if not polygons or not row.get("id"):
        return None
    tags = {"building": building_tag(row.get("class"), row.get("subtype"))}
    floors = _number(row.get("num_floors"))
    if floors:
        tags["building:levels"] = str(int(floors))
    return RawBuilding(str(row["id"]), SOURCE, polygons, tags, height=_number(row.get("height")), conf=confidence_from(row.get("sources")))


def raw_buildings(rows) -> Iterator[RawBuilding]:
    for row in rows:
        rb = to_raw(row)
        if rb is not None:
            yield rb


Bbox = Tuple[float, float, float, float]
