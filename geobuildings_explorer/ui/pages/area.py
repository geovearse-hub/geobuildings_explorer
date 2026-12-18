from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QComboBox, QGridLayout, QLineEdit, QPushButton, QWidget

from ...core import data, terms
from ...core.aoi import Aoi, parse_number
from ..footprint_map import FootprintMap
from ..theme import C, icon
from ..widgets import SectionCard, Tile, chip, hbox, label, set_chip, vbox
from .base import Page, fact
from ...core.i18n import tr

LTR = Qt.LayoutDirection.LeftToRight
PICKING = ("polygon", "rectangle")


class AreaPage(Page):
    def build(self):
        row = hbox(spacing=16)

        side = vbox(spacing=16)
        methods = SectionCard(tr("طريقة التحديد"), "area", tr("اختر كيف تريد تحديد حدود المنطقة"), C.TEAL)
        self.method_tiles = {}
        for key, title, hint, icon_name in data.AREA_METHODS:
            t = Tile(icon_name, title, hint)
            t.clicked.connect(lambda k=key: self._choose_method(k))
            methods.body.addWidget(t)
            self.method_tiles[key] = t
        side.addWidget(methods)

        presets = SectionCard(tr("مناطق جاهزة"), "pin", tr("ابدأ بإحدى هذه المناطق ثم عدّل حدودها"), C.GOOGLE)
        self.preset_rows = []
        for i, p in enumerate(data.PRESETS):
            trailing = label(tr("%.0f كم²") % p.area_km2, "small")
            trailing.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
            t = Tile("pin", p.name, p.region, C.GOOGLE, trailing, obj="Row")
            t.clicked.connect(lambda idx=i: self._choose_preset(idx))
            presets.body.addWidget(t)
            self.preset_rows.append(t)
        side.addWidget(presets)
        row.addLayout(side, 0)

        main = vbox(spacing=16)
        card = SectionCard(tr("لوحة الخريطة"), "map", tr("معاينة المنطقة المحددة"), C.MICROSOFT)
        self.method_chip = chip("", "teal")
        card.add_header_widget(self.method_chip)
        self.map = FootprintMap(seed=7)
        self.map.setMinimumHeight(430)
        self.map.setCursor(Qt.CursorShape.PointingHandCursor)
        self.map.setToolTip(tr("انقر لتنفيذ طريقة التحديد المختارة"))
        self.map.clicked.connect(self.run_method)
        card.body.addWidget(self.map, 1)
        main.addWidget(card, 1)

        bounds = SectionCard(tr("حدود المنطقة"), "crosshair", tr("درجات عشرية (WGS 84)"), C.TEAL)
        self.origin_chip = chip("", "info")
        bounds.add_header_widget(self.origin_chip)
        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(8)
        self.edits = {}
        for col, (key, caption) in enumerate((("north", tr("شمال")), ("east", tr("شرق")), ("south", tr("جنوب")), ("west", tr("غرب")))):
            grid.addWidget(label(caption, "small"), 0, col)
            e = QLineEdit()
            e.setLayoutDirection(LTR)
            e.setReadOnly(True)
            e.returnPressed.connect(self._apply_coordinates)
            grid.addWidget(e, 1, col)
            self.edits[key] = e
        bounds.body.addLayout(grid)

        self.coord_row = self._action_row(tr("تطبيق الإحداثيات"), "check", self._apply_coordinates)
        bounds.body.addWidget(self.coord_row)
        self.layer_row = hbox(spacing=8)
        self.layer_combo = QComboBox()
        self.layer_combo.setMinimumContentsLength(16)
        self.layer_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.layer_row.addWidget(self.layer_combo, 1)
        self.layer_apply = self._button(tr("استخدام الطبقة"), "layers", self._apply_layer)
        self.layer_row.addWidget(self.layer_apply)

        self.layer_widget = QWidget()
        self.layer_widget.setLayout(self.layer_row)
        bounds.body.addWidget(self.layer_widget)

        stats = hbox(spacing=10)
        f1, self.f_area = fact(tr("المساحة"))
        f2, self.f_perimeter = fact(tr("المحيط"))
        f3, self.f_center = fact(tr("المركز"), ltr=True)
        for f in (f1, f2, f3):
            stats.addWidget(f, 1)
        bounds.body.addLayout(stats)

        foot = hbox(spacing=10)
        self.size_chip = chip("", "success")
        foot.addWidget(self.size_chip)
        foot.addStretch(1)
        self.clear_btn = self._button(tr("مسح التحديد"), "refresh", self._clear, ghost=True)
        foot.addWidget(self.clear_btn)
        bounds.body.addLayout(foot)
        main.addWidget(bounds)
        row.addLayout(main, 1)
        self.root.addLayout(row)

    # ------------------------------------------------------------------ small builders
    @staticmethod
    def _button(text, icon_name, slot, ghost=False):
        b = QPushButton(text)
        b.setObjectName("Ghost" if ghost else "Secondary")
        b.setIcon(icon(icon_name, C.MUTE if ghost else C.TEAL_HI, 16))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.clicked.connect(lambda _=False: slot())
        return b

    def _action_row(self, text, icon_name, slot):
        w = QWidget()
        lay = hbox(spacing=8)
        w.setLayout(lay)
        lay.addStretch(1)
        lay.addWidget(self._button(text, icon_name, slot))
        return w

    # ------------------------------------------------------------------ user actions
    def _choose_method(self, key):
        self.session.set_method(key)
        if key in PICKING or key == "extent":
            self.run_method()
        elif key == "layer":
            self._reload_layers()

    def _choose_preset(self, index):
        self.session.set_area(index)
        self.host.show_aoi(self.session.current_aoi(), zoom=True)

    def run_method(self):
        """Run the selected method: draw, take the extent, use a layer, or read typed coordinates."""
        method = self.session.area_method
        if method in PICKING:
            self.shell.begin_pick(method)
        elif method == "extent":
            aoi = self.host.canvas_extent_aoi()
            if aoi is None:
                self.notify(terms.MAP_TOOL_NEEDS_QGIS, "warning")
            else:
                self.apply_aoi(aoi, zoom=False)
        elif method == "layer":
            self._reload_layers()
            self._apply_layer()
        else:
            self._apply_coordinates()

    def _reload_layers(self):
        current = self.layer_combo.currentData()
        self.layer_combo.clear()
        for layer_id, name in self.host.polygon_layers():
            self.layer_combo.addItem(name, layer_id)
        i = self.layer_combo.findData(current)
        if i >= 0:
            self.layer_combo.setCurrentIndex(i)

    def _apply_layer(self):
        if self.layer_combo.count() == 0:
            self._reload_layers()
        if self.layer_combo.count() == 0:
            self.notify(terms.NO_POLYGON_LAYERS if self.host.available else terms.MAP_TOOL_NEEDS_QGIS, "warning")
            return
        aoi, problem = self.host.aoi_from_layer(self.layer_combo.currentData())
        if aoi is None:
            self.notify(problem or terms.LAYER_EMPTY, "warning")
        else:
            self.apply_aoi(aoi)

    def _apply_coordinates(self):
        vals = {k: parse_number(e.text()) for k, e in self.edits.items()}
        if any(v is None for v in vals.values()) or not (vals["west"] < vals["east"] and vals["south"] < vals["north"]):
            self.notify(terms.COORDS_INVALID, "warning")
            return
        self.apply_aoi(Aoi.from_bbox(vals["west"], vals["south"], vals["east"], vals["north"], "coordinates"))

    def apply_aoi(self, aoi, zoom=True):
        problem = aoi.validate()
        if problem:
            self.notify(problem, "warning")
            return
        self.session.set_custom_aoi(aoi)
        self.host.show_aoi(aoi, zoom=zoom)
        self.notify(terms.AOI_TOO_LARGE if aoi.too_large else terms.AOI_SET, "warning" if aoi.too_large else "success")

    def _clear(self):
        if self.session.custom_area is None:
            return
        self.session.clear_custom_aoi()
        self.host.show_aoi(self.session.current_aoi(), zoom=False)
        self.notify(terms.AOI_CLEARED, "info")

    # ------------------------------------------------------------------ view
    def refresh(self):
        s = self.session
        a = s.area
        custom = s.custom_area is not None
        for key, t in self.method_tiles.items():
            t.set_selected(key == s.area_method)
        for i, t in enumerate(self.preset_rows):
            t.set_selected(i == s.area_index and not custom)
        title = next(m[1] for m in data.AREA_METHODS if m[0] == s.area_method)
        self.method_chip.setText(tr(title))
        editing = s.area_method == "coordinates"
        vals = {"west": a.west, "south": a.south, "east": a.east, "north": a.north}
        for k, v in vals.items():
            if not (editing and self.edits[k].hasFocus()):
                self.edits[k].setText("%.5f" % v)
            self.edits[k].setReadOnly(not editing)
        self.coord_row.setVisible(editing)
        self.layer_widget.setVisible(s.area_method == "layer")
        self.f_area.setText(tr("%.1f كم²") % a.area_km2)
        self.f_perimeter.setText(tr("%.1f كم") % a.perimeter_km)
        self.f_center.setText(a.center_text)
        self.origin_chip.setText(tr("منطقة مخصصة") if custom else tr("منطقة جاهزة"))
        set_chip(self.origin_chip, self.origin_chip.text(), "teal" if custom else "info")
        big = a.area_km2 > 2500
        set_chip(self.size_chip, tr("حجم كبير: قد يطول الاستخراج") if big else tr("حجم مناسب للاستخراج"), "warning" if big else "success")
        self.clear_btn.setVisible(custom)
        self.map.set_footprints(s.footprints())
        self.map.configure(seed=a.seed, width_km=a.width_km, caption=a.name, ring=s.map_ring())
