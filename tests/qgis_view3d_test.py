"""3D model on real headless QGIS: heights, layer, 3D renderer and the page button.
Usage: python tests/qgis_view3d_test.py OUT_DIR"""
import os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis_smoke import Iface  # noqa: E402  (also starts QgsApplication)
from qgis.core import QgsCoordinateReferenceSystem, QgsProject

from geobuildings_explorer.core import view3d
from geobuildings_explorer.core.aoi import Aoi
from geobuildings_explorer.core.stats import Building, ResultSet
from geobuildings_explorer.qgis_bridge import view3d as bridge
import geobuildings_explorer as pkg

OUT = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(OUT, exist_ok=True)
ok = []


def check(name, cond, extra=""):
    ok.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (extra,)))


check("height: recorded wins", view3d.height_of(14.5, 2, 3.0, 9) == (14.5, "data"))
check("height: floors", view3d.height_of(None, 4, 3.0, 9) == (12.0, "floors"))
check("height: default", view3d.height_of(None, None, 3.0, 9) == (9.0, "default"))
check("height: random is stable and in range", view3d.height_of(None, None, 3.0, 9, (2, 5), "x1") == view3d.height_of(None, None, 3.0, 9, (2, 5), "x1")
      and {view3d.random_floors("b%d" % i, 2, 5) for i in range(200)} == {2, 3, 4, 5})
check("height: random never replaces recorded", view3d.height_of(14.5, None, 3.0, 9, (2, 5), "x1") == (14.5, "data"))
check("height: nonsense ignored", view3d.height_of(-1, 5000, 3.0, 9) == (9.0, "default"))


def building(i, x, y, src, h=None, lv=None):
    ring = [(x, y), (x + .00018, y), (x + .00018, y + .00014), (x, y + .00014)]
    return Building("b%d" % i, src, [[ring]], "مبنى", 270.0, 66.0, (x + .00009, y + .00007), levels=lv, height_m=h)


