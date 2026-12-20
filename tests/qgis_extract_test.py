"""End-to-end on real headless QGIS with a local fake Overpass server.
Usage: python tests/qgis_extract_test.py OUT_DIR"""
import os, sys, tempfile, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer, QgsWkbTypes
from qgis.PyQt.QtCore import QEventLoop, QTimer
from qgis_smoke import Iface  # noqa: E402  (stubs; also starts QgsApplication)
from fake_overpass import Server  # noqa: E402

from geobuildings_explorer.core import osm, terms
from geobuildings_explorer.core.aoi import Aoi
import geobuildings_explorer as pkg

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_extract"
os.makedirs(OUT, exist_ok=True)
app = QgsApplication.instance()
osm.BACKOFF_BASE = 0.02
from geobuildings_explorer.core import extract as _ex
_ex.PROBE_MIN_TILES = 10 ** 6      # older checks exercise the tile loop; the probe has its own section at the end
results = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (extra,)))


def pump(ms=50):
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec()


def wait(cond, timeout=60):
    end = time.time() + timeout
    while time.time() < end:
        pump(40)
        if cond():
            return True
    return False


def toast(win):
    return win.toast_widget._text.text()


tmp = tempfile.mkdtemp(prefix="gb_")
from geobuildings_explorer.qgis_bridge import pipeline  # noqa: E402
pipeline.cache_folder = lambda: os.path.join(tmp, "cache")   # isolate the tile cache between test runs
srv = Server()
osm.OVERPASS_ENDPOINTS[:] = [srv.url]

iface = Iface()
plugin = pkg.classFactory(iface)
plugin.initGui(); plugin.run()
win, host, s = plugin.window, plugin.host, plugin.window.session
win.resize(1400, 900); win.show(); pump(300)

check("real mode: host available, not sample", host.available and not s.sample)
check("idle job at start", s.job.status == "idle" and not s.job.sample)
check("only OSM enabled", s.enabled == {"microsoft": False, "google": False, "osm": True, "overture": False}, s.enabled)
check("start enabled / stop disabled", win.btn_start.isEnabled() and not win.btn_stop.isEnabled())
win.pages["dashboard"].grab().save(os.path.join(OUT, "r_dashboard_idle.png"))
win.go("statistics"); pump(100)
win.pages["statistics"].grab().save(os.path.join(OUT, "r_statistics_empty.png"))
win.go("export"); pump(100); win.export_data(); pump(50)
check("export without results -> toast", toast(win) == terms.NO_RESULTS, toast(win))
win.go("preview"); pump(100)

# --- settings + area
out_path = os.path.join(tmp, "out", "Buildings.gpkg")
s.set_setting("output_path", out_path)
s.set_setting("layer_name", "Buildings")
s.set_setting("f_height", True); s.set_setting("f_tags", True)
aoi = Aoi.from_bbox(31.00, 30.43, 31.08, 30.50, "coordinates")
s.set_custom_aoi(aoi); host.show_aoi(aoi, zoom=True); pump(100)

