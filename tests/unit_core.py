"""Pure-Python tests (no Qt, no QGIS): geometry, Overpass parsing/tiling/cache/retries, extraction pipeline, stats."""
import json, math, os, sys, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.dirname(__file__))
from geobuildings_explorer.core import osm, geom, extract, stats  # noqa: E402
from geobuildings_explorer.core.aoi import Aoi  # noqa: E402
from geobuildings_explorer.core.job import JobState  # noqa: E402

PASS = FAIL = 0
extract.PROBE_MIN_TILES = 10 ** 6      # the older checks exercise the tile loop; the probe has its own checks at the end


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
    else:
        FAIL += 1
        print("FAIL:", name, extra)


from fake_overpass import sq  # noqa: E402


# ---- geometry
ring = [(31.0, 30.0), (31.001, 30.0), (31.001, 30.001), (31.0, 30.001)]
a = geom.ring_area_m2(ring)
expect = 0.001 * 111320 * math.cos(math.radians(30.0005)) * 0.001 * 111132
check("area ~ 10.7k m2", abs(a - expect) / expect < 0.002, a)
check("perimeter", abs(geom.ring_perimeter_m(ring) - 2 * (0.001 * 111320 * math.cos(math.radians(30.0005)) + 111.132)) < 0.5)
hole = [(31.0002, 30.0002), (31.0004, 30.0002), (31.0004, 30.0004), (31.0002, 30.0004)]
check("hole subtracts", geom.polygon_area_m2([ring, hole]) < a)
noisy = [(31.0, 30.0), (31.0005, 30.0000001), (31.001, 30.0), (31.001, 30.001), (31.0, 30.001)]
check("simplify drops collinear", len(geom.simplify_ring(noisy, 0.5)) == 4, geom.simplify_ring(noisy, 0.5))
check("simplify keeps triangle", len(geom.simplify_ring([(0, 0), (1, 0), (0, 1)], 5)) == 3)
c = geom.ring_centroid(ring)
check("centroid", abs(c[0] - 31.0005) < 1e-9 and abs(c[1] - 30.0005) < 1e-9)

# ---- parsing
doc = {"elements": [
    {"type": "way", "id": 1, "tags": {"building": "yes"}, "geometry": sq(30.47, 31.03)},
    {"type": "way", "id": 2, "tags": {"building": "apartments", "building:levels": "5", "height": "16,5 m"}, "geometry": sq(30.471, 31.031)},
    {"type": "way", "id": 3, "tags": {"building": "yes"}, "geometry": sq(30.4, 31.0)[:3]},
    {"type": "way", "id": 4, "tags": {"highway": "residential"}, "geometry": sq(30.4, 31.0)},
    {"type": "relation", "id": 9, "tags": {"building": "mosque"}, "members": [
        {"role": "outer", "geometry": sq(30.48, 31.04, 0.001)[:3]}, {"role": "outer", "geometry": sq(30.48, 31.04, 0.001)[2:]},
        {"role": "inner", "geometry": sq(30.4805, 31.0405, 0.0002)}]}]}
r = osm.parse_overpass(doc)
check("parse count", [b.id for b in r] == ["w1", "w2", "r9"])
check("types", [b.type_ar for b in r] == ["غير مصنّف", "سكني", "ديني"])
check("levels/height", r[1].levels == 5 and r[1].height_m == 16.5)
check("relation rings", len(r[2].polygons) == 1 and len(r[2].polygons[0]) == 2)

# ---- tiles
rect = [(31.0, 30.43), (31.07, 30.43), (31.07, 30.52), (31.0, 30.52)]
tiles = osm.tiles_for_ring(rect)
check("tiles cover bbox", len(tiles) == 4, len(tiles))
tri = [(0.0, 0.0), (0.2, 0.0), (0.0, 0.2)]
check("triangle skips far corner", len(osm.tiles_for_ring(tri)) < len(osm.tiles_for_ring([(0, 0), (0.2, 0), (0.2, 0.2), (0, 0.2)])))

# ---- fetch retries + cache
calls = []


def flaky(url, body):
    calls.append(url)
    if len(calls) < 3:
        return b"<html>busy</html>"
    return json.dumps({"elements": []}).encode()


retries = []
out = osm.fetch_overpass(flaky, "q", sleep=lambda s: None, on_retry=lambda *a: retries.append(a))
check("retry then success", out == {"elements": []} and len(calls) == 3 and retries[0][:2] == (2, 5), (calls, retries))
check("retry reason names the server and what it said", "overpass-api.de" in retries[0][2] and "busy" in retries[0][2], retries[0])
check("endpoints rotate", len(set(calls)) == 3)
try:
    osm.fetch_overpass(lambda u, b: b"nope", "q", sleep=lambda s: None)
    check("fails after tries", False)
except osm.FetchError:
    check("fails after tries", True)
with tempfile.TemporaryDirectory() as tmp:
    cache = osm.TileCache(tmp)
    n = []
    f = lambda u, b: (n.append(1), json.dumps({"elements": [1]}).encode())[1]
    t = (30.0, 31.0, 30.05, 31.05)
    osm.fetch_tile(f, t, cache)
    osm.fetch_tile(f, t, cache)
    check("cache hit", len(n) == 1)


from fake_overpass import fake_overpass  # noqa: E402

aoi = Aoi.from_bbox(31.00, 30.43, 31.08, 30.50, "preset", "اختبار")
events = []
req = extract.Request(aoi, {"min_area": 15, "max_area": 10000, "simplify": True, "tolerance": 0.5, "use_cache": False}, ["osm"], "اختبار")
saved = []
res = extract.run_extraction(req, fake_overpass, events.append, save=lambda r, p: (p(0.5), saved.append(r.total), "/tmp/x.gpkg")[2])
job = JobState("اختبار")
job.status = "running"
for ev in events:
    job.apply(ev)
check("pipeline produced buildings", res.total > 500, res.total)
check("no duplicate ids", len({b.id for b in res.buildings}) == res.total)
check("duplicates counted", res.duplicates > 0 and res.raw_count == res.total + res.duplicates + res.outside + res.too_small + res.too_large,
      (res.raw_count, res.total, res.duplicates, res.outside, res.too_small, res.too_large))
check("tiny filtered", res.too_small >= 1)
check("all inside aoi", all(31.0 <= b.centroid[0] <= 31.08 and 30.43 <= b.centroid[1] <= 30.50 for b in res.buildings))
check("saved called", saved == [res.total] and res.output_path == "/tmp/x.gpkg")
check("all steps done", all(s.state == "done" for s in job.steps), [s.state for s in job.steps])
check("source done", job.sources["osm"].state == "done" and job.sources["osm"].progress == 1.0)
check("counts applied", job.unique_count == res.total and abs(job.footprint_km2 - res.footprint_km2) < 1e-6)
check("log has retry-free run", any("اكتمل استخراج" in l[2] for l in job.log))
st = stats.compute_stats(res)
check("stats totals", st.total == res.total and sum(c for _, c in st.sizes) == res.total)
check("zones add up", sum(z[1] for z in st.zones) == res.total, (sum(z[1] for z in st.zones), res.total))
check("zone km2 add up", abs(sum(z[2] for z in st.zones) - aoi.area_km2) < 0.01)
check("types", dict(st.by_type).get("سكني", 0) > 0)
check("map footprints", len(res.map_footprints(100)) <= 100 and len(res.records(5)) == 5)

# cancellation
count = [0]


def cancel_soon():
    count[0] += 1
    return count[0] > 6


try:
    extract.run_extraction(req, fake_overpass, lambda e: None, cancelled=cancel_soon)
    check("cancel raises", False)
except osm.Cancelled:
    check("cancel raises", True)

# failures: server down -> aborts, no partial garbage
def down(u, b):
    raise osm.FetchError("timeout", True)


try:
    extract.run_extraction(req, down, lambda e: None, sleep=lambda s: None)
    check("down raises", False)
except extract.ExtractionError as exc:
    check("down raises", "تعذّر الاتصال" in str(exc))
try:
    extract.run_extraction(extract.Request(aoi, {}, ["google"]), fake_overpass, lambda e: None)
    check("needs osm", False)
except extract.ExtractionError:
    check("needs osm", True)
big = Aoi.from_bbox(28.0, 28.0, 33.0, 32.0, "preset")
try:
    extract.run_extraction(extract.Request(big, {}, ["osm"]), fake_overpass, lambda e: None)
    check("too many tiles", False)
except extract.ExtractionError as exc:
    check("too many tiles", "بلاطة" in str(exc) or "كبيرة" in str(exc), str(exc))


# =========================================================================== Microsoft + merge
from geobuildings_explorer.core import microsoft, merge  # noqa: E402
import fake_overpass as fo  # noqa: E402

check("tile z1", microsoft.quadkey(*microsoft.tile_of(10, 10, 1), 1) == "1" and microsoft.quadkey(*microsoft.tile_of(-10, 10, 1), 1) == "0"
      and microsoft.quadkey(*microsoft.tile_of(10, -10, 1), 1) == "3")
