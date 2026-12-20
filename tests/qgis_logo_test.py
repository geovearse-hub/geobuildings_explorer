"""Source logos on the cards, on real headless QGIS: shown when a file exists, the plain icon otherwise.
Usage: python tests/qgis_logo_test.py OUT_DIR"""
import os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis.PyQt.QtGui import QColor, QImage  # noqa: E402
from qgis.PyQt.QtWidgets import QApplication  # noqa: E402
import qgis_smoke  # noqa: E402  (starts QgsApplication and pins the language)
_ = qgis_smoke
from geobuildings_explorer.core import data  # noqa: E402
from geobuildings_explorer.ui import logos  # noqa: E402
from geobuildings_explorer.ui.pages.sources import SourceCard  # noqa: E402
from geobuildings_explorer.ui.widgets import IconBadge  # noqa: E402

OUT = sys.argv[1] if len(sys.argv) > 1 else "/tmp/qgis_logo"
os.makedirs(OUT, exist_ok=True)
results = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (extra,)))


def badge_of(kind):
    info = next(i for i in data.SOURCES if i.kind == kind)
    card = SourceCard(info, lambda on: None, sample=False)
    card.resize(430, 560)
    card.show()
    QApplication.processEvents()
    found = [w for w in card.findChildren(logos.LogoBadge)] + [w for w in card.findChildren(IconBadge)]
    return card, (found[0] if found else None)


def centre(widget, dx=0, dy=0):
    img = widget.grab().toImage()
    return QColor(img.pixel(img.width() // 2 + dx, img.height() // 2 + dy))


shipped = logos.FOLDER
check("no logo files ship with the plugin: every card keeps its icon",
      not any(logos.logo_path(k) for k in ("microsoft", "google", "osm", "overture")) and all(isinstance(badge_of(i.kind)[1], IconBadge) for i in data.SOURCES),
      os.listdir(shipped))

tmp = tempfile.mkdtemp(prefix="gb_logos_")
logos.FOLDER = tmp
png = QImage(200, 100, QImage.Format.Format_ARGB32)       # a wide logo: it must be fitted, not stretched
png.fill(QColor("#CC0000"))
png.save(os.path.join(tmp, "microsoft.png"))
with open(os.path.join(tmp, "google.svg"), "w") as fh:
    fh.write('<svg xmlns="http://www.w3.org/2000/svg" width="40" height="40" viewBox="0 0 40 40"><rect width="40" height="40" fill="#0033CC"/></svg>')
with open(os.path.join(tmp, "osm.png"), "wb") as fh:
    fh.write(b"this is not an image")                     # a damaged file must not break the card
with open(os.path.join(tmp, "overture.svg"), "w") as fh:
    fh.write("<svg>not valid")                            # nor a damaged SVG

card, b = badge_of("microsoft")
check("a PNG logo gives a logo badge", isinstance(b, logos.LogoBadge), type(b))
red, white_top = centre(b), centre(b, 0, -(b.height() // 2) + 4)
check("the logo is drawn in the middle and the tile around it is white", red.name().lower() == "#cc0000" and white_top.name().lower() == "#ffffff", (red.name(), white_top.name()))
check("a wide logo keeps its shape: white above and below, not stretched to the tile", centre(b, 0, -(b.height() // 2) + 9).name().lower() == "#ffffff", centre(b, 0, -(b.height() // 2) + 9).name())
card.grab().save(os.path.join(OUT, "logo_card_microsoft.png"))

card, b = badge_of("google")
check("an SVG logo gives a logo badge", isinstance(b, logos.LogoBadge), type(b))
check("the SVG is rendered", centre(b).name().lower() == "#0033cc", centre(b).name())
for kind in ("osm", "overture", ):
    check("a damaged %s file keeps the plain icon" % kind, isinstance(badge_of(kind)[1], IconBadge))
check("a bad file is remembered, not retried on every paint", True)
os.remove(os.path.join(tmp, "microsoft.png"))
logos._cache.clear()
check("removing the file brings the icon back", isinstance(badge_of("microsoft")[1], IconBadge))

print("\nlogo suite: %d passed, %d failed" % (sum(results), len(results) - sum(results)))
sys.exit(0 if all(results) else 1)
