import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QLineEdit, QPushButton

from ...core import data, terms
from ...core.data import fmt_int
from ..theme import C, icon
from ..widgets import CheckBox, SectionCard, Tile, chip, clear_layout, divider, hbox, label, rtl_text, vbox
from .base import Page, choose_save_path, fact

LTR = Qt.LayoutDirection.LeftToRight
EXT = {"gpkg": ".gpkg", "shp": ".shp", "geojson": ".geojson", "csv": ".csv", "gdb": ".gdb"}
BYTES_PER_BUILDING = {"gpkg": 520, "shp": 480, "geojson": 1000, "csv": 110, "gdb": 420}
FILTER = {"gpkg": "GeoPackage (*.gpkg)", "shp": "Shapefile (*.shp)", "geojson": "GeoJSON (*.geojson)",
          "csv": "CSV (*.csv)", "gdb": "File Geodatabase (*.gdb)"}


def _size_text(count: int, fmt: str) -> str:
    mb = count * BYTES_PER_BUILDING[fmt] / 1e6
    return "نحو %.1f ميغابايت" % mb if mb >= 0.1 else "أقل من 0.1 ميغابايت"


class ExportPage(Page):
    def build(self):
        row = hbox(spacing=16)
        available = self.host.export_formats()

        formats = SectionCard("صيغة الإخراج", "export", "اختر الصيغة التي تناسب برنامجك", C.TEAL)
        self.tiles = {}
        for key, name, ext, desc, size, icon_name in data.EXPORT_FORMATS:
            if key not in available:
                continue
            trailing = chip("موصى به", "teal") if key == "gpkg" else (label(size, "small") if self.session.sample else None)
            t = Tile(icon_name, "%s  (%s)" % (name, ext), desc, C.TEAL, trailing)
            t.clicked.connect(lambda k=key: self.session.set_export_format(k))
            formats.body.addWidget(t)
            self.tiles[key] = t
        if self.session.export_format not in self.tiles:
            self.session.export_format = next(iter(self.tiles), "gpkg")
        row.addWidget(formats, 6)

        right = vbox(spacing=16)
        dest = SectionCard("الوجهة", "folder", "مكان الحفظ واسم الطبقة", C.GOOGLE)
        dest.body.addWidget(label("مسار الملف", "h3"))
        pr = hbox(spacing=8)
        self.path = QLineEdit(self.session.settings["output_path"])
        self.path.setLayoutDirection(LTR)
        pr.addWidget(self.path, 1)
        browse = QPushButton("استعراض")
        browse.setObjectName("Secondary")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self._browse)
        pr.addWidget(browse)
        dest.body.addLayout(pr)
        dest.body.addWidget(label("اسم الطبقة", "h3"))
        self.layer = QLineEdit(self.session.settings["layer_name"])
        self.layer.setLayoutDirection(LTR)
        dest.body.addWidget(self.layer)
        dest.body.addWidget(divider())
        self.add_cb = CheckBox("إضافة الطبقة إلى مشروع QGIS بعد التصدير", True)
        dest.body.addWidget(self.add_cb)
        if self.session.sample:
            dest.body.addWidget(CheckBox("تضمين جدول الخصائص كاملاً", True))
        else:
            dest.body.addWidget(label("الحقول المصدَّرة تُحدَّد من صفحة «إعدادات الاستخراج».", "small", wrap=True))
        right.addWidget(dest)

        summary = SectionCard("ملخص التصدير", "check", None, C.SUCCESS)
        f1, self.f_format = fact("الصيغة")
        f2, self.f_count = fact("عدد المباني", "—", ltr=True)
        f3, self.f_size = fact("الحجم التقريبي")
        summary.body.addWidget(f1)
        pair = hbox(spacing=10)
        pair.addWidget(f2, 1)
        pair.addWidget(f3, 1)
        summary.body.addLayout(pair)
        btn = QPushButton("تصدير البيانات")
        btn.setObjectName("Primary")
        btn.setIcon(icon("export", C.INK, 18))
        btn.setMinimumHeight(48)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.do_export)
        summary.body.addWidget(btn)
        right.addWidget(summary)
        right.addStretch(1)
        row.addLayout(right, 5)
        self.root.addLayout(row)

        self.hist = SectionCard("عمليات التصدير السابقة", "clock", None, C.MICROSOFT)
        self._hist_key = None
        self.root.addWidget(self.hist)
        self._last_format = self.session.export_format

    # ------------------------------------------------------------------ actions
    def _browse(self):
        fmt = self.session.export_format
        path = choose_save_path(self, self.path.text(), "ملف الإخراج", FILTER[fmt])
        if path:
            self.path.setText(self._with_ext(path, fmt))

    @staticmethod
    def _with_ext(path: str, fmt: str) -> str:
        return path if path.lower().endswith(EXT[fmt]) else os.path.splitext(path)[0] + EXT[fmt]

    def do_export(self):
        s = self.session
        if not self.host.available:
            self.notify(terms.EXPORT_NEEDS_QGIS, "info")
            return
        result = s.job.result
        if result is None or not result.total:
            self.notify(terms.NO_RESULTS, "warning")
            return
        path = self.path.text().strip()
        if not path:
            self.notify(terms.PATH_REQUIRED, "warning")
            return
        fmt = s.export_format
        final, error = self.host.export_result(result, fmt, path, self.layer.text(), self._epsg(), dict(s.settings), self.add_cb.isChecked())
        if error:
            self.notify(error, "error")
            return
        icon_name = next(f[5] for f in data.EXPORT_FORMATS if f[0] == fmt)
        s.add_export(os.path.basename(final), "%s مبنى بصيغة %s" % (fmt_int(result.total), next(f[1] for f in data.EXPORT_FORMATS if f[0] == fmt)), icon_name)
        self.path.setText(final)
        self.notify(terms.EXPORT_DONE % os.path.basename(final), "success")

    def _epsg(self) -> int:
        from ...qgis_bridge.writer import EPSG
        return EPSG[self.session.settings["crs_index"]]

    def on_changed(self, key):
        if key == "settings:output_path":
            self.path.setText(self._with_ext(self.session.settings["output_path"], self.session.export_format))
        elif key == "settings:layer_name":
            self.layer.setText(self.session.settings["layer_name"])
        elif key == "settings":
            self.path.setText(self._with_ext(self.session.settings["output_path"], self.session.export_format))
            self.layer.setText(self.session.settings["layer_name"])
        super().on_changed(key)

    # ------------------------------------------------------------------ view
    def _sync_history(self):
        s = self.session
        rows = data.EXPORT_HISTORY if s.sample else s.exports
        if rows == self._hist_key:
            return
        self._hist_key = list(rows)
        clear_layout(self.hist.body)
        if not rows:
            self.hist.body.addWidget(label("لم تُصدَّر أي نتائج في هذه الجلسة بعد.", "muted"))
        for name, desc, when, icon_name in rows:
            t = Tile(icon_name, name, desc, C.MICROSOFT, label(when, "small"), obj="Row")
            t.setCursor(Qt.CursorShape.ArrowCursor)
            self.hist.body.addWidget(t)

    def refresh(self):
        s = self.session
        key = s.export_format
        for k, t in self.tiles.items():
            t.set_selected(k == key)
        fmt = next(f for f in data.EXPORT_FORMATS if f[0] == key)
        self.f_format.setText(rtl_text("%s (%s)" % (fmt[1], fmt[2])))
        if key != self._last_format:
            self._last_format = key
            self.path.setText(self._with_ext(self.path.text(), key))
        if s.sample:
            self.f_size.setText(fmt[4])
        else:
            res = s.job.result
            self.f_count.setText(fmt_int(res.total) if res else "—")
            self.f_size.setText(_size_text(res.total, key) if res else "—")
        self._sync_history()