x, y = microsoft.tile_of(31.0, 30.45)
w, s_, e, n_ = microsoft.tile_bounds(x, y)
check("tile contains point", w <= 31.0 <= e and s_ <= 30.45 <= n_ and len(microsoft.quadkey(x, y)) == 9, (w, s_, e, n_))
check("quadkey roundtrip", fo.tile_from_quadkey(microsoft.quadkey(x, y)) == (x, y))
cross = [(30.93, 30.43), (31.0, 30.43), (31.0, 30.50), (30.93, 30.50)]
qks = microsoft.quadkeys_for_ring(cross)
check("area across a tile edge needs 2 quadkeys", len(qks) == 2, qks)
check("latest manifest = newest date", microsoft.latest_manifest_url("a %s b %s" % (fo.README_OLD, fo.README_NEW)) == fo.README_NEW)
check("no manifest in README -> fallback", microsoft.latest_manifest_url("nothing") == microsoft.FALLBACK_MANIFEST)
man = microsoft.parse_manifest("Location,QuadKey,Url,Size,UploadDate\nEgypt,12232011,u1,12.5MB,x\nEgypt,122320113,u2,2048,x\n", {"012232011", "122320113"})
check("manifest: zfill, filter, sizes", set(man) == {"012232011", "122320113"} and man["012232011"][0].size == 12_500_000 and man["122320113"][0].size == 2048, man)
try:
    microsoft.parse_manifest("a,b\n1,2\n", {"x"})
    check("bad manifest raises", False)
except ValueError:
    check("bad manifest raises", True)

# file reader
tmpf = tempfile.mkdtemp()
qk = qks[1]
window = (30.93, 30.43, 31.0, 30.50)
path = os.path.join(tmpf, "f.csv.gz")
open(path, "wb").write(fo.ms_file(qk, window, fo._bounds(qk)))
items = list(microsoft.iter_file(path, qk, (30.93, 30.43, 31.0, 30.50)))
check("reader skips decoys + broken lines", 0 < len(items) and all(30.9 < b.polygons[0][0][0][0] < 31.1 for b in items), len(items))
check("reader: height/conf", any(b.height == 6.5 for b in items) and any(b.height is None for b in items) and any(b.conf == 0.4 for b in items))
check("reader: ids unique", len({b.id for b in items}) == len(items))

# merge primitives
sqr = lambda x0, y0, d: [[(x0, y0), (x0 + d, y0), (x0 + d, y0 + d), (x0, y0 + d)]]
check("clip area half overlap", abs(merge.clip_area(sqr(0, 0, 2), sqr(1, 0, 2)) - 2.0) < 1e-9)
check("clip area disjoint", merge.clip_area(sqr(0, 0, 1), sqr(5, 5, 1)) == 0.0)
check("clip area contained", abs(merge.clip_area(sqr(0, 0, 4), sqr(1, 1, 1)) - 1.0) < 1e-9)


def mk(kind, i, x0, y0, d=0.0002, h=None, conf=None):
    ring = sqr(x0, y0, d)[0]
    return stats.Building("%s-%d" % (kind, i), kind, [[ring]], "غير مصنّف", geom.polygon_area_m2([ring]), 0.0,
                          geom.ring_centroid(ring), height_m=h, confidence=conf)


osm_b = [mk("osm", 1, 31.0, 30.0), mk("osm", 2, 31.01, 30.0)]
ms_b = [mk("microsoft", 1, 31.00003, 30.00002, h=7.0, conf=0.9), mk("microsoft", 2, 31.02, 30.0)]
k, rm = merge.merge_sources({"osm": osm_b, "microsoft": ms_b}, 0, 50)
check("merge: duplicate dropped, OSM kept", len(k) == 3 and rm == {"microsoft": 1} and {b.id for b in k} == {"osm-1", "osm-2", "microsoft-2"}, (len(k), rm))
check("merge: survivor inherits height/confidence", [b for b in k if b.id == "osm-1"][0].height_m == 7.0 and [b for b in k if b.id == "osm-1"][0].confidence == 0.9)
k, rm = merge.merge_sources({"osm": [mk("osm", 1, 31.0, 30.0)], "microsoft": [mk("microsoft", 1, 31.00003, 30.00002)]}, 1, 50)
check("merge: priority strategy keeps Microsoft", [b.id for b in k] == ["microsoft-1"])
k, rm = merge.merge_sources({"osm": osm_b, "microsoft": ms_b}, 2, 50)
check("merge: strategy 'keep all'", len(k) == 4 and not rm)
k, rm = merge.merge_sources({"osm": osm_b, "microsoft": ms_b}, 0, 95)
check("merge: high threshold keeps both", len(k) == 4, len(k))

# full pipeline: OSM + Microsoft against fakes
fo_osm = fake_overpass
aoi2 = Aoi.from_bbox(30.93, 30.43, 31.0, 30.50, "coordinates", "اختبار 2")
rows = [("Egypt", q) for q in qks]
routes = fo.ms_routes(rows, window)
dl_calls = []
downloader = fo.make_downloader(routes, microsoft.README_URL, dl_calls)
cache_dir = tempfile.mkdtemp()
base_cfg = {"min_area": 15, "max_area": 10000, "simplify": True, "tolerance": 0.5, "use_cache": True, "min_conf": 0.0, "overlap": 50, "merge_index": 0}


def run(sources, cfg=None, **kw):
    ev = []
    req = extract.Request(aoi2, dict(base_cfg, **(cfg or {})), sources, "اختبار 2", cache_dir)
    r = extract.run_extraction(req, fo_osm, ev.append, download=downloader, sleep=lambda s: None, **kw)
    j = JobState("x")
    j.status = "running"
    for e in ev:
        j.apply(e)
    return r, j


r_osm, _ = run(["osm"])
r_ms, j_ms = run(["microsoft"])
check("MS only: buildings + prefix", r_ms.total > 400 and all(b.id.startswith("MS-") and b.source == "microsoft" for b in r_ms.buildings), r_ms.total)
check("MS only: manifest from newest README link", README_NEW_USED if (README_NEW_USED := any(c == fo.README_NEW for c in dl_calls)) else False)
check("MS only: old release not touched", fo.README_OLD not in dl_calls)
check("MS only: both tile files downloaded", sum(1 for c in dl_calls if "/data/Egypt/" in c) == 2, dl_calls)
check("MS only: confidence + height kept", any(b.confidence == 0.4 for b in r_ms.buildings) and any(b.height_m == 6.5 for b in r_ms.buildings))
check("MS only: source state done", j_ms.sources["microsoft"].state == "done" and "osm" not in j_ms.sources)
check("MS only: all inside AOI", all(30.93 <= b.centroid[0] <= 31.0 and 30.43 <= b.centroid[1] <= 30.50 for b in r_ms.buildings))
n_dl = len(dl_calls)
r_ms2, _ = run(["microsoft"])
check("MS rerun: served from cache", len(dl_calls) == n_dl and r_ms2.total == r_ms.total, (len(dl_calls), n_dl))
r_lo, _ = run(["microsoft"], {"min_conf": 0.5})
check("MS min_conf drops the guesses", 0 < r_lo.total < r_ms.total, (r_lo.total, r_ms.total))

r_all, j_all = run(["osm", "microsoft"])
dups = r_all.duplicates
check("both: merged total < sum", r_all.total < r_osm.total + r_ms.total, (r_all.total, r_osm.total, r_ms.total))
check("both: from both sources", {b.source for b in r_all.buildings} == {"osm", "microsoft"})
check("both: OSM wins overlaps (all OSM kept)", sum(1 for b in r_all.buildings if b.source == "osm") == r_osm.total)
check("both: step log mentions merge", any("دُمج" in l[2] for l in j_all.log), [l[2] for l in j_all.log][-4:])
check("both: two source rows", set(j_all.sources) == {"osm", "microsoft"} and all(s.state == "done" for s in j_all.sources.values()))
check("both: ids unique", len({b.id for b in r_all.buildings}) == r_all.total)
r_keep, _ = run(["osm", "microsoft"], {"merge_index": 2})
check("both: 'keep all' = sum", r_keep.total == r_osm.total + r_ms.total, (r_keep.total, r_osm.total, r_ms.total))
r_pri, _ = run(["osm", "microsoft"], {"merge_index": 1})
check("both: priority to Microsoft keeps all MS", sum(1 for b in r_pri.buildings if b.source == "microsoft") == r_ms.total)
st2 = stats.compute_stats(r_all)
check("stats by source", {k for k, _, _ in st2.by_source} == {"osm", "microsoft"} and sum(c for _, _, c in st2.by_source) == r_all.total)

# failures
try:
    extract.run_extraction(extract.Request(aoi2, dict(base_cfg), ["microsoft"], "x", tempfile.mkdtemp()), None, lambda e: None,
                           download=fo.make_downloader(routes, microsoft.README_URL, fail=lambda u: True), sleep=lambda s: None)
    check("MS network down raises", False)
except extract.ExtractionError as exc:
    check("MS network down raises", "بيانات Microsoft" in str(exc), str(exc))
