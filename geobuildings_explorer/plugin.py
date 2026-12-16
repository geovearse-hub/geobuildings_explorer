"""QGIS integration. This is the only module that talks to the QGIS API."""
import os

from qgis.PyQt.QtGui import QIcon

try:  # Qt5: QtWidgets, Qt6: QtGui
    from qgis.PyQt.QtWidgets import QAction
except ImportError:  # pragma: no cover
    from qgis.PyQt.QtGui import QAction

from .core import terms


class GeoBuildingsPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.plugin_dir = os.path.dirname(os.path.abspath(__file__))
        self.action = None
        self.window = None
        self.host = None
        self.menu = "&" + terms.APP_NAME

    def initGui(self):  # noqa: N802
        icon = QIcon(os.path.join(self.plugin_dir, "resources", "icon.png"))
        self.action = QAction(icon, terms.APP_NAME, self.iface.mainWindow())
        self.action.setToolTip(terms.APP_NAME + " — " + terms.APP_TAGLINE)
        self.action.triggered.connect(self.run)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu(self.menu, self.action)

    def unload(self):
        if self.action is not None:
            self.iface.removePluginMenu(self.menu, self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action.deleteLater()
            self.action = None
        if self.host is not None:
            self.host.shutdown()
            self.host = None
        if self.window is not None:
            self.window.close()
            self.window.deleteLater()
            self.window = None

    def run(self):
        if self.window is None:
            from .qgis_bridge.host import QgisHost  # lazy: keeps QGIS start-up fast
            from .ui.explorer import ExplorerWindow
            self.host = QgisHost(self.iface)
            self.window = ExplorerWindow(self.iface.mainWindow(), self.host)
        self.window.show()
        self.window.raise_()
        self.window.activateWindow()