blds = []
for i in range(120):
    x, y = 30.465 + (i % 12) * .00028, 31.035 + (i // 12) * .00022
    src = ("OSM", "Overture", "Microsoft", "Google")[i % 4]
    blds.append(building(i, x, y, src, h=(4 + i % 9 * 3.0) if i % 3 == 0 else None, lv=(1 + i % 5) if i % 3 == 1 else None))
result = ResultSet(Aoi.from_bbox(31.03, 30.46, 31.04, 30.47, "coordinates"), blds, raw_count=120)

check("UTM of Damanhour", bridge.utm_epsg(30.47, 31.03) == 32636)
check("3D module present", bridge.available())
project = QgsProject.instance()
project.setCrs(QgsCoordinateReferenceSystem("EPSG:4326"))
iface = Iface()
path = os.path.join(OUT, "Buildings.gpkg")
for n, key in enumerate(view3d.STYLE_KEYS):
    info = bridge.build(iface, result, path, 3.0, 9, key, mark_estimated=bool(n % 2))
    layer = info["layer"]
    rows = view3d.classes(key, bool(n % 2))
    rules = layer.renderer3D().rootRule().children()
    check("%s: 120 features, walls+roof per class" % key, layer.featureCount() == 120 and len(rules) == 2 * len(rows), (layer.featureCount(), len(rules)))
    # every building falls in exactly one class
    hits = {f["id"]: 0 for f in layer.getFeatures()}
    for _k, expr, _w, _r in rows:
        feats = layer.getFeatures(expr) if expr else layer.getFeatures()
        for f in feats:
            hits[f["id"]] += 1
    check("%s: one class per building" % key, set(hits.values()) == {1}, set(hits.values()))
info = bridge.build(iface, result, path, 3.0, 9, "real_mixed", False)
symbols = [r.symbol() for r in info["layer"].renderer3D().rootRule().children()]
paths = [s.materialSettings().diffuseTexturePath() for s in symbols]
check("textured style: every face has an existing texture", len(paths) == 8 and all(os.path.isfile(p) for p in paths), paths)
check("textured style: one wall tile per floor, upright", abs(symbols[0].materialSettings().textureScale() - 1 / 3.0) < 1e-6
      and symbols[0].materialSettings().textureRotation() == 180)
check("mixed style uses all four facades", {f["tex"] for f in info["layer"].getFeatures()} == {0, 1, 2, 3})
layer = info["layer"]
check("rerun keeps one layer", len(project.mapLayers()) == 1, len(project.mapLayers()))
check("layer is metric", layer.crs().authid() == "EPSG:32636")
check("geographic project switched and reported", project.crs().authid() == "EPSG:32636")
check("model file name", info["path"].endswith("Buildings_3D.gpkg"), info["path"])
srcs = sorted({f["h_src"] for f in layer.getFeatures()})
check("height sources recorded", srcs == ["data", "default", "floors"], srcs)
info = bridge.build(iface, result, path, 3.0, 9, "brick", False)
check("second run keeps metric CRS untouched", info["crs_changed"] is None)

info = bridge.build(iface, result, path, 3.0, 9, "brick", True, (6, 1))
feats = list(info["layer"].getFeatures())
check("random heights written and marked", {f["h_src"] for f in feats} == {"data", "floors", "random"}
      and all(3 <= f["h_m"] <= 18 for f in feats if f["h_src"] == "random") and len({f["h_m"] for f in feats if f["h_src"] == "random"}) > 3)
grey = view3d.classes("brick", True)[-1][1]
check("random ones fall in the grey class", len(list(info["layer"].getFeatures(grey))) == sum(f["h_src"] == "random" for f in feats))
# --- the three display levels on a real Qgs3DMapSettings
from qgis import _3d
from qgis.core import QgsReadWriteContext
from qgis.PyQt.QtXml import QDomDocument


def scene_xml(settings):
    document = QDomDocument()
    element = settings.writeXml(document, QgsReadWriteContext())
    get = lambda tag, attr: element.firstChildElement(tag).attribute(attr)
    lights = element.firstChildElement("lights").childNodes().size()
    return element, get, lights


layer = list(project.mapLayers().values())[0]
settings = _3d.Qgs3DMapSettings()
settings.setCrs(layer.crs())
settings.setLayers([layer])
for level, shadows, occlusion, size in ((0, "0", "0", "1024"), (1, "1", "0", "2048"), (2, "1", "1", "4096"), (0, "0", "0", "1024")):
    bridge.apply_scene(settings, level, 900)
    element, get, lights = scene_xml(settings)
    state = (get("shadow-rendering", "shadow-rendering-enabled"), get("screen-space-ambient-occlusion", "enabled"), lights)
    check("level %d: shadows %s, occlusion %s, two lights" % (level, shadows, occlusion), state == (shadows, occlusion, 2), state)
    stored = get("shadow-rendering", "shadow-map-resolution")
    check("level %d: shadow detail kept" % level, stored in (size, ""), stored)
    sun = element.firstChildElement("lights").firstChildElement("directional-light")
    if sun.hasAttribute("id"):
        check("level %d: shadows use the sun (QGIS 4)" % level, get("shadow-rendering", "light-source") == sun.attribute("id"),
              (get("shadow-rendering", "light-source"), sun.attribute("id")))
    check("level %d: layers survive" % level, [x.id() for x in settings.layers()] == [layer.id()])
low = bridge.build(iface, result, path, 3.0, 9, "real_mixed", False, quality=0)["layer"]
check("low level uses no textures", all(not hasattr(r.symbol().materialSettings(), "diffuseTexturePath")
                                        for r in low.renderer3D().rootRule().children()))
# --- camera tour and video, with a stand-in view and a drawn picture instead of a screen grab
import struct
from qgis.core import QgsVector3D
from qgis.PyQt.QtCore import QEventLoop, QTimer
from qgis.PyQt.QtGui import QColor, QImage, QPainter
from geobuildings_explorer.core import tour as tour_core
from geobuildings_explorer.qgis_bridge.tour import Tour, is_blank

for preset in tour_core.PRESETS:
    a, b = tour_core.pose(preset, 0), tour_core.pose(preset, 1)
    steps = [tour_core.pose(preset, i / 480) for i in range(481)]
    jump = max(abs(x[2] - y[2]) for x, y in zip(steps, steps[1:]))
    check("%s: smooth path, camera above ground" % preset, jump < 2.5 and all(p[0] > 0 and 0 <= p[1] < 80 for p in steps) and a != b)

moves = []


class Controller:
    def setLookingAtPoint(self, *pose):
        moves.append(pose)


class Canvas:
    def cameraController(self):
        return Controller()


def picture(_canvas):
    image = QImage(641, 361, QImage.Format.Format_RGB32)
    image.fill(QColor("#203050"))
    p = QPainter(image)
    p.fillRect(50 + len(moves), 50, 120, 90, QColor("#d0a060"))
    p.end()
    return image


def run(grab, path):
    done = []
    loop = QEventLoop()
    t = Tour(Canvas(), QgsVector3D(1, 2, 3), 500.0, "cinematic", 1, path, ("دمنهور", "120 مبنى", "GeoBuildings Explorer"),
             lambda p, e: (done.append((p, e)), loop.quit()), grab=grab, settle_ms=1, warmup_ms=1)
    t.start()
    QTimer.singleShot(20000, loop.quit)
    loop.exec()
    return done


video = os.path.join(OUT, "tour.avi")
done = run(picture, video)
data = open(video, "rb").read()
check("video saved once, 24 frames for one second", done == [(video, None)] and data[:4] == b"RIFF" and data[8:12] == b"AVI "
      and struct.unpack("<I", data[4:8])[0] == len(data) - 8 and data.count(b"00dc") == 48, (done, data.count(b"00dc")))
check("camera moved every frame", len(moves) == 24 and len({m[3] for m in moves}) > 10, len(moves))
blank = QImage(200, 200, QImage.Format.Format_RGB32)
blank.fill(QColor("black"))
moves.clear()
done = run(lambda _c: blank, os.path.join(OUT, "blank.avi"))
check("a blank capture is refused with a message", is_blank(blank) and done and done[0][0] is None and done[0][1], done)
plugin = pkg.classFactory(iface); plugin.initGui(); plugin.run()
win = plugin.window; win.go("view3d")
win.pages["view3d"].create()
check("no result -> toast", "لا " in win.toast_widget._text.text() or win.toast_widget._text.text() != "")
print("%d/%d passed" % (sum(ok), len(ok)))

