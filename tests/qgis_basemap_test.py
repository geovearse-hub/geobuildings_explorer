"""Satellite background of the map widget, against a real (headless) QGIS and a local tile server.
Usage: python tests/qgis_basemap_test.py [OUT_DIR]"""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis_smoke import Iface  # noqa: E402  (importing it starts QgsApplication)
from qgis.core import QgsCoordinateReferenceSystem  # noqa: E402
from qgis.PyQt.QtCore import QBuffer, QByteArray, QIODevice, QPoint, QSettings, Qt  # noqa: E402
from qgis.PyQt.QtGui import QColor, QImage, QPainter  # noqa: E402
from qgis.PyQt.QtTest import QTest  # noqa: E402

from fake_overpass import Server  # noqa: E402
from geobuildings_explorer.core.aoi import Aoi  # noqa: E402
from geobuildings_explorer.qgis_bridge.host import QgisHost  # noqa: E402
from geobuildings_explorer.ui import basemap as bmod  # noqa: E402
from geobuildings_explorer.ui.explorer import ExplorerWindow  # noqa: E402
from geobuildings_explorer.ui.footprint_map import FootprintMap  # noqa: E402

results = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + (" " + extra if extra else ""))


def pump(ms=30):
    QTest.qWait(ms)


def wait_for(cond, ms=6000):
    end = time.time() + ms / 1000
    while time.time() < end:
        if cond():
            return True
        QTest.qWait(30)
    return cond()


def make_tile():
    """A 256 px 'photo': sandy fields with a darker grid and a pale road - clearly brighter than the dark theme."""
    img = QImage(256, 256, QImage.Format.Format_RGB32)
    img.fill(QColor(190, 165, 110))
    p = QPainter(img)
    p.fillRect(0, 0, 128, 256, QColor(120, 150, 80))
    p.fillRect(0, 120, 256, 16, QColor(225, 220, 205))
    p.fillRect(60, 0, 10, 256, QColor(225, 220, 205))
    p.end()
    ba = QByteArray()
    buf = QBuffer(ba)
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "PNG")
    return bytes(ba)


def brightness(img, x, y):
    c = QColor(img.pixel(x, y))
    return (c.red() + c.green() + c.blue()) / 3


out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_basemap"
os.makedirs(out, exist_ok=True)

QSettings().remove(bmod.SETTING)
server = Server()
server.tile_png = make_tile()
URL = server.base + "/tiles/{z}/{y}/{x}"

iface = Iface()
iface.canvas.setDestinationCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
iface.canvas.resize(900, 600)
host = QgisHost(iface)
bm = bmod.basemap()

# 0. no network manager -> the service stays off ------------------------------------------------------------------
bm.attach(None)
check("without a network manager the basemap is unavailable and off", not bm.available and not bm.enabled)
bm.set_enabled(True)
check("it cannot be switched on without one", not bm.enabled)

# 1. the window attaches it; the choice defaults to satellite -------------------------------------------------------
win = ExplorerWindow(iface.mainWindow(), host)
win.show(); pump()
bm.url = URL
check("window attaches QGIS' network manager", bm.available)
check("satellite is the default", bm.enabled)

poly = Aoi.from_ring([(30.43, 31.00), (30.50, 30.99), (30.53, 31.04), (30.50, 31.08), (30.44, 31.06), (30.41, 31.03)], "polygon")
win.session.set_custom_aoi(poly)
win.go("area"); win.resize(1400, 900); pump(60)
m = win.pages["area"].map
check("area page map has the real outline", m.ring is not None)

ok = wait_for(lambda: len(server.tile_hits) > 0 and m._sat_drawn)
pump(300)
check("tiles were requested from the tile server", ok and len(server.tile_hits) > 0, str(len(server.tile_hits)))
hits = list(server.tile_hits)
zs = {z for z, _y, _x in hits}
check("one zoom level only (no pyramid of requests)", len(zs) == 1, str(zs))
check("a sensible number of tiles (<= 36)", 0 < len(hits) <= 36, str(len(hits)))
check("no tile is requested twice", len(hits) == len(set(hits)), "%d vs %d" % (len(hits), len(set(hits))))
check("all replies were processed (nothing left pending)", wait_for(lambda: not bm._pending and not bm._replies), "%d pending" % len(bm._pending))
z = next(iter(zs))
check("zoom suits a ~10 km area on a 1400x900 map", 10 <= z <= 14, "z=%d" % z)

img = m.grab().toImage()
w, h = img.width(), img.height()
sample = [(int(w * fx), int(h * fy)) for fx, fy in ((0.12, 0.30), (0.88, 0.30), (0.50, 0.10), (0.30, 0.80), (0.70, 0.55))]
vals = [brightness(img, x, y) for x, y in sample]
check("imagery is on screen (bright pixels, not the dark theme)", sum(v > 90 for v in vals) >= 4, str([int(v) for v in vals]))
check("the drawn state is reported", m._sat_drawn and m._tile_state[0] == len(hits) and m._tile_state[1] == 0, str(m._tile_state))
img.save(os.path.join(out, "satellite_on.png"))

