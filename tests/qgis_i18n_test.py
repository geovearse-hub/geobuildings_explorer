"""English interface on real headless QGIS: a full extraction, export and a language round trip.
Usage: python tests/qgis_i18n_test.py OUT_DIR"""
import os, re, sys, tempfile, time
os.environ["GB_LANG"] = "en"
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis.core import QgsApplication, QgsProject
from qgis.PyQt.QtCore import QEventLoop, QTimer
from qgis.PyQt.QtWidgets import QAbstractButton, QComboBox, QLabel, QTableWidget, QWidget
from qgis_smoke import Iface  # noqa: E402  (stubs; also starts QgsApplication)
from fake_overpass import Server  # noqa: E402

from geobuildings_explorer.core import i18n, osm, terms
from geobuildings_explorer.core.aoi import Aoi
from geobuildings_explorer.ui.language import saved_choice
import geobuildings_explorer as pkg

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_i18n"
os.makedirs(OUT, exist_ok=True)
osm.BACKOFF_BASE = 0.02
from geobuildings_explorer.core import extract as _ex
_ex.PROBE_MIN_TILES = 10 ** 6
AR = re.compile(r"[\u0600-\u06FF]")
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


def arabic_in(win, allowed=("العربية",)):
    found = set()
    for w in win.findChildren(QWidget):
        items = []
        if isinstance(w, (QLabel, QAbstractButton)):
            items.append(w.text())
        if isinstance(w, QComboBox):
            items += [w.itemText(i) for i in range(w.count())]
        if isinstance(w, QTableWidget):
            items += [w.item(r, c).text() for r in range(w.rowCount()) for c in range(w.columnCount()) if w.item(r, c)]
        items.append(w.toolTip())
        found |= {t for t in items if t and AR.search(t) and t not in allowed}
    return sorted(found)


tmp = tempfile.mkdtemp(prefix="gbi_")
from geobuildings_explorer.qgis_bridge import pipeline  # noqa: E402
pipeline.cache_folder = lambda: os.path.join(tmp, "cache")
srv = Server()
osm.OVERPASS_ENDPOINTS[:] = [srv.url]

iface = Iface()
plugin = pkg.classFactory(iface)
plugin.initGui(); plugin.run()
win, host, s = plugin.window, plugin.host, plugin.window.session
win.resize(1400, 900); win.show(); pump(300)

check("english from the saved choice", i18n.language() == "en" and saved_choice() == "en" and win.page_title.text() == "Main dashboard", win.page_title.text())
check("english: toolbar tooltip", plugin.action.toolTip() == "GeoBuildings Explorer — Geographic building explorer", plugin.action.toolTip())
check("QGIS language reader answers", isinstance(host.locale_name(), str))
for key in ("dashboard", "area", "sources", "settings", "processing", "statistics", "preview", "export"):
    win.go(key); pump(120)
    left = arabic_in(win)
    check("english (QGIS): no Arabic on %s before running" % key, not left, left[:5])

out_path = os.path.join(tmp, "out", "Buildings.gpkg")
s.set_setting("output_path", out_path); s.set_setting("layer_name", "Buildings")
aoi = Aoi.from_bbox(31.00, 30.43, 31.08, 30.50, "coordinates")
s.set_custom_aoi(aoi); host.show_aoi(aoi, zoom=True); pump(100)
check("english: custom area names", s.area.name == "Custom area" and s.area.region == "From manually entered coordinates", (s.area.name, s.area.region))

srv.fail_first = 1
win.start_extraction(); pump(100)
check("english: second start refused in English", (win.start_extraction(), win.toast_widget._text.text())[1] == "An extraction is already running.", win.toast_widget._text.text())
check("finished", wait(lambda: not s.job.running), s.job.status)
pump(300)
job = s.job
res = job.result
check("done with buildings", job.status == "done" and res is not None and res.total > 400, (job.status, job.error))
log_ar = [l[2] for l in job.log if AR.search(l[2])]
check("english: the operations log holds no Arabic", job.log and not log_ar, log_ar[:3])
check("english: retry line says why", any("the request failed" in l[2] and "429" in l[2] and "attempt 2 of 5" in l[2] for l in job.log), [l[2] for l in job.log][:6])
check("english: finished toast", re.fullmatch(r"Extraction finished: [\d,]+ buildings\.", win.toast_widget._text.text()) is not None, win.toast_widget._text.text())
check("english: history row", s.history_rows()[0][3] == "Completed" and s.history_rows()[0][2].endswith("buildings") and s.history_rows()[0][1].startswith("OpenStreetMap source,"), s.history_rows())
from qgis.core import QgsVectorLayer  # noqa: E402
lyr = QgsProject.instance().mapLayers().values().__iter__().__next__()
types = {f["type"] for f in lyr.getFeatures()}
check("english: exported building types are English", types and not any(AR.search(t) for t in types) and "Unclassified" in types | {"Unclassified"}, types)
for key in ("processing", "statistics", "preview", "export", "dashboard"):
    win.go(key); pump(200)
    left = arabic_in(win)
    check("english (QGIS): no Arabic on %s after the run" % key, not left, left[:5])
    win.pages[key].grab().save(os.path.join(OUT, "en_%s.png" % key))

# --- export in English
win.go("export"); pump(100)
ex = win.pages["export"]
ex.path.setText(os.path.join(tmp, "exports", "again.gpkg"))
win.export_data(); pump(300)
check("english: export toast and history", win.toast_widget._text.text().startswith("Exported: again.gpkg") and s.export_rows()[0][1].endswith("as GeoPackage"), (win.toast_widget._text.text(), s.export_rows()))

# --- round trip to Arabic with results on screen
before_result = s.job.result
win.go("dashboard"); pump(100)
check("english: header button offers Arabic", win.lang_btn.text() == "العربية")
win.lang_btn.click(); pump(300)
check("arabic: same session and results kept", win.session is s and s.job.result is before_result and win.current_key == "dashboard")
check("arabic: right to left, texts Arabic", i18n.language() == "ar" and win.page_title.text() == "لوحة التحكم الرئيسية" and saved_choice() == "ar")
check("arabic: history rows follow", s.history_rows()[0][3] == "مكتملة" and "مبنى" in s.history_rows()[0][2], s.history_rows())
win.go("statistics"); pump(300)
check("arabic: statistics page rebuilt in Arabic", win.page_title.text() == "إحصائيات المباني المستخرجة")
win.pages["statistics"].grab().save(os.path.join(OUT, "ar_statistics_after_switch.png"))
win.go("export"); pump(100)
ex = win.pages["export"]
ex.path.setText(os.path.join(tmp, "exports", "arabic.gpkg"))
win.export_data(); pump(300)
check("arabic: export still works after the switch", os.path.isfile(os.path.join(tmp, "exports", "arabic.gpkg")) and win.toast_widget._text.text().startswith("تم التصدير"), win.toast_widget._text.text())
win.go("statistics"); check("arabic: header button offers English", win.lang_btn.text() == "English"); win.lang_btn.click(); pump(200)
check("english again: window rebuilt", win.page_title.text() == "Building statistics" and not arabic_in(win), win.page_title.text())

plugin.unload(); pump(50)
print("qgis_i18n_test: %d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