# --- run 1: server answers 429 for the first request, so a retry must be logged
srv.fail_first = 1
win.start_extraction(); pump(100)
check("job running", s.job.running and not win.btn_start.isEnabled() and win.btn_stop.isEnabled())
check("second start refused", (win.start_extraction(), toast(win))[1] == terms.ALREADY_RUNNING, toast(win))
check("went to processing page", win.current_key == "processing")
check("finished", wait(lambda: not s.job.running), s.job.status)
pump(300)
job = s.job
res = job.result
check("status done", job.status == "done", (job.status, job.error, job.log[-3:]))
check("buildings found", res is not None and res.total > 400, res.total if res else None)
check("retry logged with the reason", any("تعذّر الطلب" in l[2] and "429" in l[2] and "المحاولة 2 من 5" in l[2] for l in job.log), job.log)
check("all steps done", all(st.state == "done" for st in job.steps))
check("gpkg exists", os.path.isfile(out_path), out_path)
layers = [l for l in QgsProject.instance().mapLayers().values()]
check("layer added once", len(layers) == 1 and layers[0].featureCount() == res.total, [(l.name(), l.featureCount()) for l in layers])
lyr = layers[0]
check("polygon geometry, EPSG:4326", lyr.geometryType() == 2 and lyr.crs().authid() == "EPSG:4326", (lyr.geometryType(), lyr.crs().authid()))
names = [f.name() for f in lyr.fields()]
names = [n for n in names if n != "fid"]
check("fields", names == ["id", "type", "source", "area_m2", "perim_m", "height_m", "levels", "osm_tags"], names)
feat = next(lyr.getFeatures())
check("attributes sane", feat["source"] == "osm" and feat["id"].startswith("OSM-w") and feat["area_m2"] > 15 and feat["osm_tags"].startswith("building="), dict(zip(names, feat.attributes())))
check("export page follows settings path", win.pages["export"].path.text() == out_path, win.pages["export"].path.text())
check("history recorded + toast", len(s.history) == 1 and s.history_rows()[0][4] and "مبنى" in toast(win), (s.history, toast(win)))
check("went to statistics", win.current_key == "statistics")
st = s.stats()
check("stats consistent", st.total == res.total and sum(c for _, c in st.sizes) == res.total)
for key in ("dashboard", "processing", "statistics", "preview", "export", "area", "sources", "settings"):
    win.go(key); pump(350)
    win.pages[key].grab().save(os.path.join(OUT, "r_%s_done.png" % key))
pv = win.pages["preview"]
check("preview table has rows", pv.table.rowCount() == 10 and pv.table.isVisible() is not None)
check("map has real footprints", win.pages["preview"].map.footprints and len(win.pages["preview"].map.footprints) > 100)

# --- area math: UTM export area vs stored area_m2
ex = win.pages["export"]
fmt_results = {}
win.go("export"); pump(100)
for fmt, name in (("gpkg", "e.gpkg"), ("shp", "e.shp"), ("geojson", "e.geojson"), ("csv", "e.csv"), ("gdb", "e.gdb")):
    if fmt not in ex.tiles:
        check("format %s unavailable (skipped)" % fmt, False, "tile hidden")
        continue
    s.set_export_format(fmt); pump(30)
    ex.path.setText(os.path.join(tmp, "exports", name))
    ex.layer.setText("Bld")
    ex.add_cb.setChecked(False)
    win.export_data(); pump(50)
    path = ex.path.text()
    fmt_results[fmt] = path
    src = path + ("|layername=Bld" if fmt in ("gpkg", "gdb") else "")
    chk = QgsVectorLayer(src, "x", "ogr")
    check("export %s valid, %d features" % (fmt, res.total), chk.isValid() and chk.featureCount() == res.total, (path, chk.isValid(), chk.featureCount()))
    check("export %s toast" % fmt, toast(win).startswith("تم التصدير"), toast(win))
    if fmt == "csv":
        check("csv has X/Y columns", {"X", "Y"} <= {f.name() for f in chk.fields()}, [f.name() for f in chk.fields()])
    elif fmt != "gpkg":
        check("export %s polygon" % fmt, chk.geometryType() == 2)
check("export history", len(s.exports) == len(fmt_results), s.exports)

s.set_setting("crs_index", 2); s.set_export_format("gpkg"); pump(30)
ex.path.setText(os.path.join(tmp, "exports", "utm.gpkg")); ex.add_cb.setChecked(True)
win.export_data(); pump(100)
utm = QgsVectorLayer(os.path.join(tmp, "exports", "utm.gpkg") + "|layername=Bld", "u", "ogr")
check("UTM export crs", utm.crs().authid() == "EPSG:32636", utm.crs().authid())
f = next(utm.getFeatures())
check("UTM area ~ stored area", abs(f.geometry().area() - f["area_m2"]) / f["area_m2"] < 0.01, (f.geometry().area(), f["area_m2"]))
check("add_to_map after export", any(l.name() == "Bld" for l in QgsProject.instance().mapLayers().values()))
s.set_setting("crs_index", 0)

