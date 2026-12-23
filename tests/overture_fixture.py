"""Writes a small stand-in for the Overture Maps buildings release, with the real column layout.

    python tests/overture_fixture.py OUT_DIR

needs `pyarrow` and `shapely` (any Python; QGIS is not needed). It creates, under OUT_DIR,

    overturemaps-us-west-2/release/2026-11-19.0/theme=buildings/type=building/part-00000-*.parquet     (an older release)
    overturemaps-us-west-2/release/2026-12-16.0/theme=buildings/type=building/part-0000{0,1,2}-*.parquet (the "latest")

so that OUT_DIR can be served by `tests/fake_s3.py` as the public Overture bucket. The files are GeoParquet 1.1 with the
`bbox` covering column, zstd compression and several row groups per file, sorted spatially, like the real ones.
Content: Damanhour (file 0), Alexandria (file 1), Paris (file 2); a few of every kind of feature the plugin must handle.
"""
import json
import math
import os
import random
import sys

import pyarrow as pa
import pyarrow.parquet as pq
from shapely import wkb
from shapely.geometry import MultiPolygon, Polygon, box

BUCKET = "overturemaps-us-west-2"
LATEST, OLDER = "2026-12-16.0", "2026-11-19.0"
AREAS = {          # name -> (west, south, east, north), the cells on a regular grid inside
    "damanhour": (30.43, 31.00, 30.52, 31.07),
    "alexandria": (29.88, 31.17, 29.98, 31.24),
    "paris": (2.30, 48.84, 2.38, 48.89),
}
CLASSES = [("residential", "residential"), ("commercial", "commercial"), ("industrial", "industrial"), ("school", "education"),
           ("hospital", "medical"), ("mosque", "religious"), ("farm", "agricultural"), ("government", "civic"),
           ("garage", "outbuilding"), (None, None)]

SOURCES_T = pa.list_(pa.struct([("property", pa.string()), ("dataset", pa.string()), ("license", pa.string()), ("record_id", pa.string()),
                                ("update_time", pa.string()), ("confidence", pa.float64()), ("between", pa.list_(pa.float64()))]))
NAMES_T = pa.struct([("primary", pa.string()), ("common", pa.map_(pa.string(), pa.string())),
                     ("rules", pa.list_(pa.struct([("variant", pa.string()), ("language", pa.string()), ("value", pa.string())])))])
SCHEMA = pa.schema([
    ("id", pa.string()), ("geometry", pa.binary()),
    ("bbox", pa.struct([("xmin", pa.float32()), ("ymin", pa.float32()), ("xmax", pa.float32()), ("ymax", pa.float32())])),
    ("version", pa.int32()), ("sources", SOURCES_T), ("subtype", pa.string()), ("class", pa.string()), ("names", NAMES_T),
    ("level", pa.int32()), ("has_parts", pa.bool_()), ("height", pa.float64()), ("is_underground", pa.bool_()),
    ("num_floors", pa.int32()), ("num_floors_underground", pa.int32()), ("min_height", pa.float64()), ("min_floor", pa.int32()),
    ("facade_color", pa.string()), ("facade_material", pa.string()), ("roof_material", pa.string()), ("roof_shape", pa.string()),
    ("roof_direction", pa.float64()), ("roof_orientation", pa.string()), ("roof_color", pa.string()), ("roof_height", pa.float64()),
    ("theme", pa.string()), ("type", pa.string()),
])
GEO_META = {"version": "1.1.0", "primary_column": "geometry", "columns": {"geometry": {
    "encoding": "WKB", "geometry_types": ["Polygon", "MultiPolygon"], "crs": None,
    "covering": {"bbox": {"xmin": ["bbox", "xmin"], "ymin": ["bbox", "ymin"], "xmax": ["bbox", "xmax"], "ymax": ["bbox", "ymax"]}}}}}


def _geometry(i: int, x: float, y: float, w: float, h: float):
    if i % 41 == 7:                                              # a building with a courtyard
        return Polygon(box(x, y, x + w, y + h).exterior.coords, [box(x + w * .3, y + h * .3, x + w * .7, y + h * .7).exterior.coords])
    if i % 29 == 3:                                              # two wings
        return MultiPolygon([box(x, y, x + w * .45, y + h), box(x + w * .55, y, x + w, y + h)])
    return box(x, y, x + w, y + h)


