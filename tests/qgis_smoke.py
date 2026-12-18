"""Loads the plugin inside a real (headless) QGIS and takes a screenshot. Usage: python tests/qgis_smoke.py OUT_DIR"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
from qgis.core import Qgis, QgsApplication
from qgis.gui import QgsMapCanvas
from qgis.PyQt.QtWidgets import QMainWindow

import tempfile
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()           # the saved language choice must not touch a real profile
app = QgsApplication([], True)
QgsApplication.initQgis()
from qgis.PyQt.QtCore import QSettings  # noqa: E402
QSettings().setValue("GeoBuildingsExplorer/language", os.environ.get("GB_LANG", "ar"))   # the suites assert Arabic unless GB_LANG=en
print("QGIS", Qgis.version(), "| Qt", __import__("qgis.PyQt.QtCore", fromlist=["x"]).QT_VERSION_STR)


class Bar:
    def __init__(self): self.msgs = []
    def pushInfo(self, t, m): self.msgs.append(("info", t, m))
    def pushWarning(self, t, m): self.msgs.append(("warn", t, m))
    def pushSuccess(self, t, m): self.msgs.append(("ok", t, m))
    def clearWidgets(self): pass


class Iface:
    def __init__(self):
        self.win = QMainWindow(); self.canvas = QgsMapCanvas(self.win); self.bar = Bar(); self.log = []
    def mainWindow(self): return self.win
    def mapCanvas(self): return self.canvas
    def messageBar(self): return self.bar
    def addToolBarIcon(self, a): self.log.append("tb+")
    def removeToolBarIcon(self, a): self.log.append("tb-")
    def addPluginToMenu(self, m, a): self.log.append("menu+")
    def removePluginMenu(self, m, a): self.log.append("menu-")


if __name__ == "__main__":
    import geobuildings_explorer as pkg
    iface = Iface()
    plugin = pkg.classFactory(iface)
    plugin.initGui(); plugin.run()
    win = plugin.window
    win.resize(1400, 880); app.processEvents()
    out = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_smoke"
    os.makedirs(out, exist_ok=True)
    win.grab().save(os.path.join(out, "dashboard_real_qgis.png"))
    plugin.unload()
    print("smoke OK", iface.log)