# --- run 2: rerun over the same file while its layer is loaded in the project
requests_before = srv.count
win.start_extraction(); pump(100)
check("rerun finished", wait(lambda: not s.job.running), s.job.status)
pump(300)
check("rerun done", s.job.status == "done", (s.job.status, s.job.error))
mine = [l for l in QgsProject.instance().mapLayers().values() if l.name() == "Buildings"]
check("rerun replaces layer (no duplicates)", len(mine) == 1 and mine[0].featureCount() == s.job.result.total, [(l.name(), l.featureCount()) for l in mine])
check("rerun used cache (no extra HTTP)", srv.count == requests_before, (requests_before, srv.count))

# --- run 3: stop in the middle
srv.delay = 0.4
s.set_setting("use_cache", False)
s.set_setting("output_path", os.path.join(tmp, "stopme", "S.gpkg"))
win.start_extraction(); pump(100)
wait(lambda: s.job.sources.get("osm") is not None and s.job.sources["osm"].progress > 0.2, 20)
win.stop_process(); pump(50)
check("stop toast", toast(win) in (terms.STOPPING, terms.JOB_STOPPED), toast(win))
check("stopped", wait(lambda: not s.job.running, 20) and s.job.status == "stopped", s.job.status)
pump(300)
check("stopped: no output file", not os.path.exists(os.path.join(tmp, "stopme", "S.gpkg")))
check("stopped: history + button states", s.history_rows()[0][3] == "متوقفة" and win.btn_start.isEnabled() and not win.btn_stop.isEnabled())
win.go("processing"); pump(300); win.pages["processing"].grab().save(os.path.join(OUT, "r_processing_stopped.png"))
srv.delay = 0

# --- run 4: server unreachable
osm.OVERPASS_ENDPOINTS[:] = ["http://127.0.0.1:9/api/interpreter"]
win.start_extraction(); pump(100)
check("unreachable -> failed", wait(lambda: not s.job.running, 40) and s.job.status == "failed", s.job.status)
pump(300)
check("failed: Arabic reason shown", "تعذّر الاتصال" in s.job.error and toast(win) == s.job.error, (s.job.error, toast(win)))
check("failed step marked", any(st.state == "failed" for st in s.job.steps), [st.state for st in s.job.steps])
win.go("processing"); pump(300); win.pages["processing"].grab().save(os.path.join(OUT, "r_processing_failed.png"))
osm.OVERPASS_ENDPOINTS[:] = [srv.url]

# --- google/microsoft only -> refused
s.set_source("osm", False); s.set_source("google", False); pump(50)
win.start_extraction(); pump(50)
check("no OSM -> refused", toast(win) == terms.NEEDS_OSM and win.current_key == "sources", toast(win))
s.set_source("osm", True)

# --- empty area (no buildings): server returns nothing
srv.delay = 0
osm.OVERPASS_ENDPOINTS[:] = [srv.url]
tiny = Aoi.from_bbox(31.0, 30.43, 31.0001, 30.4301, "coordinates")
s.set_custom_aoi(tiny); s.set_setting("min_area", 100); s.set_setting("output_path", os.path.join(tmp, "empty", "E.gpkg"))
win.start_extraction(); pump(100)
check("tiny area finished", wait(lambda: not s.job.running, 30))
pump(200)
check("zero buildings handled", s.job.status == "done" and s.job.unique_count == 0 and not os.path.exists(os.path.join(tmp, "empty", "E.gpkg")), (s.job.status, s.job.unique_count))


# ===================================================================== Microsoft (real QgsBlockingNetworkRequest GET)
import fake_overpass as fo
from geobuildings_explorer.core import microsoft, extract as ex_mod, merge
from geobuildings_explorer.core.job import JobState