ev3 = []
no_readme = {k: v for k, v in routes.items() if k != "README"}
no_readme[microsoft.FALLBACK_MANIFEST] = routes[fo.README_NEW]
r3 = extract.run_extraction(extract.Request(aoi2, dict(base_cfg), ["microsoft"], "x", tempfile.mkdtemp()), None, ev3.append,
                            download=fo.make_downloader(no_readme, microsoft.README_URL), sleep=lambda s: None)
check("README missing -> fallback manifest + warning", r3.total == r_ms.total and any("آخر فهرس معروف" in e[2] for e in ev3 if e[0] == "log"))
far = Aoi.from_bbox(10.0, 10.0, 10.05, 10.05, "coordinates")
ev4 = []
r4 = extract.run_extraction(extract.Request(far, dict(base_cfg), ["microsoft"], "x", tempfile.mkdtemp()), None, ev4.append,
                            download=downloader, sleep=lambda s: None)
check("outside coverage -> warning, no buildings", r4.total == 0 and any("خارج نطاق التغطية" in e[2] for e in ev4 if e[0] == "log"))
bad = dict(routes)
bad[fo.README_NEW] = b"x,y\n1,2\n"
try:
    extract.run_extraction(extract.Request(aoi2, dict(base_cfg), ["microsoft"], "x", tempfile.mkdtemp()), None, lambda e: None,
                           download=fo.make_downloader(bad, microsoft.README_URL), sleep=lambda s: None)
    check("unexpected manifest raises", False)
except extract.ExtractionError as exc:
    check("unexpected manifest raises", "بصيغة غير متوقعة" in str(exc), str(exc))


# =========================================================================== Google Open Buildings
from geobuildings_explorer.core import google, s2  # noqa: E402

google.BUCKET = fo.BASE + "/open-buildings-data/v3/"       # keep the tests off the real internet
check("S2: AOI inside one level-6 cell", s2.tokens_for_ring(aoi2.ring, 6) == ["1459"], s2.tokens_for_ring(aoi2.ring, 6))
two = Aoi.from_bbox(30.12, 30.43, 30.19, 30.50, "coordinates", "حدّ خلية")
check("S2: AOI across a cell edge needs 2 cells", set(s2.tokens_for_ring(two.ring, 6)) == {"145f", "1459"}, s2.tokens_for_ring(two.ring, 6))
check("urls: no-header file first, then the header file",
      google.urls_for("1459") == [fo.BASE + "/open-buildings-data/v3/polygons_s2_level_6_gzip_no_header/1459_buildings.csv.gz",
                                  fo.BASE + "/open-buildings-data/v3/polygons_s2_level_6_gzip/1459_buildings.csv.gz"])
p1 = google.parse_wkt("POLYGON((0 0, 1 0, 1 1, 0 1, 0 0))")
check("wkt polygon", len(p1) == 1 and len(p1[0]) == 1 and p1[0][0] == [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0), (0.0, 1.0)], p1)
p2 = google.parse_wkt("POLYGON((0 0, 4 0, 4 4, 0 4, 0 0),(1 1, 2 1, 2 2, 1 2, 1 1))")
check("wkt hole", len(p2) == 1 and len(p2[0]) == 2 and len(p2[0][1]) == 4, p2)
p3 = google.parse_wkt("MULTIPOLYGON(((0 0, 1 0, 1 1, 0 0)),((5 5, 6 5, 6 6, 5 6, 5 5),(5.2 5.2, 5.4 5.2, 5.4 5.4, 5.2 5.2)))")
check("wkt multipolygon", len(p3) == 2 and len(p3[0]) == 1 and len(p3[1]) == 2, p3)
check("wkt garbage", google.parse_wkt("POINT(1 2)") == [] and google.parse_wkt("not wkt") == [] and google.parse_wkt("") == [])
check("wkt degenerate ring dropped", google.parse_wkt("POLYGON((0 0, 1 1, 0 0))") == [])

gwin = (30.93, 30.43, 31.0, 30.50)
gfiles = fo.google_files(gwin)
check("fake google: one cell for the window", list(gfiles) == ["1459"], list(gfiles))
gdir = tempfile.mkdtemp()
for header in (False, True):
    gp = os.path.join(gdir, "g%d.csv.gz" % header)
    with open(gp, "wb") as fh:
        fh.write(fo.google_bytes(gfiles["1459"], header))
    items = list(google.iter_file(gp, "1459", gwin))
    check("iter_file (header=%s): lattice houses only" % header, 400 < len(items) < len(gfiles["1459"])
          and all(b.source == "google" and 0.65 <= b.conf <= 1 and b.id.startswith("7GFAKE") for b in items), len(items))
    if header:
        n_header = len(items)
    else:
        n_plain = len(items)
check("iter_file: header and header-less files give the same buildings", n_header == n_plain, (n_header, n_plain))
check("iter_file: decoys and broken rows skipped", n_plain == len(gfiles["1459"]) - 3, (n_plain, len(gfiles["1459"])))

groutes = dict(fo.google_routes(gwin, fo.BASE))
groutes.update(routes)                                   # Microsoft + Google served by the same fake host
g_calls = []
gdl = fo.make_downloader(groutes, microsoft.README_URL, g_calls)
gcache = tempfile.mkdtemp()


def grun(sources, cfg=None, aoi=aoi2, dl=None, cache=None, **kw):
    ev = []
    req = extract.Request(aoi, dict(base_cfg, **(cfg or {})), sources, "اختبار Google", cache or gcache)
    r = extract.run_extraction(req, fo_osm, ev.append, download=dl or gdl, sleep=lambda s: None, **kw)
    j = JobState("x")
    j.status = "running"
    for e in ev:
        j.apply(e)
    return r, j, ev


r_g, j_g, ev_g = grun(["google"])
check("Google only: buildings, prefix and source", r_g.total > 400 and all(b.id.startswith("GG-") and b.source == "google" for b in r_g.buildings), r_g.total)
check("Google only: confidence kept in range", all(b.confidence is not None and 0.65 <= b.confidence <= 1 for b in r_g.buildings))
check("Google only: source state done", j_g.sources["google"].state == "done" and set(j_g.sources) == {"google"}, {k: v.state for k, v in j_g.sources.items()})
check("Google only: one cell file downloaded", len(g_calls) == 1 and "no_header" in g_calls[0], g_calls)
check("Google only: no OSM fetch needed", not any(e[0] == "source" and e[1] == "osm" for e in ev_g))
n_calls = len(g_calls)
r_g2, _, _ = grun(["google"])
check("Google cache reuse: no new download", len(g_calls) == n_calls and r_g2.total == r_g.total, (len(g_calls), n_calls))
r_gc, _, _ = grun(["google"], {"min_conf": 0.7})
check("min_conf applies to Google (0.66 dropped)", 0 < r_gc.total < r_g.total and all(b.confidence >= 0.7 for b in r_gc.buildings), (r_gc.total, r_g.total))
nc = tempfile.mkdtemp()
grun(["google"], {"use_cache": False}, cache=nc)
left = [f for r_, d_, fs in os.walk(nc) for f in fs]
check("use_cache off: cell file removed afterwards", not left, left)

# header-layout only: the first URL answers 404, the second one works
hroutes = dict(fo.google_routes(gwin, fo.BASE, header_layout=True))
h_calls = []
r_h, _, _ = grun(["google"], cache=tempfile.mkdtemp(), dl=fo.make_downloader(hroutes, microsoft.README_URL, h_calls))
check("header layout fallback", r_h.total == r_g.total and len(h_calls) == 2 and "no_header" in h_calls[0] and "no_header" not in h_calls[1], (r_h.total, h_calls))

# a cell with no file at all -> warning, no failure
ev_m = []
r_m = extract.run_extraction(extract.Request(aoi2, dict(base_cfg), ["google"], "x", tempfile.mkdtemp()), None, ev_m.append,
                             download=fo.make_downloader({}, microsoft.README_URL), sleep=lambda s: None)
msgs = [e[2] for e in ev_m if e[0] == "log"]
check("missing cell -> warning, empty result", r_m.total == 0 and any("لا توجد بيانات للخلية" in m for m in msgs) and any("قد يكون عنوان الملفات" in m for m in msgs), msgs)

# two cells: one present, one missing
t2 = s2.tokens_for_ring(two.ring, 6)
tw_routes = dict(fo.google_routes((30.12, 30.43, 30.19, 30.50), fo.BASE))
check("two-cell fake: both cells served", len(tw_routes) == 2, list(tw_routes))
r_tw, _, ev_tw = grun(["google"], aoi=two, cache=tempfile.mkdtemp(), dl=fo.make_downloader(tw_routes, microsoft.README_URL))
check("two cells: both processed", r_tw.total > 400 and sum(1 for e in ev_tw if e[0] == "log" and "اكتملت معالجة الخلية" in e[2]) == 2, r_tw.total)
one_gone = {u: b for u, b in tw_routes.items() if "145f" not in u}
r_tg, _, ev_tg = grun(["google"], aoi=two, cache=tempfile.mkdtemp(), dl=fo.make_downloader(one_gone, microsoft.README_URL))
check("two cells, one missing: partial result + warning", 0 < r_tg.total < r_tw.total and any("لا توجد بيانات" in e[2] for e in ev_tg if e[0] == "log"), (r_tg.total, r_tw.total))

