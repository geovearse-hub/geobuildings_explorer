"""Main window: sidebar, header, page stack, action bar, footer. Stage 1: interface only."""
from __future__ import annotations

import os
import time

from qgis.PyQt.QtCore import QEasingCurve, QPropertyAnimation, QTimer, QUrl, Qt
from qgis.PyQt.QtGui import QDesktopServices, QIcon, QPalette, QColor
from qgis.PyQt.QtWidgets import (QButtonGroup, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLabel, QPushButton,
                                 QScrollArea, QStackedWidget, QWidget)

from ..core import data, i18n, terms
from ..core import extract as extract_mod
from ..core.extract import Request
from ..core.job import JobState
from ..core.session import Session
from .basemap import basemap
from . import language
from .host import Host
from .pages.area import AreaPage
from .pages.dashboard import DashboardPage
from .pages.export import ExportPage
from .pages.preview import PreviewPage
from .pages.processing import ProcessingPage
from .pages.settings import SettingsPage
from .pages.sources import SourcesPage
from .pages.statistics import StatisticsPage
from .pages.view3d import View3DPage
from .theme import C, RES_DIR, build_qss, font, icon, icon_pixmap, load_fonts
from .widgets import BarProgress, IconBadge, NavButton, Toast, chip, hbox, label, set_chip, vbox
from ..core.i18n import tr

NAV = (
    # key, icon, title, subtitle, page class
    ("dashboard", "dashboard", "لوحة التحكم الرئيسية", "نظرة شاملة على المنطقة والمصادر وحالة العملية الحالية.", DashboardPage),
    ("area", "area", "تحديد المنطقة الجغرافية", "حدّد النطاق الجغرافي الذي تريد استخراج المباني منه.", AreaPage),
    ("sources", "layers", "مصادر بيانات المباني", "اختر مصدراً أو أكثر من مصادر بصمات المباني المفتوحة.", SourcesPage),
    ("settings", "sliders", "إعدادات الاستخراج", "اضبط معايير الاستخراج والدمج وجودة المخرجات.", SettingsPage),
    ("processing", "pulse", "حالة المعالجة", "تابع مراحل المعالجة وتقدّم كل مصدر لحظةً بلحظة.", ProcessingPage),
    ("statistics", "barchart", "إحصائيات المباني المستخرجة", "ملخص كمّي لعدد المباني ومساحاتها وتوزيعها.", StatisticsPage),
    ("preview", "eye", "معاينة النتائج", "راجع البصمات المستخرجة على الخريطة وفي جدول الخصائص.", PreviewPage),
    ("export", "export", "تصدير البيانات", "اختر صيغة الإخراج والوجهة ثم صدّر النتائج.", ExportPage),
    ("view3d", "building", "العرض ثلاثي الأبعاد", "حوّل المباني المستخرجة إلى نموذج كتلي ملوّن داخل QGIS (اختياري).", View3DPage),
)


