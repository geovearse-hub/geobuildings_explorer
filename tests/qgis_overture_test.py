"""Overture Maps buildings on real headless QGIS: GDAL's Parquet driver reading a local fake of the public S3 bucket.

Usage: python tests/qgis_overture_test.py OUT_DIR [FIXTURE_DIR]

The fixture (tests/overture_fixture.py) needs `pyarrow` and `shapely`; when they are not importable here, generate it elsewhere
and pass its folder as FIXTURE_DIR (or set GB_OVERTURE_FIXTURE). Nothing leaves 127.0.0.1.
"""
import os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis.core import QgsApplication, QgsProject
from qgis.PyQt.QtCore import QEventLoop, QTimer
from qgis_smoke import Iface  # noqa: E402  (stubs; also starts QgsApplication)
from fake_s3 import FakeS3  # noqa: E402
from osgeo import gdal  # noqa: E402

from geobuildings_explorer.core import extract, overture  # noqa: E402
from geobuildings_explorer.core.aoi import Aoi  # noqa: E402
from geobuildings_explorer.core.geom import ring_centroid  # noqa: E402
from geobuildings_explorer.core.session import DEFAULT_SETTINGS  # noqa: E402
from geobuildings_explorer.qgis_bridge import overture as bridge  # noqa: E402
import geobuildings_explorer as pkg  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_overture"
os.makedirs(OUT, exist_ok=True)
app = QgsApplication.instance()
results = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (extra,)))


def pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, timeout=90):
    end = time.time() + timeout
    while time.time() < end:
        pump(40)
        if cond():
            return True
    return False


# ---------------------------------------------------------------------------------------------- fixture
fixture = (sys.argv[2] if len(sys.argv) > 2 else os.environ.get("GB_OVERTURE_FIXTURE")) or ""
if not fixture:
    try:
        import overture_fixture
        fixture = tempfile.mkdtemp(prefix="gb_ov_")
        overture_fixture.build(fixture)
    except ImportError as exc:
        print("SKIP: no fixture (pyarrow/shapely missing: %s); pass FIXTURE_DIR" % exc)
        sys.exit(0)
LOCAL = os.path.join(fixture, overture.BUCKET, "release", "2026-12-16.0", "theme=buildings", "type=building")
tmp = tempfile.mkdtemp(prefix="gb_")
BBOX = (30.45, 31.02, 30.49, 31.05)                     # inside the "Damanhour" file
WHOLE = (30.43, 31.00, 30.52, 31.07)


def local_rows():
    """The fixture read straight from disk with no filter: the independent source of truth for what the bbox must give."""
    ds = gdal.OpenEx("PARQUET:" + LOCAL + "/", gdal.OF_VECTOR)
    lay = ds.GetLayer(0)
    out = []
    for f in lay:
        env = f.GetGeometryRef().GetEnvelope()          # minx, maxx, miny, maxy
        out.append((f.GetField("id"), env, bytes(f.GetGeometryRef().ExportToIsoWkb())))
    return out


def touches(env, b):
    return not (env[1] < b[0] or env[0] > b[2] or env[3] < b[1] or env[2] > b[3])


every = local_rows()
exp_touch = {i for i, env, _ in every if touches(env, BBOX)}
exp_inside = set()
for i, env, wkb in every:
    polys = overture.parse_wkb(wkb)
    cx, cy = ring_centroid(polys[0][0])
    if BBOX[0] <= cx <= BBOX[2] and BBOX[1] <= cy <= BBOX[3]:
        exp_inside.add(i)
check("fixture: 1330 buildings on disk, the bbox holds some but not all", len(every) == 1330 and 50 < len(exp_touch) < 300, (len(every), len(exp_touch)))

# ---------------------------------------------------------------------------------------------- the reader
check("this QGIS can read Overture (GDAL >= 3.10 with Parquet)", bridge.OvertureReader.available(), gdal.VersionInfo("RELEASE_NAME"))


def options(s3, **extra):
    o = {"AWS_S3_ENDPOINT": s3.endpoint, "AWS_HTTPS": "NO", "AWS_VIRTUAL_HOSTING": "FALSE", "GDAL_HTTP_MAX_RETRY": "0"}
    o.update(extra)
    return o


