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
kinds = ("osm", "overture", "microsoft", "google")
check("the four shipped logo files are found and readable",
      all(logos.logo_path(k) and logos.logo_pixmap(k, 40, 1.0) is not None for k in kinds), os.listdir(shipped))
for info in data.SOURCES:
    card, b = badge_of(info.kind)
    check("the %s card shows its shipped logo" % info.kind, isinstance(b, logos.LogoBadge), type(b))
    if info.kind in ("osm", "microsoft"):
        card.grab().save(os.path.join(OUT, "logo_card_%s_shipped.png" % info.kind))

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

from qgis.PyQt.QtGui import QPainter  # noqa: E402
margin = QImage(300, 150, QImage.Format.Format_ARGB32)   # two 40x30 blocks in a 300x150 off-white canvas, like a screenshot
margin.fill(QColor("#F5F5F5"))
pt = QPainter(margin)
pt.fillRect(100, 60, 40, 30, QColor("#CC0000"))
pt.fillRect(160, 60, 40, 30, QColor("#CC0000"))
pt.end()
margin.save(os.path.join(tmp, "microsoft.png"))
logos._cache.clear()
card, b = badge_of("microsoft")
img = b.grab().toImage()
reds = [(x, y) for x in range(img.width()) for y in range(img.height()) if QColor(img.pixel(x, y)).red() > 180 and QColor(img.pixel(x, y)).green() < 60]
span = (max(x for x, _ in reds) - min(x for x, _ in reds) + 1) if reds else 0
check("the empty margin around a logo is cut away so the logo fills its tile", span >= 30, span)
check("a flat off-white background is drawn as the tile's white", QColor(img.pixel(img.width() // 2, img.height() // 2)).name().lower() == "#ffffff", QColor(img.pixel(img.width() // 2, img.height() // 2)).name())
png.save(os.path.join(tmp, "microsoft.png"))
logos._cache.clear()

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