osm.OVERPASS_ENDPOINTS[:] = [srv.url]
aoi_ms = Aoi.from_bbox(30.93, 30.43, 31.0, 30.50, "coordinates", "منطقة Microsoft")
qks = microsoft.quadkeys_for_ring(aoi_ms.ring)
window = (30.93, 30.43, 31.0, 30.50)
routes = fo.ms_routes([("Egypt", q) for q in qks], window, base=srv.base)
srv.routes = {url[len(srv.base):]: body for url, body in routes.items() if url != "README"}
srv.routes["/README.md"] = routes["README"]
microsoft.README_URL = srv.base + "/README.md"
srv.delay = 0
s.set_custom_aoi(aoi_ms); host.show_aoi(aoi_ms, zoom=False)
s.set_setting("min_area", 15); s.set_setting("use_cache", True); s.set_setting("f_conf", True)
s.set_setting("output_path", os.path.join(tmp, "ms", "M.gpkg"))
s.set_source("osm", False); s.set_source("microsoft", True); pump(100)
sp = win.pages["settings"]
check("settings: confidence slider enabled with Microsoft", sp._gated[0].isEnabled())
check("settings: merge disabled with one source", not sp._gated[1].isEnabled() and not sp._gated[2].isEnabled())

win.start_extraction(); pump(100)
check("MS run finished", wait(lambda: not s.job.running, 90), s.job.status)
pump(300)
job = s.job
check("MS done", job.status == "done", (job.status, job.error, [l[2] for l in job.log][-4:]))
ms_total = job.result.total
check("MS buildings", ms_total > 400 and all(b.source == "microsoft" for b in job.result.buildings), ms_total)
check("MS server saw README, manifest and files", "/README.md" in srv.gets and any("dataset-links" in g for g in srv.gets) and sum(1 for g in srv.gets if "/data/Egypt/" in g) == 2, srv.gets)
check("MS only asked the newest release", not any("2026-07-24" in g for g in srv.gets), srv.gets)
mine = [l for l in QgsProject.instance().mapLayers().values() if l.name() == "Buildings" and "/ms/M.gpkg" in l.source()]
check("MS layer added", len(mine) == 1 and mine[0].featureCount() == ms_total, [(l.name(), l.featureCount()) for l in mine])
names = [f.name() for f in mine[0].fields()]
check("MS layer has confidence", "confidence" in names, names)
feat = next(mine[0].getFeatures())
check("MS attributes", feat["source"] == "microsoft" and feat["id"].startswith("MS-") and 0 < feat["confidence"] <= 1, dict(zip(names, feat.attributes())))
gets_before = len(srv.gets)
win.start_extraction(); pump(100)
wait(lambda: not s.job.running, 60); pump(300)
check("MS rerun uses cache", s.job.status == "done" and len(srv.gets) == gets_before, (len(srv.gets), gets_before))

# both sources through GEOS merge, compared with the pure-Python clipper
s.set_source("osm", True); pump(100)
check("settings: merge enabled with two sources", sp._gated[1].isEnabled() and sp._gated[2].isEnabled())
s.set_setting("output_path", os.path.join(tmp, "both", "B.gpkg"))
win.start_extraction(); pump(100)
check("both finished", wait(lambda: not s.job.running, 90), s.job.status)
pump(300)
res_both = s.job.result
check("both done", s.job.status == "done", (s.job.status, s.job.error))
osm_only = [b for b in res_both.buildings if b.source == "osm"]
check("both: OSM wins overlaps", len(osm_only) > 0 and len(res_both.buildings) < len(osm_only) + ms_total, (len(osm_only), ms_total, len(res_both.buildings)))
ev = []
ref = ex_mod.run_extraction(ex_mod.Request(aoi_ms, dict(s.settings), ["osm", "microsoft"], "ref", os.path.join(tmp, "cache2")), fo.fake_overpass, ev.append,
                            download=fo.make_downloader({k: v for k, v in routes.items()}, microsoft.README_URL), sleep=lambda x: None)
check("GEOS merge == pure clipper merge", ref.total == res_both.total, (ref.total, res_both.total))
sources_seen = {r[0] for r in win.pages["statistics"].session.stats().by_source}
check("stats: two sources", sources_seen == {"osm", "microsoft"}, sources_seen)
for key in ("statistics", "dashboard", "processing", "sources", "settings"):
    win.go(key); pump(350)
    win.pages[key].grab().save(os.path.join(OUT, "m_%s_both.png" % key))