# network failure and size guard
g_fail_calls = []
try:
    grun(["google"], cache=tempfile.mkdtemp(), dl=fo.make_downloader(groutes, microsoft.README_URL, g_fail_calls, fail=lambda u: "level_6" in u))
    check("Google network failure raises", False)
except extract.ExtractionError as exc:
    check("Google network failure raises", "بيانات Google" in str(exc) and len(g_fail_calls) == 3, (str(exc), len(g_fail_calls)))
big_calls = []


def too_big(url, dest, on_progress, max_bytes=None):
    big_calls.append(max_bytes)
    exc = osm.FetchError("حجم الملف كبير جداً (2000 ميغابايت)؛ صغّر المنطقة أو استخدم مصدراً آخر.", False)
    exc.too_large = True
    raise exc


try:
    grun(["google"], cache=tempfile.mkdtemp(), dl=too_big)
    check("oversize file raises", False)
except extract.ExtractionError as exc:
    check("oversize file raises", "كبير" in str(exc) and len(big_calls) == 1 and big_calls[0] == extract.MAX_GOOGLE_FILE_MB * 1_000_000, (str(exc), big_calls))
huge = Aoi.from_bbox(27.0, 27.0, 33.0, 31.0, "preset")
try:
    grun(["google"], aoi=huge, cache=tempfile.mkdtemp())
    check("too many Google cells", False)
except extract.ExtractionError as exc:
    check("too many Google cells", "ملف بيانات من Google" in str(exc), str(exc))

# all three sources and the merge strategies
r_3, j_3, _ = grun(["osm", "microsoft", "google"])
kinds = {b.source for b in r_3.buildings}
check("three sources: all contribute", kinds == {"osm", "microsoft", "google"} and set(j_3.sources) == {"osm", "microsoft", "google"}, kinds)
check("three sources: all rows done", all(v.state == "done" for v in j_3.sources.values()))
r_two, _, _ = grun(["osm", "microsoft"])
check("three sources: Google adds only its non-overlapping houses", r_two.total < r_3.total < r_two.total + r_g.total, (r_two.total, r_3.total, r_g.total))
check("three sources: duplicates counted", r_3.duplicates > r_two.duplicates, (r_3.duplicates, r_two.duplicates))
osm_n = sum(1 for b in r_3.buildings if b.source == "osm")
check("recommended merge keeps every OSM house", osm_n == len([b for b in r_osm.buildings]), (osm_n, r_osm.total))
r_k3, _, _ = grun(["osm", "microsoft", "google"], {"merge_index": 2})
check("keep-all merge = sum of the three", r_k3.total == r_osm.total + r_ms.total + r_g.total, (r_k3.total, r_osm.total, r_ms.total, r_g.total))
r_p3, _, _ = grun(["osm", "microsoft", "google"], {"merge_index": 1})
check("priority Microsoft>Google>OSM keeps all Microsoft", sum(1 for b in r_p3.buildings if b.source == "microsoft") == r_ms.total)
check("priority: Google beats OSM", sum(1 for b in r_p3.buildings if b.source == "google") >= sum(1 for b in r_3.buildings if b.source == "google"))
sb = stats.compute_stats(r_3)
check("stats: three sources", {k for k, _, _ in sb.by_source} == {"osm", "microsoft", "google"} and sum(c for _, _, c in sb.by_source) == r_3.total)
cancel_n = [0]


def cancel_g():
    cancel_n[0] += 1
    return cancel_n[0] > 3


try:
    grun(["google"], cache=tempfile.mkdtemp(), cancelled=cancel_g)
    check("Google cancel raises", False)
except osm.Cancelled:
    check("Google cancel raises", True)


# =========================================================================== OpenStreetMap: quick probe, one-request mode, pacing
import time as _time  # noqa: E402
from urllib.parse import unquote as _unquote  # noqa: E402

check("count_from_doc total", osm.count_from_doc({"elements": [{"type": "count", "tags": {"total": "12", "ways": "9", "relations": "3"}}]}) == 12)
check("count_from_doc ways+relations", osm.count_from_doc({"elements": [{"type": "count", "tags": {"ways": "9", "relations": "3"}}]}) == 12)
check("count_from_doc not a count answer", osm.count_from_doc({"elements": []}) is None and osm.count_from_doc({"elements": [{"type": "count", "tags": {"total": "x"}}]}) is None)
check("query_timeout", osm.query_timeout(osm.build_query(1, 2, 3, 4)) == osm.TILE_TIMEOUT and osm.query_timeout(osm.build_count_query(1, 2, 3, 4)) == osm.COUNT_TIMEOUT)
check("count query asks for out count", "out count;" in osm.build_count_query(30, 31, 31, 32) and "out body geom" not in osm.build_count_query(30, 31, 31, 32))

extract.PROBE_MIN_TILES = 3
q_calls = []
sleeps = []


def counting(handler):
    def fetch(url, body):
        q_calls.append(_unquote(body.decode()[5:]))
        return handler(url, body)
    return fetch


def orun(handler, cfg=None, aoi=aoi2, sleep=lambda x: sleeps.append(x)):
    q_calls.clear()
    ev = []
    req = extract.Request(aoi, dict(base_cfg, use_cache=False, **(cfg or {})), ["osm"], "x", tempfile.mkdtemp())
    r = extract.run_extraction(req, counting(handler), ev.append, sleep=sleep)
    return r, [e[2] for e in ev if e[0] == "log"]


n_tiles = len(osm.tiles_for_ring(aoi2.ring))
r_empty, logs = orun(fo.fake_overpass_empty)
check("empty area: one request instead of one per tile", n_tiles >= 3 and len(q_calls) == 1 and "out count" in q_calls[0] and r_empty.total == 0, (n_tiles, len(q_calls)))
check("empty area: says so", any("لا توجد مبانٍ مسجّلة" in m for m in logs), logs)
r_sparse, logs = orun(fake_overpass)
check("sparse area: count + one whole-area request", len(q_calls) == 2 and "out count" in q_calls[0] and "out body geom" in q_calls[1], q_calls)
check("sparse area: same buildings as the tile loop", r_sparse.total == r_osm.total and r_sparse.total > 400, (r_sparse.total, r_osm.total))
check("sparse area: says one request", any("بطلب واحد" in m for m in logs), logs)
extract.SINGLE_MAX_BUILDINGS = 100
r_dense, logs = orun(fake_overpass)
check("dense area: count then tiles", len(q_calls) == 1 + n_tiles and r_dense.total == r_osm.total, (len(q_calls), n_tiles, r_dense.total))
extract.SINGLE_MAX_BUILDINGS = 20000


def probe_down(url, body):
    if "out count" in _unquote(body.decode()[5:]):
        raise osm.FetchError("timeout", True)
    return fake_overpass(url, body)


r_pd, logs = orun(probe_down)
check("probe failure: warns and falls back to tiles", r_pd.total == r_osm.total and any("تعذّر الفحص السريع" in m for m in logs), (r_pd.total, logs))
check("probe tries only twice", sum(1 for c in q_calls if "out count" in c) == 2, len(q_calls))


def single_down(url, body):
    q = _unquote(body.decode()[5:])
    if "timeout:%d" % osm.SINGLE_TIMEOUT in q:
        raise osm.FetchError("timeout", True)
    return fake_overpass(url, body)


r_sd, logs = orun(single_down)
check("one-request failure: falls back to tiles", r_sd.total == r_osm.total and any("فشل الطلب الواحد" in m for m in logs), (r_sd.total, logs))
two_tiles = Aoi.from_bbox(30.93, 30.43, 31.0, 30.46, "coordinates", "بلاطتان")
check("small areas skip the probe", len(osm.tiles_for_ring(two_tiles.ring)) < 3)
r_small, _ = orun(fake_overpass, aoi=two_tiles)
check("small area: tiles only, no count", all("out count" not in c for c in q_calls) and len(q_calls) == len(osm.tiles_for_ring(two_tiles.ring)), q_calls)
sleeps.clear()
orun(fo.fake_overpass_empty, aoi=Aoi.from_bbox(30.93, 30.43, 31.0, 30.50, "coordinates", "x"))
extract.SINGLE_MAX_BUILDINGS = 0
orun(fake_overpass)
extract.SINGLE_MAX_BUILDINGS = 20000
check("requests are paced (fast server -> short sleeps, never more than the gap)", sleeps and all(0 < x <= extract.MIN_REQUEST_GAP for x in sleeps), sleeps[:5])

extract.WAIT_NOTICE_S = 0.05


def slow(url, body):
    _time.sleep(0.3)
    return fo.fake_overpass_empty(url, body)


_, logs = orun(slow)
check("slow server: waiting notices are logged", sum(1 for m in logs if "ما زلنا ننتظر" in m) >= 2, logs)
extract.WAIT_NOTICE_S = 20.0
extract.PROBE_MIN_TILES = 10 ** 6


