"""Palette, fonts, icon renderer and the global style sheet (applied to the plugin window only)."""
from __future__ import annotations

import os
import re

from qgis.PyQt.QtCore import QByteArray, QRectF, Qt
from qgis.PyQt.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPixmap
from qgis.PyQt.QtSvg import QSvgRenderer

from .icons_data import PATHS

PLUGIN_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RES_DIR = os.path.join(PLUGIN_DIR, "resources")
FONT_FAMILY = "IBM Plex Sans Arabic"


class C:
    INK = "#050B1A"
    NAVY = "#0A1530"
    CARD = "#102246"
    CARD_HI = "#15294F"
    LINE = "#223B6B"
    TEAL = "#1FD1C0"
    TEAL_HI = "#5CEBDD"
    TEAL_LO = "#0E8F89"
    TEXT = "#EAF1FF"
    MUTE = "#8196BC"
    MICROSOFT = "#5BA8FF"
    GOOGLE = "#F5B547"
    OSM = "#86D06B"
    OVERTURE = "#B58CFF"
    SUCCESS = "#3DDC97"
    WARNING = "#F5B547"
    DANGER = "#FF6B7A"
    HERO_A = "#0E234A"
    HERO_B = "#081633"
    CANAL = "#0A2B52"
    CANAL_EDGE = "#1B5586"


SOURCE_COLOR = {"microsoft": C.MICROSOFT, "google": C.GOOGLE, "osm": C.OSM, "overture": C.OVERTURE}
TONE_COLOR = {
    "teal": C.TEAL, "success": C.SUCCESS, "warning": C.WARNING, "danger": C.DANGER,
    "info": C.MICROSOFT, "mute": C.MUTE,
}


def qc(hex_color: str, alpha: int = 255) -> QColor:
    color = QColor(hex_color)
    color.setAlpha(alpha)
    return color


def rgba(hex_color: str, alpha: float) -> str:
    c = QColor(hex_color)
    return "rgba(%d,%d,%d,%.2f)" % (c.red(), c.green(), c.blue(), alpha)


# --------------------------------------------------------------------------- fonts
_fonts_loaded = False
WEIGHTS = {"regular": QFont.Weight.Normal, "semi": QFont.Weight.DemiBold, "bold": QFont.Weight.Bold}


def load_fonts() -> None:
    global _fonts_loaded
    if _fonts_loaded:
        return
    folder = os.path.join(RES_DIR, "fonts")
    for name in sorted(os.listdir(folder)):
        if name.lower().endswith(".ttf"):
            QFontDatabase.addApplicationFont(os.path.join(folder, name))
    _fonts_loaded = True


def font(px: int, weight: str = "regular") -> QFont:
    f = QFont(FONT_FAMILY)
    f.setPixelSize(px)
    f.setWeight(WEIGHTS[weight])
    return f


# --------------------------------------------------------------------------- icons
_FILLED = {"play", "stop", "pause"}
_pixmaps: dict = {}


def icon_pixmap(name: str, color: str = C.TEXT, size: int = 20, stroke: float = 1.75) -> QPixmap:
    key = (name, color, size, stroke)
    cached = _pixmaps.get(key)
    if cached is not None:
        return cached
    dpr = 2.0
    fill = color if name in _FILLED else "none"
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="%s" stroke="%s" '
        'stroke-width="%s" stroke-linecap="round" stroke-linejoin="round"><path d="%s"/></svg>'
        % (fill, color, stroke, PATHS[name])
    )
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.GlobalColor.transparent)
    pm.setDevicePixelRatio(dpr)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size, size))
    painter.end()
    _pixmaps[key] = pm
    return pm


def icon(name: str, color: str = C.TEXT, size: int = 20) -> QIcon:
    return QIcon(icon_pixmap(name, color, size))


# --------------------------------------------------------------------------- style sheet
def _res(name: str) -> str:
    return os.path.join(RES_DIR, name).replace("\\", "/")