# stop in the middle of a Microsoft download
shutil_cache = os.path.join(tmp, "cache", "microsoft")
import shutil; shutil.rmtree(shutil_cache, ignore_errors=True)
s.set_source("osm", False); srv.delay = 1.5
s.set_setting("output_path", os.path.join(tmp, "stopms", "S.gpkg"))
win.start_extraction(); pump(100)
wait(lambda: any("تنزيل" in l[2] for l in s.job.log), 20)
win.stop_process()
check("MS stopped", wait(lambda: not s.job.running, 30) and s.job.status == "stopped", s.job.status)
pump(300)
leftovers = [f for f in os.listdir(shutil_cache) if f.endswith(".part")] if os.path.isdir(shutil_cache) else []
check("MS stop leaves no .part file", not leftovers, leftovers)
check("MS stop: no output", not os.path.exists(os.path.join(tmp, "stopms", "S.gpkg")))
srv.delay = 0

# README and manifest both missing -> clear failure
shutil.rmtree(shutil_cache, ignore_errors=True)
saved_routes = srv.routes
srv.routes = {}
microsoft.FALLBACK_MANIFEST = srv.base + "/fallback/dataset-links.csv"   # keep the sandbox off the real internet
osm.BACKOFF_BASE = 0.01
win.start_extraction(); pump(100)
check("MS unreachable -> failed", wait(lambda: not s.job.running, 60) and s.job.status == "failed", s.job.status)
pump(200)
check("MS failure text", "بيانات Microsoft" in s.job.error and "404" in s.job.error, s.job.error)
srv.routes = saved_routes


# ===================================================================== Google (real GET of S2 cell files)
from geobuildings_explorer.core import google as gg
gg.BUCKET = srv.base + "/open-buildings-data/v3/"
g_routes = fo.google_routes(window, srv.base)
srv.routes = dict(saved_routes)
srv.routes.update({url[len(srv.base):]: body for url, body in g_routes.items()})
srv.delay = 0
osm.OVERPASS_ENDPOINTS[:] = [srv.url]
s.set_source("osm", False); s.set_source("microsoft", False); s.set_source("google", True); pump(100)
check("only Google enabled", s.enabled == {"microsoft": False, "google": True, "osm": False, "overture": False}, s.enabled)
check("settings: confidence enabled with Google only", sp._gated[0].isEnabled())
check("settings: merge disabled with one source", not sp._gated[1].isEnabled() and not sp._gated[2].isEnabled())
check("sources page: Google card is available", win.pages["sources"].cards["google"].available and win.pages["sources"].cards["google"].switch.isEnabled())
s.set_setting("min_conf", 0.0); s.set_setting("min_area", 15); s.set_setting("use_cache", True)
s.set_setting("output_path", os.path.join(tmp, "gg", "G.gpkg"))
gets_before = len(srv.gets)
win.start_extraction(); pump(100)
check("Google run finished", wait(lambda: not s.job.running, 90), s.job.status)
pump(300)
job = s.job
check("Google done", job.status == "done", (job.status, job.error, [l[2] for l in job.log][-4:]))
g_total = job.result.total
check("Google buildings", g_total > 400 and all(b.source == "google" for b in job.result.buildings), g_total)
new_gets = srv.gets[gets_before:]
check("Google server saw one cell file, header-less layout first", len(new_gets) == 1 and "no_header" in new_gets[0] and new_gets[0].endswith("1459_buildings.csv.gz"), new_gets)
mine = [l for l in QgsProject.instance().mapLayers().values() if l.name() == "Buildings" and "/gg/G.gpkg" in l.source()]
check("Google layer added", len(mine) == 1 and mine[0].featureCount() == g_total, [(l.name(), l.featureCount()) for l in mine])
names = [f.name() for f in mine[0].fields()]
feat = next(mine[0].getFeatures())
check("Google attributes", "confidence" in names and feat["source"] == "google" and feat["id"].startswith("GG-") and 0.65 <= feat["confidence"] <= 1, dict(zip(names, feat.attributes())))
gets_before = len(srv.gets)
win.start_extraction(); pump(100)
wait(lambda: not s.job.running, 60); pump(300)
check("Google rerun uses cache", s.job.status == "done" and len(srv.gets) == gets_before and s.job.result.total == g_total, (len(srv.gets), gets_before))
s.set_setting("min_conf", 0.7); s.set_setting("output_path", os.path.join(tmp, "gg", "G2.gpkg"))
win.start_extraction(); pump(100)
wait(lambda: not s.job.running, 60); pump(300)
check("min_conf drops the 0.66 houses", s.job.status == "done" and 0 < s.job.result.total < g_total, (s.job.status, s.job.result.total if s.job.result else None))
s.set_setting("min_conf", 0.0)