def mk(s3, release="", **extra):
    """A reader for the fake bucket, with its own local copy of Overture's file catalogue (never the real one)."""
    return bridge.OvertureReader(options(s3), release=release, proxy=lambda: {}, stac_root=extra.pop("stac_root", s3.stac), **extra)


def read_all(reader, bbox=BBOX, cancelled=lambda: False):
    logs = []
    rows = list(reader.read(bbox, lambda lvl, txt: logs.append((lvl, txt)), cancelled))
    return rows, logs


with FakeS3(fixture) as s3:
    reader = mk(s3)
    rows, logs = read_all(reader)
    got = {r["id"] for r in rows}
    check("reader: exactly the buildings touching the bbox", got == exp_touch, (len(got), len(exp_touch)))
    check("reader: the newest release was chosen and logged", any("2026-12-16.0" in t for _, t in logs), logs)
    paths = [p for _, p, _ in s3.requests]
    check("reader: the older release was never read", not any("2026-11-19.0/theme" in p for p in paths), [p for p in paths if "2026-11-19" in p][:3])
    check("reader: only GET/HEAD to the fake bucket", all(m in ("GET", "HEAD") for m, _, _ in s3.requests) and paths, s3.requests[:3])
    row = next(r for r in rows if r["id"].endswith("%012d" % 0)) if any(r["id"].endswith("%012d" % 0) for r in rows) else rows[0]
    check("row: keys", set(row) == {"id", "wkb", "class", "subtype", "height", "num_floors", "sources", "underground"}, sorted(row))
    check("row: geometry parses to polygons", all(overture.parse_wkb(r["wkb"]) for r in rows[:50]))
    check("rows: some carry class, height, floors and ML confidence",
          any(r["class"] == "mosque" for r in rows) and any(r["height"] for r in rows) and any(r["num_floors"] for r in rows)
          and any(overture.confidence_from(r["sources"]) is not None for r in rows),
          (sorted({r["class"] for r in rows}, key=str)[:5]))
    check("rows: nulls come back as None", any(r["class"] is None for r in rows) and any(r["height"] is None for r in rows))
    check("rows: nothing marked underground", not any(r["underground"] for r in rows))
    check("GDAL options are put back after a read", gdal.GetConfigOption("GDAL_HTTP_MAX_RETRY") is None and gdal.GetConfigOption("GDAL_HTTP_TIMEOUT") is None
          and gdal.GetPathSpecificOption(bridge.AWS_SCOPE, "AWS_NO_SIGN_REQUEST") is None and gdal.GetPathSpecificOption(bridge.AWS_SCOPE, "AWS_S3_ENDPOINT") is None)

    whole, _ = read_all(reader, WHOLE)
    check("reader: the whole file area gives the file's 620 buildings and no others", len(whole) == 620, len(whole))
    far, _ = read_all(reader, (-10.0, 30.0, -9.9, 30.1))
    check("reader: an area with no buildings gives no rows, not an error", far == [])

    seen = []
    cancelled_rows, _ = read_all(reader, WHOLE, cancelled=lambda: len(seen) > 0 or seen.append(1))
    check("reader: cancel stops early", len(cancelled_rows) < 620, len(cancelled_rows))

    pinned, plogs = read_all(mk(s3, "2026-11-19.0"), WHOLE)
    check("reader: a pinned release is honoured", len(pinned) == 50 and any("2026-11-19.0" in t for _, t in plogs), (len(pinned), plogs))

    # errors ---------------------------------------------------------------------------------------------
    try:
        read_all(mk(s3, "2020-01-01.0"))
        check("reader: a missing release is an error", False)
    except overture.ReadError as exc:
        check("reader: a missing release is a ReadError with GDAL's reason", str(exc), str(exc))
    class _Driver:
        @staticmethod
        def GetMetadataItem(key):
            return None

    class _NoDataset:
        @staticmethod
        def GetDriverByName(name):
            return _Driver()

    real_ogr = bridge.ogr
    bridge.ogr = _NoDataset
    try:
        read_all(mk(s3, "2020-01-01.0"))
        check("reader: a driver without Arrow Dataset support is named as the cause", False)
    except overture.Unavailable as exc:
        check("reader: a driver without Arrow Dataset support is named as the cause", "Arrow" in str(exc), str(exc))
    finally:
        bridge.ogr = real_ogr
    s3.fail(500, ".parquet")
    try:
        read_all(reader)
        check("reader: server errors surface", False)
    except overture.ReadError as exc:
        check("reader: server errors surface as ReadError", bool(str(exc)), str(exc))
    s3.fail(0)
    again, _ = read_all(reader)
    check("reader: works again once the server recovers", {r["id"] for r in again} == exp_touch)
    check("GDAL options are put back after a failed read", gdal.GetConfigOption("GDAL_HTTP_MAX_RETRY") is None
          and gdal.GetPathSpecificOption(bridge.AWS_SCOPE, "AWS_S3_ENDPOINT") is None)

    # the QGIS proxy is handed to GDAL -----------------------------------------------------------------------
    s3.requests.clear()
    proxied = bridge.OvertureReader({"AWS_S3_ENDPOINT": "s3.fake.invalid", "AWS_HTTPS": "NO", "AWS_VIRTUAL_HOSTING": "FALSE",
                                     "GDAL_HTTP_MAX_RETRY": "0"}, release="2026-12-16.0", proxy=lambda: {"GDAL_HTTP_PROXY": s3.endpoint}, stac_root="http://s3.fake.invalid/stac")
    prows, _ = read_all(proxied)
    check("proxy: the data arrives through the proxy address", len(s3.requests) > 0 and {r["id"] for r in prows} == exp_touch, (len(s3.requests), len(prows)))

    # which files are opened: the catalogue ---------------------------------------------------------------------
    import re
    import threading

    def idle():
        return not any(t.name.startswith("overture-") for t in threading.enumerate())

    def cold():                                            # forget the catalogue, here and in GDAL's own HTTP cache
        bridge._INDEX.clear()
        gdal.VSICurlClearCache()

    cold()
    s3.requests.clear()
    r1 = mk(s3)
    rows1, logs1 = read_all(r1)
    paths1 = [p for _, p, _ in s3.requests]
    check("catalogue: only the file that holds the area is opened", {r["id"] for r in rows1} == exp_touch and any("part-00000" in p for p in paths1)
          and not any("part-00001" in p or "part-00002" in p for p in paths1), [p for p in paths1 if "part-0000" in p][:4])
    check("catalogue: it was asked for the collection and every file item", any(p.endswith("collection.json") for p in paths1)
          and len({p for p in paths1 if p.startswith("stac/") and p.endswith(".json") and not p.endswith("collection.json")}) == 3, paths1[:6])
    check("catalogue: the log says which files will be read", any(re.search(r"\b1\b.*\b3\b", t) for _, t in logs1 if "Overture" in t), logs1)
    s3.requests.clear()
    again1, _ = read_all(r1)
    check("catalogue: the index is kept for the rest of the session", {r["id"] for r in again1} == exp_touch and not any(p.startswith("stac/") for _, p, _ in s3.requests),
          [p for _, p, _ in s3.requests if p.startswith("stac/")][:3])
    two = (29.9, 31.0, 30.5, 31.2)
    rows2, _ = read_all(mk(s3), two)
    exp2 = {i for i, env, _ in every if touches(env, two)}
    check("catalogue: an area over two files reads both", {r["id"] for r in rows2} == exp2 and len(exp2 - exp_touch) > 0, (len(rows2), len(exp2)))
    cold()
    rows3, logs3 = read_all(mk(s3, stac_root=s3.stac + "/nowhere"))
    check("catalogue down: the whole folder is read instead, with a warning, and the same buildings come back",
          {r["id"] for r in rows3} == exp_touch and any(lvl == "warning" for lvl, _ in logs3), logs3)

    # a host that stores its catalogue compressed: GDAL gets gzip bytes it did not ask for
    cold()
    s3.gzip_files(".json")
    s3.requests.clear()
    rows5, logs5 = read_all(mk(s3))
    check("catalogue stored gzip-compressed on the host: still read, only the right file opened",
          {r["id"] for r in rows5} == exp_touch and not any(lvl == "warning" for lvl, _ in logs5)
          and not any("part-00001" in p or "part-00002" in p for _, p, _ in s3.requests), logs5)
    s3.gzip_files("")
    cold()
    s3.fail(404, "00001.json")
    rows6, logs6 = read_all(mk(s3))
    warn = [t for lvl, t in logs6 if lvl == "warning"]
    check("a catalogue item that cannot be read: the warning names the file, the folder is read instead",
          {r["id"] for r in rows6} == exp_touch and len(warn) == 1 and "00001.json" in warn[0], warn)
    s3.fail(0)
    cold()

    # a slow link: Stop answers at once and the log says what is being waited for ----------------------------------
    def stopped_read(reader, seconds):
        t0, logs = time.monotonic(), []
        got = list(reader.read(BBOX, lambda lvl, txt: logs.append((lvl, txt)), lambda: time.monotonic() - t0 > seconds))
        return got, logs, time.monotonic() - t0

    cold()
    s3.slow(3.0, ".json")
    got, slogs, took = stopped_read(mk(s3, stac_root=s3.stac + "/", heartbeat=0.4), 1.2)
    check("stop works while the catalogue is slow: back in about a second, not when the server finally answers", got == [] and took < 2.2, took)
    check("a slow server gives waiting lines that name the step", sum(1 for lvl, t in slogs if lvl == "info" and ("فهرس" in t or "index" in t)) >= 1, slogs)
    s3.slow(0)
    check("the helper threads finish on their own after a stop", wait(idle, 30))
    check("GDAL options are put back after a stopped read", gdal.GetConfigOption("GDAL_HTTP_MAX_RETRY") is None and gdal.GetPathSpecificOption(bridge.AWS_SCOPE, "AWS_S3_ENDPOINT") is None)
    read_all(mk(s3))                                      # fills the index again
    s3.slow(3.0, ".parquet")
    got, slogs, took = stopped_read(mk(s3, heartbeat=0.4), 1.2)
    check("stop works while a data file is slow to answer", got == [] and took < 2.2, took)
    check("the waiting lines name the data step", any(lvl == "info" and ("المباني" in t or "buildings" in t) for lvl, t in slogs), slogs)
    s3.slow(0)
    check("helper threads finish after the second stop", wait(idle, 30))
    after, _ = read_all(mk(s3))
    check("a fresh read works after stopped ones", {r["id"] for r in after} == exp_touch, len(after))

