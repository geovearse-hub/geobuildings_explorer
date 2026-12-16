"""Stage 2 checks against a real (headless) QGIS. Usage: python tests/qgis_area_test.py OUT_DIR"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis_smoke import Iface, app  # noqa: E402  (starts QgsApplication)
from qgis.core import (QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY,
                       QgsProject, QgsRectangle, QgsVectorLayer)
from qgis.PyQt.QtCore import Qt, QTimer
from qgis.PyQt.QtTest import QTest

from geobuildings_explorer.core import terms
from geobuildings_explorer.core.aoi import Aoi
from geobuildings_explorer.qgis_bridge.host import QgisHost
from geobuildings_explorer.qgis_bridge.tools import PolygonTool, RectangleTool
from geobuildings_explorer.ui.explorer import ExplorerWindow

results = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (" " + extra if extra else ""))


class Ev:
    def __init__(self, x=0, y=0, button=Qt.MouseButton.LeftButton, key=None):
        self._p, self._b, self._k, self.accepted = QgsPointXY(x, y), button, key, False
    def mapPoint(self): return self._p
    def button(self): return self._b
    def key(self): return self._k
    def accept(self): self.accepted = True


def pump(ms=30):
    QTest.qWait(ms)


W3857 = QgsCoordinateReferenceSystem("EPSG:3857")
W4326 = QgsCoordinateReferenceSystem("EPSG:4326")
to3857 = QgsCoordinateTransform(W4326, W3857, QgsProject.instance())
pt = lambda lon, lat: to3857.transform(QgsPointXY(lon, lat))  # noqa: E731

iface = Iface()
iface.canvas.setDestinationCrs(W3857)
iface.canvas.resize(900, 600)
iface.canvas.setExtent(QgsRectangle(*[v for p in (pt(30.2, 30.9), pt(30.8, 31.2)) for v in (p.x(), p.y())]))
host = QgisHost(iface)

# 1. rectangle tool ------------------------------------------------------------
got = []
cancel = []
host.start_pick("rectangle", got.append, lambda: cancel.append(1))
tool = iface.canvas.mapTool()
check("rectangle tool becomes the active map tool", isinstance(tool, RectangleTool))
a, b = pt(30.43, 31.00), pt(30.52, 31.07)
tool.canvasPressEvent(Ev(a.x(), a.y()))
tool.canvasMoveEvent(Ev(b.x(), b.y()))
tool.canvasReleaseEvent(Ev(b.x(), b.y()))
pump()
check("rectangle -> one AOI", len(got) == 1)
aoi = got[0]
w, s, e, n = aoi.bbox
check("rectangle bbox matches the drawn corners", abs(w - 30.43) < 1e-6 and abs(n - 31.07) < 1e-6, str(aoi.bbox))
ref = Aoi.from_bbox(30.43, 31.00, 30.52, 31.07).area_km2
check("ellipsoidal area within 0.5% of the spherical estimate", abs(aoi.area_km2 - ref) / ref < 0.005, "%.2f vs %.2f" % (aoi.area_km2, ref))
check("AOI validates and has WKT", aoi.validate() is None and aoi.wkt.upper().startswith("POLYGON"))
check("previous tool restored", iface.canvas.mapTool() is None)

# 2. polygon tool --------------------------------------------------------------
got.clear()
host.start_pick("polygon", got.append, lambda: cancel.append(1))
tool = iface.canvas.mapTool()
check("polygon tool active", isinstance(tool, PolygonTool))
for lon, lat in ((30.43, 31.00), (30.52, 31.00), (30.52, 31.07), (30.47, 31.09)):
    p = pt(lon, lat)
    tool.canvasPressEvent(Ev(p.x(), p.y()))
bs = Ev(key=Qt.Key.Key_Backspace)
tool.keyPressEvent(bs)
check("backspace removes the last vertex", bs.accepted and len(tool._points) == 3)
p = pt(30.43, 31.07)
tool.canvasPressEvent(Ev(p.x(), p.y()))
tool.canvasMoveEvent(Ev(p.x(), p.y()))
tool.canvasPressEvent(Ev(p.x(), p.y(), Qt.MouseButton.RightButton))
pump()
check("right click finishes the polygon", len(got) == 1 and len(got[0].ring) == 4, str(len(got[0].ring) if got else None))
check("polygon area is positive and smaller than its bbox", 0 < got[0].area_km2 < Aoi.from_bbox(30.43, 31.00, 30.52, 31.07).area_km2 * 1.01)

got.clear()
host.start_pick("polygon", got.append, lambda: cancel.append(1))
tool = iface.canvas.mapTool()
for lon, lat in ((30.43, 31.00), (30.52, 31.00), (30.52, 31.07)):
    p = pt(lon, lat); tool.canvasPressEvent(Ev(p.x(), p.y()))
p = pt(30.52, 31.07)
tool.canvasPressEvent(Ev(p.x(), p.y()))          # first click of a double-click adds a vertex
tool.canvasDoubleClickEvent(Ev(p.x(), p.y()))
pump()
check("double click finishes with 3 distinct vertices", len(got) == 1 and len(got[0].ring) == 3, str(len(got[0].ring) if got else None))

# 3. cancel with Esc ------------------------------------------------------------
cancel.clear()
host.start_pick("polygon", got.append, lambda: cancel.append(1))
tool = iface.canvas.mapTool()
esc = Ev(key=Qt.Key.Key_Escape)
tool.keyPressEvent(esc)
pump()
check("Esc cancels and restores the tool", esc.accepted and cancel == [1] and iface.canvas.mapTool() is None)

# 4. extent -----------------------------------------------------------------------
ex = host.canvas_extent_aoi()
check("canvas extent AOI", ex is not None and ex.validate() is None and ex.source == "extent", "%.0f km2" % ex.area_km2)

# 5. layers --------------------------------------------------------------------
poly = QgsVectorLayer("Polygon?crs=EPSG:32636", "مناطق_تجريبية", "memory")
pr = poly.dataProvider()
for x0 in (0, 20000):
    f = QgsFeature(); f.setGeometry(QgsGeometry.fromRect(QgsRectangle(300000 + x0, 3430000, 310000 + x0, 3440000))); pr.addFeatures([f])
poly.updateExtents()
points = QgsVectorLayer("Point?crs=EPSG:4326", "points", "memory")
QgsProject.instance().addMapLayers([poly, points])
layers = host.polygon_layers()
check("only polygon layers are listed", [n for _, n in layers] == ["مناطق_تجريبية"], str(layers))
aoi, problem = host.aoi_from_layer(layers[0][0])
check("layer -> AOI in WGS 84 (UTM source reprojected)", aoi is not None and 30 < aoi.bbox[0] < 34 and 30 < aoi.bbox[1] < 32, str(aoi.bbox if aoi else problem))
check("two 100 km2 squares -> ~200 km2", aoi is not None and abs(aoi.area_km2 - 200) < 2, "%.2f" % aoi.area_km2)
check("multipart layer keeps exact WKT", aoi.wkt.upper().startswith("MULTIPOLYGON"))
poly.selectByIds([next(poly.getFeatures()).id()])
aoi1, _ = host.aoi_from_layer(layers[0][0])
check("selection restricts the AOI to selected features", abs(aoi1.area_km2 - 100) < 1, "%.2f" % aoi1.area_km2)
empty = QgsVectorLayer("Polygon?crs=EPSG:4326", "empty", "memory"); QgsProject.instance().addMapLayer(empty)
check("empty layer -> message, no AOI", host.aoi_from_layer(empty.id()) == (None, terms.LAYER_EMPTY))

# 6. canvas outline --------------------------------------------------------------
before = iface.canvas.extent().width()
host.show_aoi(aoi, zoom=True)
check("show_aoi creates a rubber band and zooms", host._band is not None and iface.canvas.extent().width() != before)
host.clear_aoi()
check("clear_aoi removes it", host._band is None)

# 7. full window flow ------------------------------------------------------------
win = ExplorerWindow(iface.mainWindow(), host)
win.show(); pump()
area_page = win.pages["area"]
win.go("area")
win._choose = None
area_page._choose_method("rectangle")           # selecting the tile starts drawing
check("window hides while drawing", not win.isVisible() and isinstance(iface.canvas.mapTool(), RectangleTool))
check("hint shown in the QGIS message bar", any(terms.PICK_RECTANGLE_HINT in m[2] for m in iface.bar.msgs))
tool = iface.canvas.mapTool()
a, b = pt(31.40, 29.99), pt(31.55, 30.06)
tool.canvasPressEvent(Ev(a.x(), a.y())); tool.canvasReleaseEvent(Ev(b.x(), b.y()))
pump(80)
check("window returns after drawing", win.isVisible() and win.current_key == "area")
check("session now holds the custom area", win.session.custom_area is not None and abs(win.session.custom_area.aoi.bbox[0] - 31.40) < 1e-6)
check("dashboard shows the custom area", win.pages["dashboard"].area_name.text() == "منطقة مخصصة" and win.side_area.text() == "منطقة مخصصة")
check("AOI outline drawn on canvas", host._band is not None)
check("success toast", win.toast_widget._text.text() == terms.AOI_SET)

area_page._choose_method("polygon")
check("window hides again for polygon", not win.isVisible())
iface.canvas.mapTool().keyPressEvent(Ev(key=Qt.Key.Key_Escape)); pump(80)
check("Esc brings the window back with cancel toast", win.isVisible() and win.toast_widget._text.text() == terms.AOI_CANCELLED)

area_page._choose_method("extent"); pump()
check("extent method sets a custom area", win.session.custom_area.aoi.source == "extent")

area_page._choose_method("layer")
check("layer combo lists the project layers", area_page.layer_combo.count() >= 1)
area_page.layer_combo.setCurrentIndex(area_page.layer_combo.findText("مناطق_تجريبية"))
area_page._apply_layer(); pump()
check("layer method sets a custom area named after the layer", win.session.custom_area.name == "مناطق_تجريبية")

area_page._choose_method("coordinates")
for k, v in (("west", "٣٠٫٤٣"), ("south", "31.00"), ("east", "30.52"), ("north", "31.07")):
    area_page.edits[k].setText(v)
area_page._apply_coordinates()
check("coordinates (Arabic digits accepted) set the area", win.session.custom_area.aoi.source == "coordinates" and abs(win.session.custom_area.aoi.bbox[0] - 30.43) < 1e-9)
area_page.edits["west"].setText("31"); area_page._apply_coordinates()
check("west >= east is rejected", win.toast_widget._text.text() == terms.COORDS_INVALID)

area_page._clear(); pump()
check("clear returns to the preset", win.session.custom_area is None and win.pages["dashboard"].area_name.text() == "مدينة دمنهور")

win.session.set_area(1)
check("choosing a preset sets the AOI bbox", abs(win.session.current_aoi().bbox[0] - 29.88) < 1e-9 and win.session.custom_area is None)
area_page._choose_preset(2)
check("preset outline drawn on canvas", host._band is not None)

# 8. screenshots of the area page with a real outline --------------------------------
out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_area"
os.makedirs(out, exist_ok=True)
poly_aoi = Aoi.from_ring([(30.43, 31.00), (30.50, 30.99), (30.53, 31.04), (30.50, 31.08), (30.44, 31.06), (30.41, 31.03)], "polygon")
win.session.set_custom_aoi(poly_aoi)
win.go("area"); win.resize(1400, 900); pump(120)
win.grab().save(os.path.join(out, "area_custom_polygon.png"))

host.shutdown()
print("%d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