# all three sources: GEOS merge compared with the pure clipper
s.set_source("osm", True); s.set_source("microsoft", True); pump(100)
check("settings: merge enabled with three sources", sp._gated[1].isEnabled() and sp._gated[2].isEnabled())
s.set_setting("output_path", os.path.join(tmp, "three", "T.gpkg"))
win.start_extraction(); pump(100)
check("three sources finished", wait(lambda: not s.job.running, 120), s.job.status)
pump(300)
res3 = s.job.result
check("three sources done", s.job.status == "done" and res3 is not None, (s.job.status, s.job.error))
check("three sources: all contribute", {b.source for b in res3.buildings} == {"osm", "microsoft", "google"}, {b.source for b in res3.buildings})
all_routes = dict(routes); all_routes.update(g_routes)
ref3 = ex_mod.run_extraction(ex_mod.Request(aoi_ms, dict(s.settings), ["osm", "microsoft", "google"], "ref", os.path.join(tmp, "cache3")), fo.fake_overpass, [].append,
                             download=fo.make_downloader(all_routes, microsoft.README_URL), sleep=lambda x: None)
check("GEOS three-source merge == pure clipper merge", ref3.total == res3.total, (ref3.total, res3.total))
check("three sources: stats list all", {r[0] for r in win.pages["statistics"].session.stats().by_source} == {"osm", "microsoft", "google"})
for key in ("statistics", "dashboard", "processing", "sources", "preview"):
    win.go(key); pump(350)
    win.pages[key].grab().save(os.path.join(OUT, "g_%s_three.png" % key))

# stop in the middle of a Google download
gcache_dir = os.path.join(tmp, "cache", "google")
shutil.rmtree(gcache_dir, ignore_errors=True)
s.set_source("osm", False); s.set_source("microsoft", False); srv.delay = 1.5
s.set_setting("output_path", os.path.join(tmp, "stopg", "S.gpkg"))
win.start_extraction(); pump(100)
wait(lambda: any("تنزيل" in l[2] for l in s.job.log), 20)
win.stop_process()
check("Google stopped", wait(lambda: not s.job.running, 30) and s.job.status == "stopped", s.job.status)
pump(300)
leftovers = [f for f in os.listdir(gcache_dir) if f.endswith(".part")] if os.path.isdir(gcache_dir) else []
check("Google stop leaves no .part file", not leftovers, leftovers)
check("Google stop: no output", not os.path.exists(os.path.join(tmp, "stopg", "S.gpkg")))
srv.delay = 0

# a size limit smaller than the file: refused once, without retries
shutil.rmtree(gcache_dir, ignore_errors=True)
old_limit = ex_mod.MAX_GOOGLE_FILE_MB
ex_mod.MAX_GOOGLE_FILE_MB = 0.05
gets_before = len(srv.gets)
win.start_extraction(); pump(100)
check("oversize -> failed", wait(lambda: not s.job.running, 60) and s.job.status == "failed", s.job.status)
pump(200)
check("oversize text, one request", "كبير" in s.job.error and len(srv.gets) - gets_before == 1, (s.job.error, len(srv.gets) - gets_before))
check("oversize leaves no files", not os.path.isdir(gcache_dir) or not os.listdir(gcache_dir), os.listdir(gcache_dir) if os.path.isdir(gcache_dir) else None)
ex_mod.MAX_GOOGLE_FILE_MB = old_limit