# qgis_proxy_options reads QGIS' settings ----------------------------------------------------------------
from qgis.core import QgsNetworkAccessManager  # noqa: E402
from qgis.PyQt.QtNetwork import QNetworkProxy  # noqa: E402
http = getattr(QNetworkProxy, "HttpProxy", None) or QNetworkProxy.ProxyType.HttpProxy
nam = QgsNetworkAccessManager.instance()
before = nam.fallbackProxy()
nam.setFallbackProxyAndExcludes(QNetworkProxy(http, "proxy.example", 8080, "u", "p"), [], [])
check("qgis proxy -> GDAL options", bridge.qgis_proxy_options() == {"GDAL_HTTP_PROXY": "proxy.example:8080", "GDAL_HTTP_PROXYUSERPWD": "u:p"}, bridge.qgis_proxy_options())
nam.setFallbackProxyAndExcludes(QNetworkProxy(), [], [])
check("no QGIS proxy -> no options", bridge.qgis_proxy_options() == {}, bridge.qgis_proxy_options())
nam.setFallbackProxyAndExcludes(before, [], [])

# this QGIS cannot read Overture: plain messages, not a crash -----------------------------------------------
real_min = overture.MIN_GDAL
overture.MIN_GDAL = 99990000
try:
    bridge.OvertureReader.check()
    check("too-old GDAL is refused", False)
