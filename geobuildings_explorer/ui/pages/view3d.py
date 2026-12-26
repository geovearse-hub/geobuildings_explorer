"""Optional page: turns the extracted footprints into a 3D block model inside QGIS."""
from __future__ import annotations

import os

from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QPixmap
from qgis.PyQt.QtWidgets import QComboBox, QLabel, QPushButton

from ...core import terms, tour, view3d
from ...core.data import fmt_int
from ..theme import C, RES_DIR, icon
from ..widgets import SectionCard, SettingRow, SliderRow, Switch, dim, hbox, label
from .base import Page, fact
from ...core.i18n import tr

QUALITY_NAMES = ("منخفض", "وسط", "عالي")     # order of view3d.QUALITY
QUALITY_HINTS = ("ألوان بسيطة بلا ظلال. الأخف، ويناسب المناطق الكبيرة.",
                 "خامات واقعية مع ظلال الشمس. مناسب لأغلب المناطق.",
                 "خامات وظلال أدق وتظليل للزوايا. يحتاج كارت شاشة جيداً ومنطقة صغيرة.")
TOUR_NAMES = ("سينمائية: من أعلى ثم دوران واقتراب", "دوران كامل", "تحليق واقتراب")   # order of tour.PRESETS
STYLE_NAMES = ("واقعي متنوع", "واقعي: طوب أحمر", "واقعي: محارة وبلكونات", "واقعي: حجر", "واقعي: واجهات زجاج", "طوب وخرسانة", "أبيض كلاسيكي", "ليلي", "حسب الارتفاع", "حسب المصدر")    # order of view3d.STYLE_KEYS