# =========================================================================== download meter
class _FakeCtx:
    def __init__(self):
        self.lines = []

    def log(self, level, text):
        self.lines.append(text)


extract.METER_MIN_S = 0.0
fc = _FakeCtx()
meter = extract._Meter(fc, "Google", "الخلية 1 من 2")
for got in (0, 5_000_000, 20_000_000, 40_000_000, 100_000_000, 100_000_000):
    meter(got, 100_000_000)
    _time.sleep(0.01)
check("meter: announces the size once", sum(1 for t in fc.lines if "حجم الملف نحو 100 ميغابايت" in t) == 1, fc.lines)
check("meter: one line per 10% step, with speed and time left", 2 <= len([t for t in fc.lines if "تم تنزيل" in t]) <= 5 and all("ميغابايت/ث" in t and "المتبقي" in t for t in fc.lines if "تم تنزيل" in t), fc.lines)
check("meter: never says 100% before the end", not any("تم تنزيل 100" in t for t in fc.lines), fc.lines)
check("meter: silent for small files", (lambda c: (extract._Meter(c, "Microsoft", "x")(1000, 2000), c.lines)[1])(_FakeCtx()) == [])
check("duration words", extract._duration(30) == "نحو 30 ثانية" and extract._duration(300) == "نحو 5 دقيقة" and extract._duration(7200) == "نحو 2.0 ساعة", (extract._duration(30), extract._duration(300), extract._duration(7200)))
extract.METER_MIN_S = 2.0

# a data file that arrives already decompressed (Content-Encoding) still reads
import gzip as _gz  # noqa: E402
plain = os.path.join(tempfile.mkdtemp(), "plain.csv")
with _gz.open(os.path.join(gdir, "g0.csv.gz"), "rb") as src, open(plain, "wb") as dst:
    dst.write(src.read())
check("Google: plain (not gzip) file reads the same", len(list(google.iter_file(plain, "1459", gwin))) == n_plain)
ms_dir = tempfile.mkdtemp()
ms_raw = fo.ms_file(qks[0], window, fo._bounds(qks[0]))
ms_gz_path, ms_plain = os.path.join(ms_dir, "ms.csv.gz"), os.path.join(ms_dir, "ms.csv")
open(ms_gz_path, "wb").write(ms_raw)
open(ms_plain, "wb").write(_gz.decompress(ms_raw))
n_ms_gz = len(list(microsoft.iter_file(ms_gz_path, qks[0], window)))
check("Microsoft: plain (not gzip) file reads the same", n_ms_gz > 100 and len(list(microsoft.iter_file(ms_plain, qks[0], window))) == n_ms_gz, n_ms_gz)


# =========================================================================== Overpass: what failing servers say, busy servers, partial results
def always(body):
    seen = []

    def fetch(url, b):
        seen.append(url)
        if isinstance(body, Exception):
            raise body
        return body
    return fetch, seen


def attempts(fetch, tries=5):
    sl, rs = [], []
    try:
        osm.fetch_overpass(fetch, "q", tries=tries, sleep=sl.append, on_retry=lambda *a: rs.append(a))
        err = None
    except osm.FetchError as exc:
        err = str(exc)
    return err, sl, rs


f_empty, seen_e = always(b"")
err, sl, rs = attempts(f_empty)
check("empty answer is named", err and "ردّ فارغ" in err and len(seen_e) == 5, err)
check("endpoints are tried in turn", seen_e[:4] == osm.OVERPASS_ENDPOINTS[:4] and seen_e[4] == osm.OVERPASS_ENDPOINTS[0], seen_e)
check("a non-busy bad answer backs off normally", sl == [min(2 ** i * osm.BACKOFF_BASE, 15) for i in range(4)], sl)
f_busy, _ = always(b"<html><body><p>The server is probably too busy to handle your request.</p></body></html>")
err, sl, rs = attempts(f_busy)
check("busy page: shown without tags", err and "too busy" in err and "<" not in err, err)
check("busy: other servers at once, cool-down only after a full round", sl == [0.0, 0.0, 0.0, osm.BUSY_WAIT_FACTOR * osm.BACKOFF_BASE], sl)
busy429 = osm.FetchError("الخادم مشغول (429)", True)
busy429.status = 429
f429, _ = always(busy429)
err, sl, rs = attempts(f429)
check("HTTP 429 is treated as busy", sl == [0.0, 0.0, 0.0, osm.BUSY_WAIT_FACTOR * osm.BACKOFF_BASE] and "429" in err, (sl, err))
f_dead, _ = always(osm.FetchError("تعذّر الاتصال بالشبكة", True))
err, sl, rs = attempts(f_dead)
check("no network: normal back-off, server named", sl == [min(2 ** i * osm.BACKOFF_BASE, 15) for i in range(4)] and "—" in err, (sl, err))
f_hard, seen_h = always(osm.FetchError("الوصول مرفوض (403)", False))
err, sl, rs = attempts(f_hard)
check("non-retriable error stops at once", len(seen_h) == 1 and not sl, (seen_h, sl))
check("describe_body flattens html", osm.describe_body(b"<h1>Hi</h1>\n  <p>there   you</p>") == "Hi there you")

# one source failing does not throw the others away; OSM goes first
extract.PROBE_MIN_TILES = 10 ** 6


def osm_down(u, b):
    raise osm.FetchError("timeout", True)


def prun(sources, fetcher, dl=None):
    ev = []
    req = extract.Request(aoi2, dict(base_cfg), sources, "جزئي", tempfile.mkdtemp())
    r = extract.run_extraction(req, fetcher, ev.append, download=dl or downloader, sleep=lambda s: None)
    j = JobState("x")
    j.status = "running"
    for e in ev:
        j.apply(e)
    return r, j, ev


r_part, j_part, ev_part = prun(["osm", "microsoft"], osm_down)
check("partial: result from the surviving source", r_part.total == r_ms.total and {b.source for b in r_part.buildings} == {"microsoft"}, r_part.total)
check("partial: failed source recorded", r_part.failed_sources == ("osm",) and j_part.sources["osm"].state == "failed" and j_part.sources["microsoft"].state == "done", (r_part.failed_sources, {k: v.state for k, v in j_part.sources.items()}))
logs_part = [(e[1], e[2]) for e in ev_part if e[0] == "log"]
check("partial: error and warning logged, note in summary", any(l == "error" and "OpenStreetMap" in t for l, t in logs_part) and any("سأتابع بالمصادر الأخرى" in t for _, t in logs_part) and any("تنبيه" in t for _, t in logs_part), logs_part[-6:])
order = [e[1] for e in ev_part if e[0] == "source" and e[3] == "running"]
check("OSM is processed before the big downloads", order[:2] == ["osm", "microsoft"], order)
try:
    prun(["osm", "microsoft"], osm_down, dl=fo.make_downloader({}, microsoft.README_URL, fail=lambda u: True))
    check("all sources failing raises", False)
except extract.ExtractionError as exc:
    check("all sources failing raises, with every reason", "أي مصدر" in str(exc) and "OpenStreetMap" in str(exc) and "Microsoft" in str(exc), str(exc))
r_ok, j_ok, _ = prun(["osm", "microsoft"], fake_overpass)
check("no failures: nothing flagged", r_ok.failed_sources == () and all(s.state == "done" for s in j_ok.sources.values()))


# =========================================================================== map tiles (satellite background)
from geobuildings_explorer.core import tiles as tm  # noqa: E402

check("merc: origin", abs(tm.merc_x(0)) < 1e-9 and abs(tm.merc_y(0)) < 1e-9)
check("merc: world edge", abs(tm.merc_x(180) - tm.HALF) < 1e-6 and abs(tm.merc_y(tm.MAX_LAT) - tm.HALF) < 1)
check("tile_of: standard values", tm.tile_of(0.0001, 0.0001, 1) == (1, 0) and tm.tile_of(-0.0001, -0.0001, 1) == (0, 1) and tm.tile_of(-179.99, 84, 0) == (0, 0))
import math as _m  # noqa: E402
_n12 = 2 ** 12
check("tile_of: matches the slippy-map formula (Cairo, z12)",
      tm.tile_of(31.2357, 30.0444, 12) == (int((31.2357 + 180) / 360 * _n12), int((1 - _m.asinh(_m.tan(_m.radians(30.0444))) / _m.pi) / 2 * _n12)) == (2403, 1689),
      tm.tile_of(31.2357, 30.0444, 12))
_bad = [(lo, la, z) for z in (3, 9, 14, 19) for lo in (-179.9, -31.7, 0.0, 31.2, 179.9) for la in (-80.0, -30.0, 0.0, 30.04, 80.0)
        if tm.tile_of(lo, la, z) != (int((lo + 180) / 360 * 2 ** z), int((1 - _m.asinh(_m.tan(_m.radians(la))) / _m.pi) / 2 * 2 ** z))]