except overture.Unavailable as exc:
    check("too-old GDAL is refused with the version in the message", gdal.VersionInfo("RELEASE_NAME") in str(exc) and "3.10" in str(exc), str(exc))
overture.MIN_GDAL = real_min


class _NoParquet:
    @staticmethod
    def GetDriverByName(name):
        return None


bridge.ogr = _NoParquet
check("no Parquet driver: available() is False", bridge.OvertureReader.available() is False)
try:
    bridge.OvertureReader.check()
except overture.Unavailable as exc:
    check("no Parquet driver: the message names the driver", "Parquet" in str(exc), str(exc))
bridge.ogr = real_ogr

# ---------------------------------------------------------------------------------------------- the pipeline (core + reader)
with FakeS3(fixture) as s3:
    reader = mk(s3)
    aoi = Aoi.from_bbox(*BBOX, "coordinates")
    events = []
    req = extract.Request(aoi=aoi, settings=dict(DEFAULT_SETTINGS), sources=["overture"], area_name="x", cache_dir=tmp)
    res = extract.run_extraction(req, None, events.append, overture_reader=reader)
    ids = {b.id for b in res.buildings}
    check("pipeline: the buildings whose centre is inside the area", ids == {"OV-" + i for i in exp_inside}, (len(ids), len(exp_inside)))
    check("pipeline: every building is from Overture", {b.source for b in res.buildings} == {"overture"})
    types = {b.type_ar for b in res.buildings}
    check("pipeline: classes became Arabic types", {"ديني", "سكني", "غير مصنّف"} <= types, types)
    check("pipeline: heights and floors", any(b.height_m for b in res.buildings) and any(b.levels for b in res.buildings))
    conf = [b.confidence for b in res.buildings if b.confidence is not None]
    check("pipeline: machine-learning footprints carry their confidence", conf and all(0.5 <= c <= 0.9 for c in conf) and len(conf) < len(res.buildings), len(conf))
    logtxt = " | ".join(e[2] for e in events if e[0] == "log")
    check("pipeline: log names Overture, the release, and the count", "Overture" in logtxt and "2026-12-16.0" in logtxt and ("اكتمل استخراج %s مبنى" % format(len(res.buildings), ",")) in logtxt, logtxt[-300:])
    srcs = [e for e in events if e[0] == "source" and e[1] == "overture"]
    check("pipeline: the source row ends done with the count", srcs and srcs[-1][3] == "done" and srcs[-1][5] == len(res.buildings), srcs[-1:])

    strict = dict(DEFAULT_SETTINGS, min_conf=0.8)
    res2 = extract.run_extraction(extract.Request(aoi=aoi, settings=strict, sources=["overture"], area_name="x", cache_dir=tmp), None, lambda e: None, overture_reader=reader)
    check("pipeline: the confidence limit drops weak footprints and keeps the rest", 0 < len(res2.buildings) < len(res.buildings) and res2.low_conf if hasattr(res2, "low_conf") else 0 < len(res2.buildings) < len(res.buildings), (len(res2.buildings), len(res.buildings)))

    try:
        extract.run_extraction(extract.Request(aoi=aoi, settings=dict(DEFAULT_SETTINGS), sources=["overture"], area_name="x", cache_dir=tmp), None, lambda e: None, overture_reader=None)
        check("pipeline: no reader is an error", False)
    except extract.ExtractionError as exc:
        check("pipeline: no reader is a clear error", "Overture" in str(exc), str(exc))

    s3.fail(500, ".parquet")
    try:
        extract.run_extraction(extract.Request(aoi=aoi, settings=dict(DEFAULT_SETTINGS), sources=["overture"], area_name="x", cache_dir=tmp), None, lambda e: None, overture_reader=reader)
        check("pipeline: a failing server stops a single-source job", False)
    except extract.ExtractionError as exc:
        check("pipeline: a failing server stops a single-source job with a message", "Overture" in str(exc), str(exc))
    s3.fail(0)

    # merged with another source, the job survives Overture failing ----------------------------------------------
    class _Down:
        def read(self, bbox, log, cancelled):
            raise overture.Unavailable("no parquet here")
            yield
    osm_only_doc = {"elements": []}
    events = []
    res3 = extract.run_extraction(extract.Request(aoi=aoi, settings=dict(DEFAULT_SETTINGS), sources=["osm", "overture"], area_name="x", cache_dir=tmp),
                                  lambda url, body: __import__("json").dumps(osm_only_doc).encode(), events.append, overture_reader=_Down(), sleep=lambda s: None)
    check("pipeline: with two sources, an unavailable Overture is reported and the job goes on", res3.failed_sources == ("overture",) and any("no parquet here" in e[2] for e in events if e[0] == "log"), (res3.failed_sources,))