# no cell file on the server (both layouts answer 404): warning and an empty result, not a failure
for k in [k for k in srv.routes if "open-buildings-data" in k]:
    del srv.routes[k]
gets_before = len(srv.gets)
win.start_extraction(); pump(100)
check("missing cell finished", wait(lambda: not s.job.running, 60), s.job.status)
pump(200)
check("missing cell: done, empty, both layouts tried", s.job.status == "done" and s.job.unique_count == 0 and len(srv.gets) - gets_before == 2, (s.job.status, s.job.unique_count, srv.gets[gets_before:]))
check("missing cell: warning logged", any(l[1] == "warning" and "لا توجد بيانات للخلية" in l[2] for l in s.job.log), [l[2] for l in s.job.log][-3:])


# ===================================================================== OpenStreetMap: quick probe on the real network stack
_ex.PROBE_MIN_TILES = 3
osm.OVERPASS_ENDPOINTS[:] = [srv.url]
s.set_source("google", False); s.set_source("microsoft", False); s.set_source("osm", True); pump(100)
s.set_custom_aoi(aoi_ms); s.set_setting("use_cache", False); s.set_setting("min_area", 15)
check("probe area has several tiles", len(osm.tiles_for_ring(aoi_ms.ring)) >= 3, len(osm.tiles_for_ring(aoi_ms.ring)))
srv.empty = True; srv.posts.clear()
s.set_setting("output_path", os.path.join(tmp, "probe", "E.gpkg"))
t0 = time.time()
win.start_extraction(); pump(100)
check("empty area finished", wait(lambda: not s.job.running, 60), s.job.status)
pump(200)
check("empty area: done, no buildings, a single request", s.job.status == "done" and s.job.unique_count == 0 and len(srv.posts) == 1 and "out count" in srv.posts[0], (s.job.status, len(srv.posts)))
check("empty area: logged as such, no file", any("لا توجد مبانٍ مسجّلة" in l[2] for l in s.job.log) and not os.path.exists(os.path.join(tmp, "probe", "E.gpkg")), [l[2] for l in s.job.log][-4:])
srv.empty = False; srv.posts.clear()
s.set_setting("output_path", os.path.join(tmp, "probe", "S.gpkg"))
win.start_extraction(); pump(100)
check("sparse area finished", wait(lambda: not s.job.running, 60), s.job.status)
pump(300)
check("sparse area: count + one whole-area request", s.job.status == "done" and len(srv.posts) == 2 and "out count" in srv.posts[0] and "out body geom" in srv.posts[1], (s.job.status, len(srv.posts)))
one_shot_total = s.job.result.total
check("sparse area: buildings arrived", one_shot_total > 400, one_shot_total)
# a server that goes silent on the probe: the client gives up quickly and asks again
osm.COUNT_TIMEOUT = 1
osm.CLIENT_MARGIN_S = 1
srv.stall = 1; srv.posts.clear()
s.set_setting("output_path", os.path.join(tmp, "probe", "T.gpkg"))
t0 = time.time()
win.start_extraction(); pump(100)
check("silent probe finished", wait(lambda: not s.job.running, 60), s.job.status)
pump(300)
check("silent probe: asked again and finished (%.0fs)" % (time.time() - t0), s.job.status == "done" and sum(1 for q in srv.posts if "out count" in q) == 2 and s.job.result.total == one_shot_total, (s.job.status, len(srv.posts), time.time() - t0))
osm.COUNT_TIMEOUT = 25
osm.CLIENT_MARGIN_S = 20
_ex.PROBE_MIN_TILES = 10 ** 6
time.sleep(6)

plugin.unload()
srv.close()
print("qgis_extract_test: %d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