def rows_for(name: str, bounds, count: int, seed: int):
    rng = random.Random(seed)
    west, south, east, north = bounds
    cols = int(count ** .5) + 1
    dx, dy = (east - west) / cols, (north - south) / cols
    out = []
    for i in range(count):
        cx, cy = i % cols, i // cols
        # real house sizes: 8-25 m by 8-20 m (about 65-500 m2), one per grid cell of roughly 300 m
        w, h = rng.uniform(8, 25) / (111320 * math.cos(math.radians(south))), rng.uniform(8, 20) / 110570
        x, y = west + cx * dx + dx * .1, south + cy * dy + dy * .1
        geom = _geometry(i, x, y, w, h)
        cls, sub = CLASSES[i % len(CLASSES)]
        ml = i % 5 == 0                                          # some footprints come from a machine-learning source
        src = ([{"property": "", "dataset": "Microsoft ML Buildings", "license": "ODbL-1.0", "record_id": "ml-%d" % i,
                 "update_time": "2023-01-01T00:00:00.000Z", "confidence": 0.5 + ((i // 5) % 5) / 10, "between": None}] if ml else
               [{"property": "", "dataset": "OpenStreetMap", "license": "ODbL-1.0", "record_id": "w%d@3" % (1000 + i),
                 "update_time": "2024-02-01T00:00:00.000Z", "confidence": None, "between": None}])
        minx, miny, maxx, maxy = geom.bounds
        out.append({
            "id": "08b%s%07d-0000-4000-8000-%012d" % (name[:2].encode().hex(), i, i), "geometry": geom.wkb,
            "bbox": {"xmin": minx, "ymin": miny, "xmax": maxx, "ymax": maxy}, "version": 1, "sources": src,
            "subtype": sub, "class": cls, "names": {"primary": "Building %d" % i, "common": None, "rules": None} if i % 7 == 0 else None,
            "level": None, "has_parts": False, "height": float(3 + i % 30) if i % 3 == 0 else None, "is_underground": None,
            "num_floors": 1 + i % 8 if i % 4 == 0 else None, "num_floors_underground": None, "min_height": None, "min_floor": None,
            "facade_color": None, "facade_material": None, "roof_material": None, "roof_shape": None, "roof_direction": None,
            "roof_orientation": None, "roof_color": None, "roof_height": None, "theme": "buildings", "type": "building"})
    out.sort(key=lambda r: (round(r["bbox"]["ymin"], 3), r["bbox"]["xmin"]))
    return out


def write_file(path: str, rows) -> None:
    table = pa.Table.from_pylist(rows, schema=SCHEMA).replace_schema_metadata({"geo": json.dumps(GEO_META)})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    pq.write_table(table, path, compression="zstd", row_group_size=150)


def write_stac(root: str, release: str = None) -> None:
    """The catalogue of one release the way stac.overturemaps.org lays it out: a collection that links one small item per Parquet file,
    each with the file's bounding box and its S3 address."""
    release = release or LATEST
    base = os.path.join(root, "stac", release, "buildings", "building")
    links = [{"rel": "root", "href": "../../../catalog.json", "type": "application/json"}]
    for n, bounds in enumerate(AREAS.values()):
        name = "%05d" % n
        key = "release/%s/theme=buildings/type=building/part-%05d-fixture-c000.zstd.parquet" % (release, n)
        item = {"type": "Feature", "stac_version": "1.1.0", "id": name, "bbox": list(bounds), "properties": {},
                "assets": {"aws": {"href": "s3://%s/%s" % (BUCKET, key)},
                           "azure": {"href": "https://overturemapswestus2.blob.core.windows.net/" + key}}}
        os.makedirs(os.path.join(base, name), exist_ok=True)
        with open(os.path.join(base, name, name + ".json"), "w") as fh:
            json.dump(item, fh)
        links.append({"rel": "item", "href": "./%s/%s.json" % (name, name), "type": "application/geo+json"})
    with open(os.path.join(base, "collection.json"), "w") as fh:
        json.dump({"type": "Collection", "id": "building", "stac_version": "1.1.0", "links": links}, fh)


def build(root: str, counts=(620, 410, 300)) -> dict:
    """Returns {name: [rows]} of the latest release, so tests can compare against what was written."""
    written = {}
    for n, (name, bounds) in enumerate(AREAS.items()):
        rows = rows_for(name, bounds, counts[n], seed=n + 1)
        written[name] = rows
        write_file(os.path.join(root, BUCKET, "release", LATEST, "theme=buildings", "type=building", "part-%05d-fixture-c000.zstd.parquet" % n), rows)
    write_file(os.path.join(root, BUCKET, "release", OLDER, "theme=buildings", "type=building", "part-00000-fixture-c000.zstd.parquet"),
               rows_for("damanhour", AREAS["damanhour"], 50, seed=99))
    write_stac(root)
    write_stac(root, "2026-11-19.0")
    return written


if __name__ == "__main__":
    out = sys.argv[1] if len(sys.argv) > 1 else "overture_fixture"
    w = build(out)
    print("wrote", {k: len(v) for k, v in w.items()}, "to", out)