_QSS = """
QWidget#Root { background: @INK; }
QWidget { font-size: 14px; }
QLabel { color: @TEXT; background: transparent; }
QLabel[role="title"] { font-size: 26px; font-weight: 700; }
QLabel[role="h2"] { font-size: 17px; font-weight: 600; }
QLabel[role="h3"] { font-size: 15px; font-weight: 600; }
QLabel[role="num"] { font-size: 28px; font-weight: 700; }
QLabel[role="muted"] { color: @MUTE; }
QLabel[role="small"] { color: @MUTE; font-size: 12px; }
QLabel[role="teal"] { color: @TEAL_HI; font-weight: 600; }
QLabel[role="mono"] { color: @TEXT; font-size: 13px; }

QFrame#Sidebar { background: @NAVY; border: none; border-left: 1px solid @LINE; }
QFrame#Header { background: @NAVY; border: none; border-bottom: 1px solid @LINE; }
QFrame#ActionBar { background: @NAVY; border: none; border-top: 1px solid @LINE; }
QFrame#Footer { background: @INK; border: none; border-top: 1px solid @LINE; }

QFrame#Card { background: @CARD; border: 1px solid @LINE; border-radius: 16px; }
QFrame#Hero { border: 1px solid @LINE; border-radius: 20px;
  background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 @HERO_A, stop:1 @HERO_B); }
QFrame#Inset { background: @NAVY; border: 1px solid @LINE; border-radius: 12px; }
QFrame#Divider { background: @LINE; border: none; min-height: 1px; max-height: 1px; }
QFrame#Tile { background: @NAVY; border: 1px solid @LINE; border-radius: 12px; }
QFrame#Tile:hover { background: @CARD_HI; border-color: @MUTE; }
QFrame#Tile[selected="true"] { background: RGBA_TEAL_10; border: 1px solid @TEAL; }
QFrame#Row { background: transparent; border: none; border-radius: 10px; }
QFrame#Row:hover { background: RGBA_WHITE_04; }
QFrame#Row[selected="true"] { background: RGBA_TEAL_10; }
QFrame#SourceCard { background: @CARD; border: 1px solid @LINE; border-radius: 16px; }
QFrame#SourceCard[active="false"] { background: @NAVY; }

QLabel[chip] { border-radius: 11px; padding: 2px 10px; font-size: 12px; font-weight: 600; }
@CHIPS

QPushButton { font-weight: 600; border-radius: 10px; padding: 0 18px; min-height: 42px; }
QPushButton#Primary { background: @TEAL; color: @INK; border: 1px solid @TEAL; }
QPushButton#Primary:hover { background: @TEAL_HI; border-color: @TEAL_HI; }
QPushButton#Primary:pressed { background: @TEAL_LO; color: @TEXT; }
QPushButton#Secondary { background: @CARD; color: @TEXT; border: 1px solid @LINE; }
QPushButton#Secondary:hover { background: @CARD_HI; border-color: @MUTE; }
QPushButton#Danger { background: transparent; color: @DANGER; border: 1px solid RGBA_DANGER_45; }
QPushButton#Danger:hover { background: RGBA_DANGER_12; border-color: @DANGER; }
QPushButton#Ghost { background: transparent; color: @MUTE; border: 1px solid @LINE; min-height: 34px; padding: 0 14px; }
QPushButton#Ghost:hover { color: @TEXT; border-color: @MUTE; }
QPushButton:disabled, QPushButton#Primary:disabled, QPushButton#Secondary:disabled, QPushButton#Danger:disabled,
QPushButton#Ghost:disabled { background: @NAVY; color: RGBA_MUTE_55; border: 1px solid @LINE; }
QPushButton:focus { outline: none; }

QLineEdit, QSpinBox, QDoubleSpinBox { background: @NAVY; color: @TEXT; border: 1px solid @LINE;
  border-radius: 10px; padding: 7px 12px; min-height: 22px; selection-background-color: @TEAL_LO; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border: 1px solid @TEAL; }
QLineEdit:read-only { color: @MUTE; }

QComboBox { background: @NAVY; color: @TEXT; border: 1px solid @LINE; border-radius: 10px;
  padding: 7px 12px; min-height: 22px; }
QComboBox:hover { border-color: @MUTE; }
QComboBox::drop-down { border: none; width: 30px; subcontrol-origin: padding; subcontrol-position: center right; }
QComboBox::down-arrow { image: url("@CHEVRON"); width: 14px; height: 14px; }
QComboBox QAbstractItemView { background: @CARD; color: @TEXT; border: 1px solid @LINE; border-radius: 8px;
  selection-background-color: @TEAL_LO; selection-color: @TEXT; padding: 4px; outline: none; }

QSlider::groove:horizontal { height: 6px; background: @LINE; border-radius: 3px; }
QSlider::sub-page:horizontal { background: @TEAL; border-radius: 3px; }
QSlider::add-page:horizontal { background: @LINE; border-radius: 3px; }
QSlider::handle:horizontal { background: @TEXT; border: 3px solid @TEAL; width: 14px; height: 14px;
  margin: -9px 0; border-radius: 10px; }
QSlider::handle:horizontal:hover { background: @TEAL_HI; }

QScrollArea { background: transparent; border: none; }
QScrollArea > QWidget > QWidget { background: transparent; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: @LINE; border-radius: 4px; min-height: 40px; }
QScrollBar::handle:vertical:hover { background: @MUTE; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: @LINE; border-radius: 4px; min-width: 40px; }

QTableWidget { background: transparent; color: @TEXT; border: none; gridline-color: transparent;
  selection-background-color: RGBA_TEAL_14; selection-color: @TEXT; outline: none; }
QTableWidget::item { padding: 4px 10px; border-bottom: 1px solid RGBA_LINE_60; }
QHeaderView { background: transparent; }
QHeaderView::section { background: @NAVY; color: @MUTE; border: none; border-bottom: 1px solid @LINE;
  padding: 9px 10px; font-weight: 600; font-size: 12px; }
QToolTip { background: @CARD; color: @TEXT; border: 1px solid @LINE; padding: 5px 8px; border-radius: 6px; }
"""


def build_qss() -> str:
    chips = []
    for tone, color in TONE_COLOR.items():
        chips.append(
            'QLabel[chip="%s"] { color: %s; background: %s; border: 1px solid %s; }'
            % (tone, color, rgba(color, 0.14), rgba(color, 0.38))
        )
    qss = _QSS.replace("@CHIPS", "\n".join(chips))
    named = {
        "RGBA_TEAL_10": rgba(C.TEAL, 0.10), "RGBA_TEAL_14": rgba(C.TEAL, 0.16),
        "RGBA_WHITE_04": "rgba(255,255,255,0.04)", "RGBA_DANGER_45": rgba(C.DANGER, 0.45),
        "RGBA_DANGER_12": rgba(C.DANGER, 0.12), "RGBA_MUTE_55": rgba(C.MUTE, 0.55),
        "RGBA_LINE_60": rgba(C.LINE, 0.6),
    }
    for key, value in named.items():
        qss = qss.replace(key, value)
    qss = qss.replace("@CHEVRON", _res("chevron-down.png"))
    values = {k: v for k, v in vars(C).items() if not k.startswith("_")}
    return re.sub(r"@([A-Z_]+)", lambda m: values.get(m.group(1), m.group(0)), qss)