# 2. the switch ---------------------------------------------------------------------------------------------------------
r = m._switch_rect()
check("the switch is shown on a big map", r is not None and 150 < r.width() < 200)
clicked = []
m.clicked.disconnect()                      # on the area page a map click starts the chosen method (and hides the window)
m.clicked.connect(lambda: clicked.append(1))
dark_pt = QPoint(int(r.left() + r.width() * 0.25), int(r.center().y()))
sat_pt = QPoint(int(r.left() + r.width() * 0.75), int(r.center().y()))
QTest.mouseClick(m, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, dark_pt)
pump(80)
check("left half switches to the dark map", not bm.enabled)
check("... and does not count as a map click", clicked == [])
check("the choice is saved", str(QSettings().value(bmod.SETTING)).lower() == "false")
img = m.grab().toImage()
vals = [brightness(img, x, y) for x, y in sample]
check("dark map: no imagery", sum(v > 90 for v in vals) == 0 and not m._sat_drawn, str([int(v) for v in vals]))
img.save(os.path.join(out, "satellite_off.png"))
n_before = len(server.tile_hits)
QTest.mouseClick(m, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, sat_pt)
pump(150)
check("right half switches back to satellite", bm.enabled and clicked == [])
img = m.grab().toImage()
vals = [brightness(img, x, y) for x, y in sample]
check("imagery returns from memory (no new requests)", sum(v > 90 for v in vals) >= 4 and len(server.tile_hits) == n_before, "%d -> %d" % (n_before, len(server.tile_hits)))
QTest.mouseClick(m, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPoint(40, 40))
check("a click elsewhere on the map still counts as a click", clicked == [1])

bm.attach(host.network_manager())
check("the saved choice survives a re-attach", bm.enabled)
QSettings().setValue(bmod.SETTING, "false")
bm.attach(host.network_manager())
check("... also when it was 'dark'", not bm.enabled)
bm.set_enabled(True)

# 3. map sizes -------------------------------------------------------------------------------------------------------------
small = FootprintMap(seed=3)
small.resize(300, 200)
small.configure(ring=poly.ring, caption="x")
small.show(); pump(60)
check("small map: no switch (too narrow) ", small._switch_rect() is None)
small.resize(700, 420); pump(30)
check("medium map: switch available", small._switch_rect() is not None)
small.show_decor = False
check("no switch without the decorations", small._switch_rect() is None)
small.show_decor = True
small.show_basemap_toggle = False
check("... or when the page turned it off", small._switch_rect() is None)
demo = FootprintMap(seed=3)
demo.resize(700, 420); demo.show(); pump(30)
check("demo picture (no real outline): no switch, no imagery", demo._switch_rect() is None and not demo._satellite_wanted())
small.close(); demo.close()

# 4. a failing tile server -----------------------------------------------------------------------------------------------
bm._tiles.clear(); bm._failed.clear()
bm.url = server.base + "/tiles/{z}/{y}/{x}?v=2"
server.tile_status = 404
server.tile_hits.clear()
m._invalidate()
ok = wait_for(lambda: m._tile_state[2] > 0 and m._tile_state[2] >= max(1, m._tile_state[0] // 2))
pump(150)
check("failed tiles are noticed", ok, str(m._tile_state))
check("nothing drawn, the dark map is still there", not m._sat_drawn)
img = m.grab().toImage()
img.save(os.path.join(out, "satellite_failed.png"))
n = len(server.tile_hits)
m._invalidate(); pump(300)
check("failed tiles are not hammered (retry only after a pause)", len(server.tile_hits) == n, "%d -> %d" % (n, len(server.tile_hits)))
bm._failed.clear()
server.tile_status = 200
m._invalidate()
ok = wait_for(lambda: m._sat_drawn and m._tile_state[1] == 0)
check("after the server recovers the imagery appears", ok, str(m._tile_state))

# 5. a tile that is not an image ---------------------------------------------------------------------------------------------
bm._tiles.clear(); bm._failed.clear()
bm.url = server.base + "/tiles/{z}/{y}/{x}?v=3"
server.tile_png = b"<html>blocked</html>"
m._invalidate()
ok = wait_for(lambda: m._tile_state[2] > 0)
check("an HTML answer is treated as a failed tile, not a crash", ok and not m._sat_drawn, str(m._tile_state))
server.tile_png = make_tile()

# 6. memory is bounded -------------------------------------------------------------------------------------------------------
bm._tiles.clear(); bm._failed.clear(); bm._pending.clear(); bm._replies.clear()
bm.url = server.base + "/tiles/{z}/{y}/{x}?v=4"
bmod.KEEP_TILES = 30                       # a small cap keeps the test quick; the logic is the same
want = bmod.KEEP_TILES + 30
server.tile_hits.clear()
for i in range(want):
    bm.tile(12, i, 7)
import gc  # noqa: E402
ok = wait_for(lambda: (gc.collect(), len(server.tile_hits) >= want and not bm._pending)[1], 20000)   # GC must not lose a reply
pump(100)
check("every requested tile arrived", ok and not bm._pending, "%d hits, %d pending" % (len(server.tile_hits), len(bm._pending)))
check("the tile memory is capped", 0 < len(bm._tiles) <= bmod.KEEP_TILES, str(len(bm._tiles)))

host.shutdown()
server.close()
QSettings().remove(bmod.SETTING)
print("%d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