check("tile_of: 100 points x zooms agree with the slippy-map formula", not _bad, _bad[:3])
tz = 15
tx, ty = tm.tile_of(31.0, 30.45, tz)
ox, oy = tm.tile_origin(tz, tx, ty)
check("tile_origin contains the point", ox <= tm.merc_x(31.0) < ox + tm.tile_size(tz) and oy - tm.tile_size(tz) < tm.merc_y(30.45) <= oy)
check("tiles_in_view: one tile when inside", tm.tiles_in_view(tz, ox + 10, oy - tm.tile_size(tz) + 10, ox + 20, oy - 10) == [(tx, ty)])
check("tiles_in_view: 2x2 across a corner", sorted(tm.tiles_in_view(tz, ox - 5, oy - 5, ox + 5, oy + 5)) == sorted([(tx - 1, ty - 1), (tx, ty - 1), (tx - 1, ty), (tx, ty)]), tm.tiles_in_view(tz, ox - 5, oy - 5, ox + 5, oy + 5))
check("tiles_in_view: clamped to the world", all(0 <= a < 4 and 0 <= b < 4 for a, b in tm.tiles_in_view(2, -3e7, -3e7, 3e7, 3e7)) and len(tm.tiles_in_view(2, -3e7, -3e7, 3e7, 3e7)) == 16)
check("choose_zoom: 1 px per 38 m -> z12ish", tm.choose_zoom(1 / 38.2) == 12 and tm.choose_zoom(1 / 38.2, 2.0) == 13 and tm.choose_zoom(10, 1.0) == 19 and tm.choose_zoom(1e-9) == 2)
check("ancestors", list(tm.ancestors(15, 20001, 13003, 2)) == [(14, 10000, 6501, 1), (13, 5000, 3250, 2)] and list(tm.ancestors(1, 1, 1, 3)) == [(0, 0, 0, 1)], list(tm.ancestors(15, 20001, 13003, 2)))
check("fill_url", tm.fill_url("https://h/{z}/{y}/{x}", 5, 7, 9) == "https://h/5/9/7")


# =========================================================================== demo-map number generator
from geobuildings_explorer.core.prng import Sequence  # noqa: E402

_s1, _s2, _s3 = Sequence(7), Sequence(7), Sequence(8)
_v1, _v2, _v3 = [_s1.random() for _ in range(200)], [_s2.random() for _ in range(200)], [_s3.random() for _ in range(200)]
check("prng: same seed, same numbers", _v1 == _v2)
check("prng: another seed, other numbers", _v1 != _v3)
check("prng: always in [0, 1)", all(0.0 <= v < 1.0 for v in _v1 + _v3))
_g = Sequence(3)
_big = [_g.random() for _ in range(20000)]
check("prng: roughly uniform (mean 0.5, every tenth used)", abs(sum(_big) / len(_big) - 0.5) < 0.01 and all(sum(1 for v in _big if int(v * 10) == k) > 1700 for k in range(10)))
check("prng: tiny and negative seeds work", 0 <= Sequence(0).random() < 1 and 0 <= Sequence(-5).random() < 1)

# cache file names are stable and distinct per request
from geobuildings_explorer.core import microsoft as _ms  # noqa: E402
_fc = _ms.FileCache("/x", 7, "ms")
check("cache names: stable, distinct, hex", _fc.path_for("http://a/1") == _fc.path_for("http://a/1") != _fc.path_for("http://a/2")
      and len(os.path.basename(_fc.path_for("http://a/1"))) == len("ms_") + 20)

# ---- Overture Maps buildings (pure part: release choice, WKB, attributes, and the pipeline with a fake reader)
import struct  # noqa: E402
from geobuildings_explorer.core import overture, merge, data as _data  # noqa: E402


def _wkb_poly(rings, order="<", kind=3, dims=2):
    b = struct.pack(order + "BI", 1 if order == "<" else 0, kind) + struct.pack(order + "I", len(rings))
    for r in rings:
        b += struct.pack(order + "I", len(r)) + b"".join(struct.pack(order + "%dd" % dims, *p) for p in r)
    return b


def _ov_square(x, y, d=0.0002):
    return [(x, y), (x + d, y), (x + d, y + d), (x, y + d), (x, y)]


check("overture wkb: polygon with a hole, rings opened", overture.parse_wkb(_wkb_poly([[(0, 0), (4, 0), (4, 4), (0, 4), (0, 0)], [(1, 1), (2, 1), (2, 2), (1, 2), (1, 1)]]))
      == [[[(0.0, 0.0), (4.0, 0.0), (4.0, 4.0), (0.0, 4.0)], [(1.0, 1.0), (2.0, 1.0), (2.0, 2.0), (1.0, 2.0)]]])
_mp = struct.pack(">BII", 0, 1006, 2) + _wkb_poly([[(0, 0, 5), (1, 0, 5), (1, 1, 5), (0, 0, 5)]], ">", 1003, 3) + _wkb_poly([[(5, 5, 0), (6, 5, 0), (6, 6, 0), (5, 5, 0)]], ">", 1003, 3)
check("overture wkb: big-endian ISO Z multipolygon, z dropped", overture.parse_wkb(_mp) == [[[(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]], [[(5.0, 5.0), (6.0, 5.0), (6.0, 6.0)]]])
check("overture wkb: a point, garbage, None and a truncated polygon give nothing",
      overture.parse_wkb(struct.pack("<BIdd", 1, 1, 1.0, 2.0)) == [] and overture.parse_wkb(b"garbage") == [] and overture.parse_wkb(None) == []
      and overture.parse_wkb(_wkb_poly([[(0, 0), (1, 0), (1, 1), (0, 0)]])[:20]) == [])
check("overture release: the newest folder wins, betas and files are ignored",
      overture.newest_release(["2026-11-19.0/", "2026-12-16.0/", "2026-12-16.1/", "2027-01-01-beta.0/", "index.html"]) == "2026-12-16.1"
      and overture.newest_release(["2026-02-01.0", "2026-10-01.0", "2025-12-31.3"]) == "2026-10-01.0" and overture.newest_release([]) is None and overture.newest_release(None) is None)
check("overture dataset path", overture.dataset_path("2026-12-16.0") == "PARQUET:/vsis3/overturemaps-us-west-2/release/2026-12-16.0/theme=buildings/type=building/")
check("overture types: class first, then subtype, else unclassified",
      [overture.building_tag(c, t) for c, t in (("mosque", None), ("dwelling_house", None), ("garage", "outbuilding"), (None, "education"), ("weird", "civic"), (None, None), ("retail", None))]
      == ["religious", "residential", "yes", "school", "government", "yes", "commercial"])
check("overture confidence from sources", overture.confidence_from('[{"confidence":null},{"confidence":0.8}]') == 0.8 and overture.confidence_from(None) is None
      and overture.confidence_from("not json") is None and overture.confidence_from('[{"confidence":1.7}]') is None and overture.confidence_from('[{"dataset":"OSM"}]') is None)
_row = {"id": "08b-1", "wkb": _wkb_poly([_ov_square(31.0, 30.0)]), "class": "mosque", "subtype": "religious", "height": 12.5, "num_floors": 3,
        "sources": '[{"dataset":"x","confidence":0.9}]', "underground": False}
_rb = overture.to_raw(_row)
check("overture row -> RawBuilding", _rb.id == "08b-1" and _rb.source == "overture" and _rb.type_ar == "ديني" and _rb.height_m == 12.5 and _rb.levels == 3 and _rb.conf == 0.9
      and len(_rb.polygons) == 1)
check("overture rows that are not footprints are skipped",
      overture.to_raw(dict(_row, underground=True)) is None and overture.to_raw(dict(_row, wkb=b"")) is None and overture.to_raw(dict(_row, id=None)) is None
      and overture.to_raw(dict(_row, height=-3, num_floors=0)).height_m is None and overture.to_raw(dict(_row, height=float("nan"))).height_m is None
      and overture.to_raw(dict(_row, num_floors=0)).levels is None)
check("overture rows: a generator of RawBuilding", [r.id for r in overture.raw_buildings([_row, dict(_row, underground=True), dict(_row, id="b")])] == ["08b-1", "b"])


class FakeOverture:
    """Stands in for qgis_bridge.overture.OvertureReader: yields prepared rows, records how it was called and whether it was closed."""

    def __init__(self, rows, error=None, after=0):
        self.rows, self.error, self.after, self.calls, self.closed = rows, error, after, [], False

    def read(self, bbox, log, cancelled):
        self.calls.append(bbox)
        log("info", "Overture: reading release 2026-12-16.0.")
        try:
            for n, row in enumerate(self.rows):
                if self.error and n >= self.after:
                    raise self.error
                if cancelled():
                    return
                yield row
            if self.error and self.after >= len(self.rows):
                raise self.error
        finally:
            self.closed = True


def _ov_rows(n, x0=31.01, y0=30.44, extra=None):
    rows = []
    for i in range(n):
        rows.append({"id": "g%03d" % i, "wkb": _wkb_poly([_ov_square(x0 + (i % 20) * 0.0007, y0 + (i // 20) * 0.0007)]), "class": "residential" if i % 2 else None,
                     "subtype": None, "height": 6.0 if i % 3 == 0 else None, "num_floors": 2 if i % 4 == 0 else None,
                     "sources": '[{"confidence":0.9}]' if i % 5 == 0 else None, "underground": i == 7})
    return rows + (extra or [])


_ov_aoi = Aoi.from_bbox(31.00, 30.43, 31.08, 30.50, "preset", "اختبار")
_ov_cfg = {"min_area": 15, "max_area": 10000, "simplify": True, "tolerance": 0.5, "use_cache": False, "min_conf": 0}
_ov_outside = {"id": "far", "wkb": _wkb_poly([_ov_square(40.0, 20.0)]), "class": None, "subtype": None, "height": None, "num_floors": None, "sources": None, "underground": False}
_ov_tiny = {"id": "tiny", "wkb": _wkb_poly([_ov_square(31.02, 30.46, 0.000005)]), "class": None, "subtype": None, "height": None, "num_floors": None, "sources": None, "underground": False}
_fake = FakeOverture(_ov_rows(60, extra=[_ov_outside, _ov_tiny]))
_ev = []
_r = extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["overture"], "اختبار", tempfile.mkdtemp()), None, _ev.append, overture_reader=_fake)
check("overture pipeline: the area's buildings, ids prefixed, the underground one skipped", _r.total == 59 and all(b.id.startswith("OV-g") for b in _r.buildings)
      and {b.source for b in _r.buildings} == {"overture"}, (_r.total, _r.outside, _r.too_small))
check("overture pipeline: outside and tiny footprints counted, not kept", _r.outside == 1 and _r.too_small == 1 and _r.raw_count == 61, (_r.raw_count, _r.outside, _r.too_small))
check("overture pipeline: heights, floors and types", any(b.height_m == 6.0 for b in _r.buildings) and any(b.levels == 2 for b in _r.buildings)
      and {"سكني", "غير مصنّف"} <= {b.type_ar for b in _r.buildings})
check("overture pipeline: the reader got the area's bbox and was closed", _fake.calls == [_ov_aoi.bbox] and _fake.closed, _fake.calls)
_j = JobState("x")
_j.status = "running"
for _e in _ev:
    _j.apply(_e)
check("overture pipeline: job state shows the Overture row done with its count", list(_j.sources) == ["overture"] and _j.sources["overture"].state == "done"
      and _j.sources["overture"].total == _r.total and _j.sources["overture"].english == "Overture Maps Buildings", list(_j.sources))
check("overture pipeline: log has the release line and the finished line", any("2026-12-16.0" in e[2] for e in _ev if e[0] == "log")
      and any(e[2].startswith("Overture: اكتمل استخراج") for e in _ev if e[0] == "log"))
check("overture pipeline: all steps done", all(s.state == "done" for s in _j.steps), [s.state for s in _j.steps])
_strict = extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg, min_conf=0.95), ["overture"], "x", tempfile.mkdtemp()), None, lambda e: None, overture_reader=FakeOverture(_ov_rows(60)))
check("overture pipeline: the confidence limit drops the scored footprints below it and keeps the unscored ones", _strict.total == 59 - 12, _strict.total)
_weak = extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg, min_conf=0.95), ["overture"], "x", tempfile.mkdtemp()), None, lambda e: None,
                               overture_reader=FakeOverture([dict(r, sources='[{"confidence":0.6}]') for r in _ov_rows(10)]))