class View3DPage(Page):
    def build(self):
        self.hidden_window = None
        row = hbox(spacing=16)

        heights = SectionCard(tr("الارتفاعات"), "sliders", tr("الارتفاع المسجّل أولاً، ثم عدد الأدوار، ثم القيمة الافتراضية"), C.TEAL)
        self.floor_h = SliderRow(tr("ارتفاع الدور الواحد"), tr("يُستخدم عندما يُعرف عدد الأدوار فقط."), 2.5, 5.0, 0.1,
                                 self.session.settings["v3_floor_h"], lambda v: tr("%.1f م") % v)
        self.default_h = SliderRow(tr("ارتفاع المبنى المجهول"), tr("للمباني التي لا تحمل ارتفاعاً ولا عدد أدوار."), 3, 30, 1,
                                   self.session.settings["v3_default_h"], lambda v: tr("%d م") % v)
        self.floor_h.valueChanged.connect(lambda v: self.session.set_setting("v3_floor_h", v))
        self.default_h.valueChanged.connect(lambda v: self.session.set_setting("v3_default_h", v))
        heights.body.addWidget(self.floor_h)
        heights.body.addWidget(self.default_h)
        self.rand = Switch(self.session.settings["v3_random"])
        self.rand.toggled.connect(lambda on: self.session.set_setting("v3_random", on))
        heights.body.addWidget(SettingRow(tr("ارتفاعات عشوائية"), tr("للمباني المجهولة فقط، بدلاً من قيمة واحدة. للشكل وليست قياساً."), self.rand))
        self.min_floors = SliderRow(tr("أقل عدد أدوار"), "", 1, 15, 1, self.session.settings["v3_min_floors"], str)
        self.max_floors = SliderRow(tr("أكثر عدد أدوار"), "", 1, 15, 1, self.session.settings["v3_max_floors"], str)
        self.min_floors.valueChanged.connect(lambda v: self.session.set_setting("v3_min_floors", v))
        self.max_floors.valueChanged.connect(lambda v: self.session.set_setting("v3_max_floors", v))
        heights.body.addWidget(self.min_floors)
        heights.body.addWidget(self.max_floors)
        row.addWidget(heights, 1)

        look = SectionCard(tr("الخامة والألوان"), "layers", tr("لون مستقل للحوائط وللسطح"), C.GOOGLE)
        self.style_box = QComboBox()
        self.style_box.addItems([tr(x) for x in STYLE_NAMES])
        self.style_box.setCursor(Qt.CursorShape.PointingHandCursor)
        self.style_box.setCurrentIndex(self.session.settings["v3_style"])
        self.style_box.currentIndexChanged.connect(lambda i: self.session.set_setting("v3_style", i))
        look.body.addWidget(self.style_box)
        swatches = hbox(spacing=8)
        self.swatches = [QLabel() for _ in range(4)]
        for w in self.swatches:
            w.setFixedSize(92, 92)
            swatches.addWidget(w)
        swatches.addStretch(1)
        look.body.addLayout(swatches)
        self.mark = Switch(self.session.settings["v3_mark"])
        self.mark.toggled.connect(lambda on: self.session.set_setting("v3_mark", on))
        look.body.addWidget(SettingRow(tr("تمييز الارتفاعات المقدَّرة"), tr("تظهر بالرمادي المباني التي لا يُعرف ارتفاعها."), self.mark))
        look.body.addStretch(1)
        row.addWidget(look, 1)
        self.root.addLayout(row)

        display = SectionCard(tr("جودة العرض"), "eye", tr("الظلال والواقعية على ثلاث درجات"), C.TEAL)
        self.quality_box = QComboBox()
        self.quality_box.addItems([tr(x) for x in QUALITY_NAMES])
        self.quality_box.setCursor(Qt.CursorShape.PointingHandCursor)
        self.quality_box.setCurrentIndex(self.session.settings["v3_quality"])
        self.quality_box.currentIndexChanged.connect(lambda i: self.session.set_setting("v3_quality", i))
        display.body.addWidget(self.quality_box)
        self.quality_hint = label("", "small", wrap=True)
        display.body.addWidget(self.quality_hint)
        self.root.addWidget(display)

        summary = SectionCard(tr("مصدر الارتفاعات في نتيجتك"), "building", None, C.MICROSOFT)
        facts = hbox(spacing=12)
        self.facts = {}
        for key, caption in ((view3d.DATA, tr("ارتفاع مسجّل")), (view3d.FLOORS, tr("من عدد الأدوار")), (view3d.DEFAULT, tr("افتراضي")), (view3d.RANDOM, tr("عشوائي"))):
            box, value = fact(caption, "—")
            self.facts[key] = value
            facts.addWidget(box)
        summary.body.addLayout(facts)
        summary.body.addWidget(label(tr("النموذج كتلي تمثيلي: لا يعرض شكل السقف ولا واجهات المباني الحقيقية، والقيم الافتراضية تقدير وليست قياساً."), "small", wrap=True))
        self.button = QPushButton(tr("أنشئ العرض ثلاثي الأبعاد"))
        self.button.setObjectName("Primary")
        self.button.setIcon(icon("building", C.INK, 18))
        self.button.setMinimumHeight(48)
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(lambda _=False: self.create())
        summary.body.addWidget(self.button)
        self.root.addWidget(summary)

        show = SectionCard(tr("العرض السينمائي"), "play", tr("جولة بالكاميرا حول المباني، ويمكن تسجيلها فيديو"), C.GOOGLE)
        choices = hbox(spacing=12)
        self.tour_box = QComboBox()
        self.tour_box.addItems([tr(x) for x in TOUR_NAMES])
        self.length_box = QComboBox()
        self.length_box.addItems([tr("%d ثانية") % s for s in tour.DURATIONS])
        self.length_box.setCurrentIndex(1)
        for box in (self.tour_box, self.length_box):
            box.setCursor(Qt.CursorShape.PointingHandCursor)
        choices.addWidget(self.tour_box, 2)
        choices.addWidget(self.length_box, 1)
        show.body.addLayout(choices)
        buttons = hbox(spacing=10)
        self.tour_buttons = {}
        for key, text, obj, icon_name, colour, slot in (
                ("play", tr("تشغيل الجولة"), "Secondary", "play", C.TEAL_HI, lambda: self.run_tour(False)),
                ("record", tr("سجّل فيديو"), "Primary", "eye", C.INK, lambda: self.run_tour(True)),
                ("stop", tr("إيقاف"), "Danger", "stop", C.DANGER, lambda: self.host.stop_tour())):
            b = QPushButton(text)
            b.setObjectName(obj)
            b.setIcon(icon(icon_name, colour, 18))
            b.setMinimumHeight(44)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, f=slot: f())
            buttons.addWidget(b)
            self.tour_buttons[key] = b
        show.body.addLayout(buttons)
        show.body.addWidget(label(tr("أنشئ العرض أولاً. أثناء التسجيل أبقِ نافذة 3D ظاهرة وكبيرة؛ يستغرق عدة دقائق ويُحفظ ملف AVI بجانب النموذج."), "small", wrap=True))
        self.root.addWidget(show)

    def create(self):
        if not self.host.available:
            self.notify(tr("العرض ثلاثي الأبعاد يعمل داخل QGIS فقط."), "info")
            return
        result = self.session.job.result
        if result is None or not result.total:
            self.notify(terms.NO_RESULTS, "warning")
            return
        info, error = self.host.build_3d(result, dict(self.session.settings))
        if error:
            self.notify(error, "error")
            return
        text = tr("أُضيف النموذج ثلاثي الأبعاد إلى المشروع.") if info["opened"] else \
            tr("أُضيفت الطبقة. افتح: View ثم 3D Map Views ثم New 3D Map View.")
        if info["crs_changed"]:
            text += " " + tr("وغُيّر نظام إحداثيات المشروع إلى %s لأن العرض ثلاثي الأبعاد يحتاج الأمتار.") % info["crs_changed"]
        if info["opened"] and not info["scene_ok"]:
            text += " " + tr("تعذّر ضبط الظلال تلقائياً؛ فعّلها من إعدادات نافذة 3D.")
        self.notify(text, "success" if info["scene_ok"] else "warning")

    def titles(self):
        """Title, facts and developer shown on the recorded video."""
        result = self.session.job.result
        facts = tr("%s مبنى") % fmt_int(result.total) if result else ""
        s = self.session.settings
        if result:
            span = (s["v3_min_floors"], s["v3_max_floors"]) if s["v3_random"] else None
            counts = view3d.height_counts(result.buildings, s["v3_floor_h"], s["v3_default_h"], span)
            if counts[view3d.DEFAULT] or counts[view3d.RANDOM]:
                facts += " · " + tr("تشمل ارتفاعات تقديرية")
        return (self.session.area.name, facts, "GeoBuildings Explorer · %s" % terms.DEVELOPER_NAME)

    def run_tour(self, record: bool):
        error = self.host.start_tour(tour.PRESETS[self.tour_box.currentIndex()], tour.DURATIONS[self.length_box.currentIndex()],
                                     record, self.titles(), self.tour_done)
        if error:
            self.notify(error, "warning")
        elif record:                         # the plugin window must not cover the 3D view while it is filmed
            self.hidden_window = self.window()
            self.hidden_window.hide()

    def tour_done(self, path, error):
        if self.hidden_window is not None:
            self.hidden_window.show()
            self.hidden_window.raise_()
            self.hidden_window = None
        if error:
            self.notify(error, "error")
        elif path:
            self.notify(tr("حُفظ الفيديو: %s") % path, "success")

    def on_changed(self, key):
        if key == "settings":
            s = self.session.settings
            self.floor_h.set_value(s["v3_floor_h"])
            self.default_h.set_value(s["v3_default_h"])
            self.style_box.setCurrentIndex(s["v3_style"])
            self.mark.set_checked_silent(s["v3_mark"])
            self.quality_box.setCurrentIndex(s["v3_quality"])
            self.rand.set_checked_silent(s["v3_random"])
            self.min_floors.set_value(s["v3_min_floors"])
            self.max_floors.set_value(s["v3_max_floors"])
        super().on_changed(key)

    def refresh(self):
        result = None if self.session.sample else self.session.job.result
        s = self.session.settings
        rows = view3d.STYLES[view3d.STYLE_KEYS[s["v3_style"]]]
        paints = [row[2] for row in rows]
        for i, w in enumerate(self.swatches):     # the facades of the chosen style
            w.setVisible(i < len(paints))
            if i < len(paints):
                if paints[i].startswith("tex:"):
                    picture = QPixmap(os.path.join(RES_DIR, "textures", paints[i][4:] + ".png"))
                    w.setPixmap(picture.scaled(92, 92, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                    w.setStyleSheet("")
                else:
                    w.setPixmap(QPixmap())
                    w.setStyleSheet("QLabel { background: %s; border-radius: 8px; }" % paints[i])
        self.quality_hint.setText(tr(QUALITY_HINTS[s["v3_quality"]]))
        on = s["v3_random"]
        dim(self.min_floors, on)
        dim(self.max_floors, on)
        dim(self.default_h, not on)
        span = (s["v3_min_floors"], s["v3_max_floors"]) if on else None
        counts = view3d.height_counts(result.buildings, s["v3_floor_h"], s["v3_default_h"], span) if result else None
        for key, value in self.facts.items():
            value.setText(fmt_int(counts[key]) if counts else "—")
