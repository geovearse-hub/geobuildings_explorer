from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QComboBox, QFrame, QGridLayout, QLineEdit, QPushButton

from ...core import data, terms
from ..theme import C, icon
from ..widgets import CheckBox, SectionCard, SettingRow, SliderRow, Switch, dim, divider, hbox, label, vbox
from .base import Page, choose_save_path

LTR = Qt.LayoutDirection.LeftToRight


class SettingsPage(Page):
    def build(self):
        self._sync = []
        top = hbox(spacing=12)
        top.addWidget(label("تُطبَّق هذه المعايير على المهمة التالية، ويمكنك إعادتها إلى قيمها الافتراضية في أي وقت.", "muted", wrap=True), 1)
        reset = QPushButton("إعادة الضبط")
        reset.setObjectName("Ghost")
        reset.setIcon(icon("refresh", C.MUTE, 16))
        reset.setCursor(Qt.CursorShape.PointingHandCursor)
        reset.clicked.connect(self._reset)
        top.addWidget(reset)
        self.root.addLayout(top)

        cols = hbox(spacing=16)
        right, left = vbox(spacing=16), vbox(spacing=16)

        limits = SectionCard("حدود المباني", "ruler", "استبعاد المضلعات التي لا تمثّل مباني حقيقية", C.TEAL)
        limits.body.addWidget(self._slider("min_area", "الحد الأدنى للمساحة", "تُستبعد المباني الأصغر من هذه المساحة.", 0, 100, 5, lambda v: "%d م²" % v))
        limits.body.addWidget(divider())
        limits.body.addWidget(self._slider("max_area", "الحد الأقصى للمساحة", "تُستبعد المضلعات الأكبر منها لأنها غالباً ليست مباني مفردة.", 500, 50000, 500, lambda v: "{:,} م²".format(v)))
        limits.body.addWidget(divider())
        conf = self._slider("min_conf", "الحد الأدنى للثقة", "ينطبق على مباني الذكاء الاصطناعي (Microsoft وGoogle)؛ القيم الأعلى تعني نتائج أدق وعدداً أقل.", 0.0, 1.0, 0.05, lambda v: "%.2f" % v)
        limits.body.addWidget(conf)
        right.addWidget(limits)

        merge = SectionCard("الدمج وإزالة التكرار", "layers", "كيف تُعامل المباني الموجودة في أكثر من مصدر", C.MICROSOFT)
        strategy = self._stacked("استراتيجية الدمج", "", self._combo("merge_index", data.MERGE_STRATEGIES))
        overlap = self._slider("overlap", "نسبة التداخل لاعتبار المبنى مكرراً", "إذا تداخل مضلعان من مصدرين بهذه النسبة أو أكثر يُعدّان مبنى واحداً.", 10, 100, 5, lambda v: "%d%%" % v)
        merge.body.addWidget(strategy)
        merge.body.addWidget(divider())
        merge.body.addWidget(overlap)
        right.addWidget(merge)
        right.addStretch(1)

        geom = SectionCard("جودة الهندسة", "hex", "تنظيف أشكال المضلعات المستخرجة", C.GOOGLE)
        geom.body.addWidget(SettingRow("تبسيط الهندسة", "تقليل عدد رؤوس المضلعات لتصغير حجم الملف.", self._switch("simplify")))
        geom.body.addWidget(divider())
        geom.body.addWidget(self._slider("tolerance", "تفاوت التبسيط", "أقصى انحراف مسموح به عن الشكل الأصلي.", 0.1, 3.0, 0.1, lambda v: "%.1f م" % v))
        geom.body.addWidget(divider())
        regularize = SettingRow("تقويم الزوايا", "تحويل الزوايا القريبة من 90° إلى زوايا قائمة.", self._switch("regularize"))
        geom.body.addWidget(regularize)
        left.addWidget(geom)

        out = SectionCard("المخرجات", "archive", "نظام الإحداثيات وموضع الحفظ وحقول الجدول", C.OSM)
        out.body.addWidget(self._stacked("نظام الإحداثيات", "", self._combo("crs_index", data.COORDINATE_SYSTEMS, ltr=True)))
        batch = self._stacked("حجم الدفعة", "عدد المباني في كل دفعة كتابة؛ الأكبر أسرع ويستهلك ذاكرة أكثر.", self._combo("batch_index", data.BATCH_SIZES))
        out.body.addWidget(batch)
        out.body.addWidget(divider())
        path_row = hbox(spacing=8)
        self.path_edit = self._line("output_path")
        path_row.addWidget(self.path_edit, 1)
        browse = QPushButton("استعراض")
        browse.setObjectName("Secondary")
        browse.setCursor(Qt.CursorShape.PointingHandCursor)
        browse.clicked.connect(self._browse)
        path_row.addWidget(browse)
        out.body.addWidget(label("ملف الإخراج (GeoPackage)", "h3"))
        out.body.addLayout(path_row)
        out.body.addWidget(label("اسم الطبقة", "h3"))
        out.body.addWidget(self._line("layer_name"))
        out.body.addWidget(divider())
        out.body.addWidget(label("الحقول المضافة إلى الجدول", "h3"))
        grid = QGridLayout()
        grid.setHorizontalSpacing(20)
        grid.setVerticalSpacing(6)
        fields = (("f_area", "المساحة"), ("f_perimeter", "المحيط"), ("f_conf", "درجة الثقة"),
                  ("f_source", "المصدر"), ("f_height", "الارتفاع"), ("f_tags", "وسوم OSM"))
        self.field_checks = {}
        for i, (key, text) in enumerate(fields):
            self.field_checks[key] = self._check(key, text)
            grid.addWidget(self.field_checks[key], i // 2, i % 2)
        out.body.addLayout(grid)
        out.body.addWidget(divider())
        out.body.addWidget(SettingRow("استخدام الذاكرة المؤقتة", "إعادة استخدام البلاطات المنزّلة سابقاً لتسريع المهام المتكررة.", self._switch("use_cache")))
        out.body.addWidget(SettingRow("إضافة النتائج إلى المشروع", "تُضاف الطبقة إلى مشروع QGIS الحالي بعد الانتهاء.", self._switch("add_to_map")))
        left.addWidget(out)

        cols.addLayout(right, 1)
        cols.addLayout(left, 1)
        self.root.addLayout(cols)

        self._gated = (conf, strategy, overlap, regularize, batch)
        if not self.session.sample:   # options that need several sources or features that arrive in later stages
            merge.body.addWidget(label("عند تطابق مبنيين من مصدرين: الدمج الموصى به يُبقي مضلع OpenStreetMap لأنه يحمل نوع المبنى، "
                                       "و«الأولوية لمصدر واحد» تُبقي مضلع Microsoft أولاً ثم Google ثم OpenStreetMap.", "small", wrap=True))
            self._apply_availability()

    # -------------------------------------------------------------- bound controls
    def _slider(self, key, title, desc, lo, hi, step, fmt):
        w = SliderRow(title, desc, lo, hi, step, self.session.settings[key], fmt)
        w.valueChanged.connect(lambda v, k=key: self.session.set_setting(k, v))
        self._sync.append(lambda: w.set_value(self.session.settings[key]))
        return w

    def _switch(self, key):
        w = Switch(self.session.settings[key])
        w.toggled.connect(lambda on, k=key: self.session.set_setting(k, on))
        self._sync.append(lambda: self._set_checked(w, self.session.settings[key]))
        return w

    def _check(self, key, text):
        w = CheckBox(text, self.session.settings[key])
        w.toggled.connect(lambda on, k=key: self.session.set_setting(k, on))
        self._sync.append(lambda: self._set_checked(w, self.session.settings[key]))
        return w

    @staticmethod
    def _stacked(title, desc, control):
        frame = QFrame()
        lay = vbox(spacing=6)
        frame.setLayout(lay)
        lay.addWidget(label(title, "h3"))
        if desc:
            lay.addWidget(label(desc, "small", wrap=True))
        lay.addWidget(control)
        return frame

    def _combo(self, key, items, ltr=False):
        w = QComboBox()
        w.addItems(items)
        w.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        w.setMinimumContentsLength(14)
        w.setCursor(Qt.CursorShape.PointingHandCursor)
        if ltr:
            w.setLayoutDirection(LTR)
        w.setCurrentIndex(self.session.settings[key])
        w.currentIndexChanged.connect(lambda i, k=key: self.session.set_setting(k, i))
        self._sync.append(lambda: w.setCurrentIndex(self.session.settings[key]))
        return w

    def _line(self, key):
        w = QLineEdit(self.session.settings[key])
        w.setLayoutDirection(LTR)
        w.textEdited.connect(lambda t, k=key: self.session.set_setting(k, t))
        self._sync.append(lambda: w.setText(self.session.settings[key]))
        return w

    @staticmethod
    def _set_checked(w, value):
        if hasattr(w, "set_checked_silent"):
            w.set_checked_silent(value)
            return
        w.blockSignals(True)
        w.setChecked(value)
        w.blockSignals(False)
        w.update()

    def _browse(self):
        path = choose_save_path(self, self.session.settings["output_path"], "ملف الإخراج", "GeoPackage (*.gpkg)")
        if path:
            if not path.lower().endswith(".gpkg"):
                path += ".gpkg"
            self.path_edit.setText(path)
            self.session.set_setting("output_path", path)

    def _reset(self):
        self.session.reset_settings()
        self.notify(terms.SETTINGS_RESET, "success")

    def _apply_availability(self):
        """Greys out options that make no sense for the sources currently switched on."""
        conf, strategy, overlap, regularize, batch = self._gated
        enabled = self.session.enabled
        ml = enabled.get("microsoft") or enabled.get("google")
        several = sum(1 for k in data.AVAILABLE_SOURCES if enabled.get(k)) > 1
        dim(conf, bool(ml), "ينطبق على مصادر الذكاء الاصطناعي (Microsoft وGoogle)؛ فعّل أحدها.")
        dim(strategy, several, "يعمل الدمج عند تفعيل أكثر من مصدر.")
        dim(overlap, several, "يعمل الدمج عند تفعيل أكثر من مصدر.")
        dim(regularize, False, "يتوفر في مرحلة قادمة.")
        dim(batch, False, "يتوفر في مرحلة قادمة.")
        dim(self.field_checks["f_conf"], bool(ml), "لا تحمل بيانات OpenStreetMap درجة ثقة؛ فعّل Microsoft لإضافتها.")

    def on_changed(self, key):
        if key == "sources" and not self.session.sample:
            self._apply_availability()
        if key == "settings":  # full reset: push defaults back into every control
            for fn in self._sync:
                fn()
