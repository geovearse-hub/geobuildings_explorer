"""Behaviour checks for the shell (no QGIS needed). Usage: GB_QT=5|6 python tests/behavior.py"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "shim"))
sys.path.insert(0, os.path.join(HERE, ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from qgis.PyQt.QtGui import QDesktopServices  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402

from geobuildings_explorer.core import terms  # noqa: E402
from geobuildings_explorer.ui import explorer as ex  # noqa: E402

app = QApplication([])
w = ex.ExplorerWindow()
w.show()
app.processEvents()
ok = []


def check(name, cond):
    ok.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name)


toast = lambda: w.toast_widget._text.text()  # noqa: E731
check("starts on dashboard", w.current_key == "dashboard")
check("start disabled / stop enabled while processing", not w.btn_start.isEnabled() and w.btn_stop.isEnabled())
check("processing badge shows percent", w.nav_buttons[4]._badge == "56%")
check("sources badge 3/4 (Overture is real-data only, off in the demo)", w.nav_buttons[2]._badge == "3/4")

w.btn_stop.click()
check("stop -> not processing", not w.session.processing)
check("stop toast", toast() == terms.PREVIEW_STOPPED)
check("stop swaps enabled state", w.btn_start.isEnabled() and not w.btn_stop.isEnabled())
check("badge shows stopped", w.nav_buttons[4]._badge == terms.STATUS_STOPPED)

w.btn_start.click()
check("start -> processing page", w.current_key == "processing" and w.session.processing)
check("start toast", toast() == terms.PREVIEW_NO_EXTRACTION)

w.btn_area.click()
check("select area navigates", w.current_key == "area")
w.btn_area.click()
check("select area again outside QGIS -> needs-QGIS toast", toast() == terms.MAP_TOOL_NEEDS_QGIS)

w.btn_export.click()
check("export navigates", w.current_key == "export")
w.btn_export.click()
check("export again -> not yet toast", toast() == terms.EXPORT_NEEDS_QGIS)

w.btn_view.click()
check("view results -> preview", w.current_key == "preview")

w.nav_buttons[2].click()
check("nav click switches page", w.current_key == "sources")
w.pages["sources"].cards["google"].switch.click()
check("toggle source -> badge 2/4", w.nav_buttons[2]._badge == "2/4")
check("toggle source -> dashboard count", w.pages["dashboard"].c_sources.value.text() == "2 من 4")

w.session.set_area(1)
check("area preset propagates", w.pages["dashboard"].area_name.text() == "الإسكندرية، وسط المدينة" and w.side_area.text() == "الإسكندرية، وسط المدينة")

w.session.set_setting("min_area", 40)
w.pages["settings"]._reset()
check("settings reset restores slider", w.pages["settings"]._sync and w.session.settings["min_area"] == 15)
check("settings reset toast", toast() == terms.SETTINGS_RESET)

opened = []
QDesktopServices.openUrl = staticmethod(lambda url: opened.append(url.toString()) or True)
w._open_link(terms.DEVELOPER_URL)
check("developer link opens linkedin", opened == [terms.DEVELOPER_URL])
QDesktopServices.openUrl = staticmethod(lambda url: False)
w._open_link(terms.DEVELOPER_URL)
check("link failure toast", toast() == terms.LINK_FAILED)

print("%d/%d passed" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