check("overture pipeline: every footprint below the limit is dropped", _weak.total == 0 and not _weak.buildings, _weak.total)

# cancellation reaches the reader and closes it
_c = FakeOverture(_ov_rows(60))
_seen = []
try:
    extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["overture"], "x", tempfile.mkdtemp()), None, lambda e: _seen.append(e),
                           cancelled=lambda: any(e[0] == "log" and "release" in e[2] for e in _seen), overture_reader=_c)
    check("overture pipeline: cancel", False)
except osm.Cancelled:
    check("overture pipeline: cancel raises Cancelled and the reader is closed", _c.closed)

# nothing there
_empty_ev = []
_empty = extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["overture"], "x", tempfile.mkdtemp()), None, _empty_ev.append, overture_reader=FakeOverture([]))
check("overture pipeline: an empty area is a warning, not an error", _empty.total == 0 and any(e[1] == "warning" and "لا توجد مبانٍ" in e[2] for e in _empty_ev if e[0] == "log"))

# the reader cannot work here
for _err, _label, _word in ((overture.Unavailable("لا مشغّل Parquet هنا"), "unavailable", "لا مشغّل Parquet هنا"), (overture.ReadError("HTTP 500 from S3"), "read error", "HTTP 500 from S3")):
    try:
        extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["overture"], "x", tempfile.mkdtemp()), None, lambda e: None, overture_reader=FakeOverture(_ov_rows(30), error=_err, after=5))
        check("overture pipeline: %s stops a single-source job" % _label, False)
    except extract.ExtractionError as exc:
        check("overture pipeline: %s stops a single-source job with the reason" % _label, _word in str(exc), str(exc))
try:
    extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["overture"], "x", tempfile.mkdtemp()), None, lambda e: None)
    check("overture pipeline: no reader is an error", False)
except extract.ExtractionError as exc:
    check("overture pipeline: no reader is a clear error", "Overture" in str(exc))
_old_max = overture.MAX_BUILDINGS
overture.MAX_BUILDINGS = 10
try:
    extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["overture"], "x", tempfile.mkdtemp()), None, lambda e: None, overture_reader=FakeOverture(_ov_rows(40)))
    check("overture pipeline: too many buildings is refused", False)
except extract.ExtractionError as exc:
    check("overture pipeline: too many buildings is refused with both numbers", "10" in str(exc) and "أكثر من" in str(exc), str(exc))
overture.MAX_BUILDINGS = _old_max

# with two sources the job survives Overture failing, and says so
_two_ev = []
_two = extract.run_extraction(extract.Request(_ov_aoi, dict(_ov_cfg), ["osm", "overture"], "x", tempfile.mkdtemp()), fake_overpass, _two_ev.append,
                              overture_reader=FakeOverture([], error=overture.Unavailable("no parquet"), after=0), sleep=lambda s: None)
check("overture pipeline: osm + failing Overture keeps the OSM buildings", _two.total > 500 and _two.failed_sources == ("overture",) and any("no parquet" in e[2] for e in _two_ev if e[0] == "log"),
      (_two.total, _two.failed_sources))

# merging with OpenStreetMap: OSM wins, Overture's copy goes, the height is inherited
_dup = Aoi.from_bbox(31.00, 30.43, 31.02, 30.45, "preset", "x")
_osm_doc = json.dumps({"elements": [{"type": "way", "id": 1, "tags": {"building": "house"}, "geometry": sq(31.005, 30.435, 0.0002)}]}).encode()
_ov_dup = [{"id": "dupe", "wkb": _wkb_poly([_ov_square(31.005, 30.435, 0.0002)]), "class": None, "subtype": None, "height": 9.0, "num_floors": None, "sources": None, "underground": False},
           {"id": "unique", "wkb": _wkb_poly([_ov_square(31.012, 30.442, 0.0002)]), "class": None, "subtype": None, "height": None, "num_floors": None, "sources": None, "underground": False}]
_mr = extract.run_extraction(extract.Request(_dup, dict(_ov_cfg, merge_index=0), ["osm", "overture"], "x", tempfile.mkdtemp()), lambda u, b: _osm_doc, lambda e: None,
                             overture_reader=FakeOverture(_ov_dup), sleep=lambda s: None)
_by = {b.id: b for b in _mr.buildings}
check("overture merge: the duplicate of an OSM building is dropped, the unique one stays", set(_by) == {"OSM-w1", "OV-unique"} and _mr.duplicates >= 1, set(_by))
check("overture merge: the OSM building inherits Overture's height", _by["OSM-w1"].height_m == 9.0, _by["OSM-w1"].height_m)
check("overture merge: priority lists hold every source", all(set(v) == {"osm", "microsoft", "google", "overture"} for v in merge.PRIORITY.values() if v))
check("overture: source tables know it", "overture" in extract.IMPLEMENTED and "overture" in _data.AVAILABLE_SOURCES and any(x.kind == "overture" for x in _data.SOURCES)
      and extract.NAMES["overture"] == "Overture Maps Buildings" and extract.ID_PREFIX["overture"] == "OV-")
check("overture: it is not part of the demo numbers", [x.kind for x in _data.SOURCES if x.in_sample] == ["microsoft", "google", "osm"]
      and sum(x.count for x in _data.SOURCES if x.in_sample) == _data.RAW_BUILDINGS)

# ---- Overture's file catalogue (STAC): which Parquet files hold an area
_REL = "2026-12-16.0"
_KEY = "release/%s/theme=buildings/type=building/part-00299-abc-c000.zstd.parquet" % _REL
_WANT = "/vsis3/overturemaps-us-west-2/" + _KEY
check("stac: collection URL", overture.stac_collection_url(_REL) == "https://stac.overturemaps.org/2026-12-16.0/buildings/building/collection.json"
      and overture.stac_collection_url(_REL, "http://x/stac/") == "http://x/stac/2026-12-16.0/buildings/building/collection.json")