# ---------------------------------------------------------------------------------------------- inside the plugin window
from geobuildings_explorer.qgis_bridge import pipeline  # noqa: E402
pipeline.cache_folder = lambda: os.path.join(tmp, "cache")
with FakeS3(fixture) as s3:
    iface = Iface()
    plugin = pkg.classFactory(iface)
    plugin.initGui(); plugin.run()
    win, host, s = plugin.window, plugin.host, plugin.window.session
    win.resize(1400, 900); win.show(); pump(300)
    host.overture_reader = mk(s3)
    check("window: Overture is a source card, off at start", "overture" in s.enabled and s.enabled["overture"] is False and s.enabled["osm"], s.enabled)
    win.go("sources"); pump(200)
    win.pages["sources"].grab().save(os.path.join(OUT, "ov_sources.png"))
    check("window: four source cards", set(win.pages["sources"].cards) == {"microsoft", "google", "osm", "overture"})
    s.set_source("osm", False); s.set_source("overture", True)
    out_path = os.path.join(tmp, "out", "Overture.gpkg")
    s.set_setting("output_path", out_path); s.set_setting("layer_name", "Buildings"); s.set_setting("f_height", True)
    area = Aoi.from_bbox(*BBOX, "coordinates")
    s.set_custom_aoi(area); host.show_aoi(area, zoom=True); pump(100)
    win.start_extraction(); pump(150)
    check("window: running", s.job.running, (s.job.status, s.job.error))
    check("window: finished", wait(lambda: not s.job.running), s.job.status)
    pump(300)
    job = s.job
    check("window: done with results", job.status == "done" and job.result is not None and job.result.total == len(exp_inside), (job.status, job.error, job.result.total if job.result else None, len(exp_inside)))
    check("window: only the Overture row on the processing page", list(job.sources) == ["overture"] and job.sources["overture"].state == "done", list(job.sources))
    check("gpkg written", os.path.isfile(out_path))
    layer = [l for l in QgsProject.instance().mapLayers().values()][0]
    names = [f.name() for f in layer.fields() if f.name() != "fid"]
    check("gpkg fields include confidence and height", {"confidence", "height_m", "levels", "source"} <= set(names), names)
    feats = list(layer.getFeatures())
    check("gpkg: every row is Overture, ids start OV-", len(feats) == len(exp_inside) and all(f["source"] == "overture" and f["id"].startswith("OV-") for f in feats), len(feats))
    check("gpkg: the GERS-style id is kept whole", {f["id"] for f in feats} == {"OV-" + i for i in exp_inside})
    check("gpkg: Arabic types written", {"ديني", "سكني"} <= {f["type"] for f in feats}, {f["type"] for f in feats})
    st = s.stats()
    check("stats: contribution names Overture", st.by_source == [("overture", "Overture", len(exp_inside))], st.by_source)
    for key in ("dashboard", "processing", "statistics", "preview", "export"):
        win.go(key); pump(350)
        win.pages[key].grab().save(os.path.join(OUT, "ov_%s.png" % key))
    preview = win.pages["preview"]
    check("preview: Overture checkbox beside the other three", set(preview.src_checks) == {"microsoft", "google", "osm", "overture"})
    check("map draws Overture footprints", preview.map.footprints and {src for src, _ in preview.map.footprints} == {"overture"})
    # the same window in English ---------------------------------------------------------------------------------
    import re as _re
    win.set_language("en"); pump(400)
    check("english: the recent-jobs line names Overture", s.history_rows()[0][1].startswith("Overture source, "), s.history_rows()[0])
    win.go("sources"); pump(300)
    card = win.pages["sources"].cards["overture"]
    from qgis.PyQt.QtWidgets import QLabel
    texts = [w.text() for w in card.findChildren(QLabel)]
    check("english: the Overture card has English text and no Arabic", any("Merged from several sources" in t for t in texts) and not any(_re.search("[\u0600-\u06FF]", t) for t in texts), texts)
    win.pages["sources"].grab().save(os.path.join(OUT, "ov_sources_en.png"))
    win.go("statistics"); pump(300)
    win.pages["statistics"].grab().save(os.path.join(OUT, "ov_statistics_en.png"))
    win.go("preview"); pump(300)
    win.pages["preview"].grab().save(os.path.join(OUT, "ov_preview_en.png"))
    plugin.unload()

print("\noverture suite: %d passed, %d failed" % (sum(results), len(results) - sum(results)))
sys.exit(0 if all(results) else 1)