class ExplorerWindow(QWidget):
    def __init__(self, parent=None, host=None):
        super().__init__(parent, Qt.WindowType.Window)
        self.host = host or Host()
        load_fonts()
        self.setObjectName("Root")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setWindowIcon(QIcon(os.path.join(RES_DIR, "icon.png")))
        self.setFont(font(14))
        self.setStyleSheet(build_qss())
        self.resize(1400, 880)
        self.setMinimumSize(1260, 720)

        basemap().attach(self.host.network_manager())
        self.session = Session(self, sample=not self.host.available)
        self.session.changed.connect(self._on_session_changed)
        self._fade = None

        outer = QHBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        self.toast_widget = Toast(self)
        self._build_ui(0)

    def _build_ui(self, index: int) -> None:
        """(Re)builds everything the person sees, in the current language, around the same session."""
        rtl = i18n.is_rtl()
        self.setLayoutDirection(Qt.LayoutDirection.RightToLeft if rtl else Qt.LayoutDirection.LeftToRight)
        self.setWindowTitle("%s — %s" % (terms.APP_NAME, terms.APP_TAGLINE))
        outer = self.layout()
        while outer.count():
            item = outer.takeAt(0)
            if item.widget() is not None:
                item.widget().hide()
                item.widget().deleteLater()
        outer.addWidget(self._build_sidebar())  # the first widget sits at the reading start: right in Arabic, left in English
        outer.addWidget(self._build_content(), 1)
        self.nav_buttons[index].setChecked(True)
        self.stack.setCurrentIndex(index)
        self._update_header(index)
        self._on_session_changed("all")
        self.toast_widget.raise_()

    # ------------------------------------------------------------------ language
    def toggle_language(self) -> None:
        self.request_language(i18n.EN if i18n.is_rtl() else i18n.AR)

    def request_language(self, choice: str) -> None:
        """Called from a control that is about to be destroyed, so the rebuild waits for the next event-loop turn."""
        QTimer.singleShot(0, lambda: self.set_language(choice))

    def set_language(self, choice: str) -> None:
        language.save_choice(choice)
        code = language.resolve(choice, self.host.locale_name())
        if code == i18n.language():
            return
        i18n.set_language(code)
        self.toast_widget.clear()
        self._build_ui(self.stack.currentIndex())

    # ------------------------------------------------------------------ construction
    def _build_sidebar(self) -> QFrame:
        side = QFrame()
        side.setObjectName("Sidebar")
        side.setFixedWidth(296)
        lay = vbox((12, 22, 12, 16), 0)
        side.setLayout(lay)

        brand = hbox((10, 0, 10, 0), 12)
        brand.addWidget(IconBadge("building", C.TEAL_HI, 48, 26))
        col = vbox(spacing=0)
        name = label(terms.APP_NAME, "h2", ltr=True)
        name.setStyleSheet("QLabel { font-size: 15px; font-weight: 700; }")
        col.addWidget(name)
        col.addWidget(label(terms.APP_TAGLINE, "small"))
        brand.addLayout(col, 1)
        lay.addLayout(brand)
        lay.addSpacing(22)

        self.nav_buttons = []
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        for i, (key, icon_name, title, _sub, _cls) in enumerate(NAV):
            b = NavButton(icon_name, tr(title))
            self.group.addButton(b, i)
            b.clicked.connect(lambda _=False, idx=i: self._switch(idx))
            lay.addWidget(b)
            lay.addSpacing(2)
            self.nav_buttons.append(b)
        lay.addStretch(1)

        card = QFrame()
        card.setObjectName("Inset")
        cl = vbox((14, 12, 14, 14), 7)
        card.setLayout(cl)
        cl.addWidget(label(tr("المهمة الحالية"), "small"))
        self.side_area = label("", "h3")
        cl.addWidget(self.side_area)
        self.side_bar = BarProgress(0.0, None, 7)
        cl.addWidget(self.side_bar)
        row = hbox(spacing=8)
        self.side_chip = chip(terms.STATUS_RUNNING, "teal")
        row.addWidget(self.side_chip)
        row.addStretch(1)
        self.side_percent = label("", "small", ltr=True)
        row.addWidget(self.side_percent)
        cl.addLayout(row)
        lay.addWidget(card)
        return side

    def _build_content(self) -> QWidget:
        wrap = QWidget()
        lay = vbox()
        wrap.setLayout(lay)

        header = QFrame()
        header.setObjectName("Header")
        hl = hbox((28, 16, 28, 16), 16)
        header.setLayout(hl)
        col = vbox(spacing=3)
        self.page_title = label("", "title")
        self.page_subtitle = label("", "muted")
        col.addWidget(self.page_title)
        col.addWidget(self.page_subtitle)
        hl.addLayout(col, 1)
        # one click flips the language; the button names the language it switches to, in that language
        self.lang_btn = QPushButton("English" if i18n.is_rtl() else "العربية")
        self.lang_btn.setObjectName("Ghost")
        self.lang_btn.setIcon(icon("globe", C.MUTE, 16))
        self.lang_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lang_btn.setMinimumHeight(34)
        self.lang_btn.clicked.connect(lambda _=False: self.toggle_language())
        hl.addWidget(self.lang_btn)
        if self.host.available:
            mode = chip(terms.CONNECTED, "success")
            mode.setToolTip(terms.CONNECTED_HINT)
        else:
            mode = chip(terms.PREVIEW_MODE, "warning")
            mode.setToolTip(terms.PREVIEW_HINT)
        hl.addWidget(mode)
        lay.addWidget(header)

        self.stack = QStackedWidget()
        self.scrolls = []
        self.pages = {}
        for key, _icon, _title, _sub, cls in NAV:
            page = cls(self.session, self)
            area = QScrollArea()
            area.setWidgetResizable(True)
            area.setFrameShape(QFrame.Shape.NoFrame)
            area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)  # safety net on very small screens
            area.setWidget(page)
            self.stack.addWidget(area)
            self.scrolls.append(area)
            self.pages[key] = page
        lay.addWidget(self.stack, 1)

        bar = QFrame()
        bar.setObjectName("ActionBar")
        bl = hbox((28, 12, 28, 12), 10)
        bar.setLayout(bl)
        self.btn_area = self._button(tr("تحديد المنطقة"), "Secondary", "area", C.TEAL_HI, self.select_area)
        self.btn_start = self._button(tr("بدء استخراج المباني"), "Primary", "play", C.INK, self.start_extraction)
        self.btn_stop = self._button(tr("إيقاف العملية"), "Danger", "stop", C.DANGER, self.stop_process)
        self.btn_view = self._button(tr("عرض النتائج"), "Secondary", "eye", C.TEAL_HI, self.show_results)
        self.btn_export = self._button(tr("تصدير البيانات"), "Secondary", "export", C.TEAL_HI, self.export_data)
        for b in (self.btn_area, self.btn_start, self.btn_stop):
            bl.addWidget(b)
        bl.addStretch(1)
        bl.addWidget(self.btn_view)
        bl.addWidget(self.btn_export)
        lay.addWidget(bar)

        footer = QFrame()
        footer.setObjectName("Footer")
        fl = hbox((28, 8, 28, 8), 8)
        footer.setLayout(fl)
        dev = QLabel(tr('تطوير: <a href="%s" style="text-decoration:none;"><span style="color:%s;">%s</span></a>')
                     % (terms.DEVELOPER_URL, C.TEAL_HI, terms.DEVELOPER_NAME))
        dev.setTextFormat(Qt.TextFormat.RichText)
        dev.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        dev.setOpenExternalLinks(False)
        pal = dev.palette()
        pal.setColor(QPalette.ColorRole.Link, QColor(C.TEAL_HI))
        pal.setColor(QPalette.ColorRole.LinkVisited, QColor(C.TEAL_HI))
        dev.setPalette(pal)
        dev.setToolTip(terms.DEVELOPER_URL)
        dev.linkActivated.connect(self._open_link)
        fl.addWidget(dev)
        fl.addStretch(1)
        fl.addWidget(label(terms.VERSION_TEXT, "small"))
        fl.addWidget(label("·", "small"))
        fl.addWidget(label(terms.APP_NAME, "small", ltr=True))
        lay.addWidget(footer)
        return wrap

    @staticmethod
    def _button(text, obj, icon_name, color, slot) -> QPushButton:
        b = QPushButton(text)
        b.setObjectName(obj)
        ic = QIcon()
        ic.addPixmap(icon_pixmap(icon_name, color, 18), QIcon.Mode.Normal)
        ic.addPixmap(icon_pixmap(icon_name, C.MUTE, 18), QIcon.Mode.Disabled)
        b.setIcon(ic)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(44)
        b.clicked.connect(lambda _=False: slot())
        return b

    # ------------------------------------------------------------------ navigation
    @property
    def current_key(self) -> str:
        return NAV[self.stack.currentIndex()][0]

    def go(self, key: str) -> None:
        index = next(i for i, n in enumerate(NAV) if n[0] == key)
        self.nav_buttons[index].setChecked(True)
        self._switch(index)

    def _switch(self, index: int) -> None:
        if index == self.stack.currentIndex():
            return
        self.stack.setCurrentIndex(index)
        self.scrolls[index].verticalScrollBar().setValue(0)
        self._update_header(index)
        fx = QGraphicsOpacityEffect(self.stack)
        self.stack.setGraphicsEffect(fx)
        anim = QPropertyAnimation(fx, b"opacity", self)
        anim.setDuration(200)
        anim.setStartValue(0.0)
        anim.setEndValue(1.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        anim.finished.connect(lambda: self.stack.setGraphicsEffect(None))
        anim.start()
        self._fade = anim

    def _update_header(self, index: int) -> None:
        self.page_title.setText(tr(NAV[index][2]))
        self.page_subtitle.setText(tr(NAV[index][3]))

    # ------------------------------------------------------------------ actions
    def notify(self, text: str, tone: str = "info") -> None:
        self.toast_widget.show_message(text, tone)

    def select_area(self) -> None:
        if self.current_key == "area":
            self.pages["area"].run_method()
        else:
            self.go("area")

    # -- picking an area on the real map canvas (the window steps aside while the user draws)
    def begin_pick(self, mode: str) -> bool:
        if not self.host.available:
            self.notify(terms.MAP_TOOL_NEEDS_QGIS, "warning")
            return False
        if not self.host.start_pick(mode, self._on_picked, self._on_pick_cancelled):
            return False
        self.hide()
        return True

    def _restore(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()
        self.go("area")

    def _on_picked(self, aoi) -> None:
        self._restore()
        self.pages["area"].apply_aoi(aoi)

    def _on_pick_cancelled(self) -> None:
        self._restore()
        self.notify(terms.AOI_CANCELLED, "info")

    def closeEvent(self, event):
        super().closeEvent(event)

    def start_extraction(self) -> None:
        s = self.session
        if not self.host.available:        # preview build: no real work, only the animated sample job
            s.set_processing(True)
            self.go("processing")
            self.notify(terms.PREVIEW_NO_EXTRACTION, "warning")
            return
        if self.host.extracting:
            self.notify(terms.ALREADY_RUNNING, "warning")
            return
        if not any(s.enabled.get(k) for k in data.AVAILABLE_SOURCES):
            self.notify(terms.NEEDS_OSM, "warning")
            self.go("sources")
            return
        aoi = s.current_aoi()
        problem = aoi.validate()
        if problem:
            self.notify(problem, "warning")
            self.go("area")
            return
        job = JobState(s.area.name)
        job.status, job.started = "running", time.time()
        s.set_job(job)
        request = Request(aoi=aoi, settings=dict(s.settings), sources=[x.kind for x in s.active_sources()], area_name=s.area.name)
        if not self.host.start_extraction(request, job, lambda: s.changed.emit("job"), self._on_job_finished):
            job.finish("failed")
            self.notify(terms.ALREADY_RUNNING, "warning")
            return
        self.go("processing")

    def _on_job_finished(self, job) -> None:
        self.session.finish_job(job)
        if job.status == "done":
            failed = getattr(job.result, "failed_sources", ()) if job.result is not None else ()
            if job.unique_count and failed:
                names = tr(" و").join(extract_mod.SHORT.get(k, k) for k in failed)
                self.notify(terms.JOB_PARTIAL % (format(job.unique_count, ","), names), "warning")
                self.go("statistics")
            elif job.unique_count:
                self.notify(terms.JOB_DONE % format(job.unique_count, ","), "success")
                self.go("statistics")
            else:
                self.notify(terms.JOB_EMPTY, "warning")
        elif job.status == "stopped":
            self.notify(terms.JOB_STOPPED, "info")
        else:
            self.notify(job.error or terms.JOB_FAILED, "error")

    def stop_process(self) -> None:
        if not self.host.available:
            self.session.set_processing(False)
            self.notify(terms.PREVIEW_STOPPED, "info")
            return
        self.host.stop_extraction()
        self.notify(terms.STOPPING, "info")

    def show_results(self) -> None:
        if self.host.available and self.session.job.result is None:
            self.notify(terms.NO_RESULTS, "warning")
        self.go("preview")

    def export_data(self) -> None:
        if self.current_key == "export":
            self.pages["export"].do_export()
        else:
            self.go("export")

    def _open_link(self, url: str) -> None:
        if not QDesktopServices.openUrl(QUrl(url)):
            self.notify(terms.LINK_FAILED, "warning")

    # ------------------------------------------------------------------ live state
    def _on_session_changed(self, _key: str) -> None:
        s = self.session
        job = s.job
        pct = round(job.overall() * 100)
        running = s.processing
        self.btn_start.setEnabled(not running)
        self.btn_stop.setEnabled(running)
        active, total = len(s.active_sources()), len(data.SOURCES)
        tone = "success" if active == total else ("warning" if active else "danger")
        self.nav_buttons[2].set_badge("%d/%d" % (active, total), tone)
        badge = {"running": ("%d%%" % pct, "teal"), "done": (tr("اكتملت"), "success"), "stopped": (terms.STATUS_STOPPED, "warning"),
                 "failed": (tr("فشلت"), "danger"), "idle": ("", "mute")}[job.status]
        self.nav_buttons[4].set_badge(*badge)
        tone = {"running": "teal", "done": "success", "stopped": "warning", "failed": "danger", "idle": "info"}[job.status]
        self.side_area.setText(s.area.name)
        set_chip(self.side_chip, job.status_text, tone)
        self.side_percent.setText("%d%%" % pct)
        self.side_bar.set_value(job.overall(), None if running or job.status == "done" else C.WARNING)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.toast_widget.reposition()