_base = overture.stac_collection_url(_REL)
check("stac: item links are resolved against the collection, other links ignored",
      overture.item_urls(json.dumps({"links": [{"rel": "root", "href": "../../../catalog.json"}, {"rel": "item", "href": "./00000/00000.json"},
                                              {"rel": "item", "href": "./00001/00001.json"}, {"rel": "item"}, "junk"]}), _base)
      == ["https://stac.overturemaps.org/2026-12-16.0/buildings/building/00000/00000.json", "https://stac.overturemaps.org/2026-12-16.0/buildings/building/00001/00001.json"])
check("stac: a collection without links gives no items", overture.item_urls("{}", _base) == [] and overture.item_urls("[]", _base) == [])
_hosts = ("https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/" + _KEY, "https://overturemaps-us-west-2.s3.amazonaws.com/" + _KEY,
          "https://s3.us-west-2.amazonaws.com/overturemaps-us-west-2/" + _KEY, "s3://overturemaps-us-west-2/" + _KEY,
          "https://overturemaps-us-west-2.s3.us-west-2.amazonaws.com/" + _KEY.replace("=", "%3D"))
check("stac: every spelling of the S3 address gives the same GDAL name", all(overture.file_path_from_href(h, _REL) == _WANT for h in _hosts),
      [overture.file_path_from_href(h, _REL) for h in _hosts])
_bad = ("https://evil.example.com/" + _KEY, "s3://other-bucket/" + _KEY, "https://overturemaps-us-west-2.s3.amazonaws.com.evil.com/" + _KEY,
        "s3://overturemaps-us-west-2/release/2026-11-19.0/theme=buildings/type=building/x.parquet",
        "s3://overturemaps-us-west-2/release/%s/theme=places/type=place/x.parquet" % _REL, "s3://overturemaps-us-west-2/" + _KEY.replace("part", "../part"),
        "s3://overturemaps-us-west-2/" + _KEY[:-8] + ".csv", "s3://overturemaps-us-west-2/" + _KEY.replace("type=building/", "type=building/sub/"), "", None)
check("stac: anything that is not a buildings file of this release is refused", not any(overture.file_path_from_href(h, _REL) for h in _bad),
      [h for h in _bad if overture.file_path_from_href(h, _REL)])
_item = {"type": "Feature", "id": "00299", "bbox": [77.6832, 17.9218, 80.2285, 20.1685], "properties": {},
         "assets": {"aws": {"href": _hosts[0], "alternate": {"s3": {"href": _hosts[3]}}}, "azure": {"href": "https://overturemapswestus2.blob.core.windows.net/" + _KEY}}}
check("stac: an item gives its box and its file", overture.parse_item(json.dumps(_item), _REL) == ((77.6832, 17.9218, 80.2285, 20.1685), _WANT))
_item3d = dict(_item, bbox=[1, 2, 3, 4, 5, 6])
check("stac: a six-value box (min x, y, z, max x, y, z) is read as west, south, east, north", overture.parse_item(json.dumps(_item3d), _REL)[0] == (1.0, 2.0, 4.0, 5.0),
      overture.parse_item(json.dumps(_item3d), _REL)[0])
for _name, _broken in (("no box", {k: v for k, v in _item.items() if k != "bbox"}), ("short box", dict(_item, bbox=[1, 2, 3])), ("text box", dict(_item, bbox=["a", "b", "c", "d"])),
                       ("no assets", dict(_item, assets={})), ("foreign file", dict(_item, assets={"aws": {"href": "https://evil.example.com/" + _KEY}})), ("not an object", [1])):
    try:
        overture.parse_item(json.dumps(_broken), _REL)
        check("stac: a broken item is refused (%s)" % _name, False)
    except ValueError:
        check("stac: a broken item is refused (%s)" % _name, True)
check("stac: boxes that touch or overlap are kept, far ones are not",
      overture.intersects((0, 0, 10, 10), (5, 5, 6, 6)) and overture.intersects((0, 0, 10, 10), (10, 0, 11, 1)) and overture.intersects((0, 0, 10, 10), (-5, -5, 0, 0))
      and not overture.intersects((0, 0, 10, 10), (10.1, 0, 11, 1)) and not overture.intersects((0, 0, 10, 10), (0, 20, 1, 21)))

# ---- interface languages: the English catalogue covers every Arabic text of the code
import ast, re  # noqa: E402
from geobuildings_explorer.core import data as _data, i18n, terms as _terms  # noqa: E402
from geobuildings_explorer.core.i18n_en import EN_TEXT  # noqa: E402

_AR = re.compile(r"[\u0600-\u06FF]")
_PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "geobuildings_explorer")
_DATA_ONLY = {"العربية", "٠١٢٣٤٥٦٧٨٩", "۰۱۲۳۴۵۶۷۸۹", "٫", "،"}     # a language's own name and digit/separator tables
_used = set()
for _root, _, _files in os.walk(_PKG):
    for _fn in _files:
        if not _fn.endswith(".py") or _fn in ("i18n.py", "i18n_en.py"):
            continue
        _tree = ast.parse(open(os.path.join(_root, _fn), encoding="utf-8").read())
        _docs = {id(n.body[0].value) for n in ast.walk(_tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                 and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
        for _n in ast.walk(_tree):
            if isinstance(_n, ast.Constant) and isinstance(_n.value, str) and _AR.search(_n.value) and id(_n) not in _docs:
                _used.add(_n.value)
_untranslated = sorted(_used - set(EN_TEXT) - _DATA_ONLY)
check("english: every Arabic text in the code has a translation", not _untranslated, _untranslated[:5])
_stale = sorted(set(EN_TEXT) - _used)
check("english: no translation without a user in the code", not _stale, _stale[:5])
_PH = re.compile(r"%(?:\.\d+)?[sdf%]|\{:,\}|<a[^>]*>|</a>|<span[^>]*>|</span>")
_bad_ph = [k for k, v in EN_TEXT.items() if _PH.findall(k) != _PH.findall(v)]
check("english: placeholders match the Arabic text, in order", not _bad_ph, _bad_ph[:3])
check("english: translations hold no Arabic letters", not [k for k, v in EN_TEXT.items() if _AR.search(v)])
check("english: no empty translation", all(v.strip() or k.strip() == "" for k, v in EN_TEXT.items()))
_formats_ok = True
for _k, _v in EN_TEXT.items():
    if "%" in _k and "%%" not in _k and "<a" not in _k:
        try:
            _v % tuple(1 if t.endswith("d") else 1.5 if t.endswith("f") else "x" for t in _PH.findall(_k) if t != "%%")
        except (TypeError, ValueError):
            _formats_ok = False
            print("bad format:", _k, _v)
check("english: every translation formats with its Arabic arguments", _formats_ok)

check("i18n: Arabic is the default", i18n.language() == "ar" and i18n.is_rtl() and i18n.tr("حفظ النتائج") == "حفظ النتائج")
i18n.set_language("en")
check("i18n: english lookup, unknown text and idempotence", i18n.tr("حفظ النتائج") == "Saving the results" and i18n.tr("نص غير موجود") == "نص غير موجود"
      and i18n.tr(i18n.tr("حفظ النتائج")) == "Saving the results" and not i18n.is_rtl() and i18n.tr("") == "")
check("i18n: terms follow the language", _terms.JOB_DONE % "5" == "Extraction finished: 5 buildings." and _terms.VERSION_TEXT == "Version " + _terms.VERSION
      and _terms.APP_NAME == "GeoBuildings Explorer")
check("i18n: data tables follow the language", _data.PRESETS[0].name == "Damanhour City" and _data.SOURCES[0].highlights[0] == "Consistent global coverage"
      and _data.SOURCES[1].license == "CC BY 4.0 and ODbL 1.0" and _data.SOURCES[0].english == "Microsoft Global Building Footprints")
_st = JobState("x")
check("i18n: job texts follow the language", _st.status_text == "Ready" and _st.sources["osm"].status_text in ("Waiting", "Downloading", "Completed")
      if hasattr(_st, "sources") and "osm" in _st.sources else _st.status_text == "Ready")
_e_aoi = Aoi.from_bbox(0, 0, 0.0001, 0.0001, "rectangle")
from geobuildings_explorer.core.aoi import CustomArea  # noqa: E402
check("i18n: area names follow the language", CustomArea(_e_aoi).region == "Drawn as a rectangle on the map" and CustomArea(_e_aoi).name == "Custom area")
i18n.set_language("ar")
check("i18n: back to Arabic", _data.PRESETS[0].name == "مدينة دمنهور" and CustomArea(_e_aoi).name == "منطقة مخصصة" and _terms.VERSION_TEXT.startswith("الإصدار"))
try:
    i18n.set_language("fr")
    check("i18n: unknown language refused", False)
except ValueError:
    check("i18n: unknown language refused", i18n.language() == "ar")

print("unit_core: %d passed, %d failed" % (PASS, FAIL))
sys.exit(1 if FAIL else 0)
