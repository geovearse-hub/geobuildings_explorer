"""English / Arabic interface checks (no QGIS needed). Usage: GB_QT=5|6 python tests/i18n_ui.py [screenshot-dir]"""
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "shim"))
sys.path.insert(0, os.path.join(HERE, ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["XDG_CONFIG_HOME"] = tempfile.mkdtemp()      # the saved language choice must not touch the real profile

from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import (QAbstractButton, QApplication, QComboBox, QLabel, QTableWidget, QWidget)  # noqa: E402

from geobuildings_explorer.core import data, i18n, terms  # noqa: E402
from geobuildings_explorer.ui import explorer as ex, language  # noqa: E402
from geobuildings_explorer.ui.charts import BarChart, DonutChart, RingProgress  # noqa: E402
from geobuildings_explorer.ui.footprint_map import FootprintMap  # noqa: E402
from geobuildings_explorer.ui.widgets import NavButton  # noqa: E402

SHOTS = sys.argv[1] if len(sys.argv) > 1 else ""
AR = re.compile(r"[\u0600-\u06FF]")
app = QApplication([])
ok = []


def check(name, cond, extra=""):
    ok.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  " + str(extra)))


def pump(n=3):
    for _ in range(n):
        app.processEvents()


def settle(ms=350):
    """Lets the page-change fade finish so a screenshot shows the page at full strength."""
    from qgis.PyQt.QtCore import QEventLoop, QTimer
    loop = QEventLoop()
    QTimer.singleShot(ms, loop.quit)
    loop.exec() if hasattr(loop, "exec") else loop.exec_()


def texts(root):
    """Every piece of text the person can read inside `root`, painted widgets included."""
    out = []
    for w in [root] + root.findChildren(QWidget):
        if isinstance(w, QLabel):
            out.append(w.text())
        if isinstance(w, QAbstractButton):
            out.append(w.text())
        if isinstance(w, NavButton):
            out += [w._title, w._badge]
        if isinstance(w, QComboBox):
            out += [w.itemText(i) for i in range(w.count())]
        if isinstance(w, QTableWidget):
            out += [w.horizontalHeaderItem(c).text() for c in range(w.columnCount())]
            out += [w.item(r, c).text() for r in range(w.rowCount()) for c in range(w.columnCount()) if w.item(r, c)]
        if isinstance(w, DonutChart):
            out += [n for n, _v, _c in w.segments] + [w.center, w.caption]
        if isinstance(w, RingProgress):
            out.append(w._caption)
        if isinstance(w, BarChart):
            out += [n for n, _v in w.items]
        if isinstance(w, FootprintMap):
            out.append(w.caption)
        out.append(w.toolTip())
    return [t for t in out if t]


def arabic_in(root, allowed=("العربية",)):
    return sorted({t for t in texts(root) if AR.search(t) and t not in allowed})


w = ex.ExplorerWindow()
w.resize(1400, 880)
w.show()
pump()
session = w.session
check("starts in Arabic, right to left", i18n.language() == "ar" and w.layoutDirection() == Qt.LayoutDirection.RightToLeft)
ar_title = w.page_title.text()

# --- one header button flips the language (it names the language it switches to)
w.go("settings")
check("header button names the other language", w.lang_btn.text() == "English")
check("no language card on the settings page", not [t for t in texts(w.pages["settings"]) if t in ("English", "تلقائي (لغة QGIS)")])
w.pages["settings"].session.set_setting("min_area", 20)
w.lang_btn.click()
pump()
check("english: language switched, same session", i18n.language() == "en" and w.session is session)
check("english: window is left to right, sidebar on the left", w.layoutDirection() == Qt.LayoutDirection.LeftToRight
      and w.nav_buttons[0].mapTo(w, w.nav_buttons[0].rect().topLeft()).x() < w.width() / 3)
check("english: the page stays on settings and settings survive", w.current_key == "settings" and session.settings["min_area"] == 20)
check("english: choice saved", language.saved_choice() == "en")
check("english: header and window title", w.page_title.text() == "Extraction settings" and w.windowTitle().endswith("Geographic building explorer"), (w.page_title.text(), w.windowTitle()))
check("english: the button now offers Arabic", w.lang_btn.text() == "العربية")
check("english: settings page is rebuilt with the stored value", w.pages["settings"].session.settings["min_area"] == 20)

# --- no Arabic anywhere on any page (sample mode shows every table)
for key in [n[0] for n in ex.NAV]:
    w.go(key)
    pump()
    left = arabic_in(w)
    check("english: no Arabic text on the %s page" % key, not left, left[:6])
    if SHOTS:
        settle()
        os.makedirs(SHOTS, exist_ok=True)
        w.grab().save(os.path.join(SHOTS, "en_%s.png" % key))

# --- every fixed text, status and button in English
left = [name for name in terms._TEXTS if AR.search(getattr(terms, name))]
check("english: every fixed text (terms) is English", not left, left)
w.go("dashboard")
for btn in (w.btn_stop, w.btn_start, w.btn_view, w.btn_export, w.btn_area):
    if btn.isEnabled():
        btn.click()
        pump()
        check("english: toast after %s" % btn.text(), not AR.search(w.toast_widget._text.text()), w.toast_widget._text.text())
w.go("dashboard")
check("english: sample data tables translated",
      data.PRESETS[1].name == "Alexandria, city center" and data.RECORDS[4][4] == "تجاري" and i18n.tr(data.RECORDS[4][4]) == "Commercial")

# --- back to Arabic with the same button
w.go("settings")
w.lang_btn.click()
pump()
check("arabic: switched back, button offers English again", w.lang_btn.text() == "English")
check("arabic: switched back, right to left", i18n.language() == "ar" and w.layoutDirection() == Qt.LayoutDirection.RightToLeft
      and w.page_title.text() == "إعدادات الاستخراج" and language.saved_choice() == "ar")
for key in [n[0] for n in ex.NAV]:
    w.go(key)
    pump()
    check("arabic: no English sentence leaks on the %s page" % key, not [t for t in texts(w) if re.search(r"[A-Za-z]{3,} [a-z]{3,} [a-z]{3,}", t)
                                                                      and not re.search(r"https?://|QGIS|OpenStreetMap|Microsoft|Google|GeoPackage|Shapefile|GeoJSON|Geodatabase", t)],
          [t for t in texts(w) if re.search(r"[A-Za-z]{3,} [a-z]{3,} [a-z]{3,}", t)][:4])

# --- choosing automatic follows the QGIS language
check("auto: Arabic QGIS gives Arabic, other languages give English",
      language.resolve("auto", "ar_EG") == "ar" and language.resolve("auto", "en_US") == "en" and language.resolve("auto", "de") == "en"
      and language.resolve("ar", "en_US") == "ar" and language.resolve("en", "ar_EG") == "en")
w.set_language("auto")      # no QGIS here: the system language of this machine decides, whichever it is
pump()
check("auto: saved, and the window matches the resolved language", language.saved_choice() == "auto"
      and (w.layoutDirection() == Qt.LayoutDirection.RightToLeft) == i18n.is_rtl())
w.set_language("ar")
pump()
w.close()

print("i18n_ui: %d/%d passed" % (sum(ok), len(ok)))
sys.exit(0 if all(ok) else 1)
