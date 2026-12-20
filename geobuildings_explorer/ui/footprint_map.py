"""Footprint map widget. Without data it draws a procedural demo picture (deterministic for a given seed);
once `set_footprints` receives a list it draws the real footprints of a finished job inside the area outline.
"""
from __future__ import annotations

import math

from qgis.PyQt.QtCore import QPointF, QRectF, QSize, Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from qgis.PyQt.QtWidgets import QSizePolicy, QWidget

from ..core import tiles as tilemath
from ..core.prng import Sequence
from .basemap import ATTRIBUTION, MAX_ZOOM, basemap
from .theme import C, SOURCE_COLOR, font, qc
from ..core.i18n import tr

AA = QPainter.RenderHint.Antialiasing
OUTLINE = [(.18, .24), (.46, .11), (.78, .19), (.90, .47), (.80, .80), (.52, .90), (.22, .78), (.10, .50)]
SOURCES = ("microsoft", "google", "osm", "overture")
DEMO_SOURCES = SOURCES[:3]     # the stock picture without data keeps its original three colours


class FootprintMap(QWidget):
    clicked = pyqtSignal()

    def __init__(self, seed: int = 7, density: float = 0.85, radius: int = 14, parent=None):
        super().__init__(parent)
        self.seed, self.density, self.radius = seed, density, radius
        self.show_source = {kind: True for kind in SOURCES}
        self.color_by_source = True
        self.show_area = True
        self.show_grid = True
        self.show_decor = True
        self.show_handles = True
        self.show_basemap_toggle = True
        self._tile_state = (0, 0, 0)     # tiles needed / not drawn yet / recently failed, from the last render
        self._sat_drawn = False
        self.caption = ""
        self.width_km = 6.0
        self.ring = None  # (lon, lat) outline of a real area; None draws the stock octagon
        self.footprints = None  # None: draw the demo picture; a list of (source, ring) draws real footprints
        self._scanning = False
        self._scan_t = 0.0
        self._static = None
        self._static_key = None
        self._model = None
        self._timer = QTimer(self)
        self._timer.setInterval(33)
        self._timer.timeout.connect(self._advance)
        bm = basemap()
        bm.changed.connect(self._invalidate)
        bm.tile_ready.connect(self._invalidate)
        self.setMinimumSize(240, 180)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def sizeHint(self):
        return QSize(640, 420)

    # ------------------------------------------------------------------ public API
    def configure(self, seed: int | None = None, width_km: float | None = None, caption: str | None = None,
                  ring=None) -> None:
        if seed is not None and seed != self.seed:
            self.seed = seed
            self._model = None
        if ring != self.ring:
            self.ring = list(ring) if ring else None
            self._model = None
        if width_km is not None:
            self.width_km = width_km
        if caption is not None:
            self.caption = caption
        self._invalidate()

    def set_footprints(self, items) -> None:
        """None keeps the procedural demo; a list (possibly empty) switches to real data."""
        if items is self.footprints:
            return
        self.footprints = items
        self._model = None
        self._invalidate()

    def set_options(self, **flags) -> None:
        for key, value in flags.items():
            if key in SOURCES:
                self.show_source[key] = bool(value)
            else:
                setattr(self, key, bool(value))
        self._invalidate()

    def set_scanning(self, on: bool) -> None:
        self._scanning = bool(on)
        self._sync_timer()
        self.update()

    def _invalidate(self) -> None:
        self._static = None
        self.update()

    def _sync_timer(self) -> None:
        if self._scanning and self.isVisible():
            self._timer.start()
        else:
            self._timer.stop()

    def showEvent(self, event):
        self._sync_timer()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def resizeEvent(self, event):
        self._model = None
        self._static = None
        super().resizeEvent(event)

    def _switch_rect(self):
        """The dark/satellite switch (bottom right); None when it is not shown."""
        bm = basemap()
        if not (bm.available and self.ring and self.show_decor and self.show_basemap_toggle and self.width() >= 360 and self.height() >= 220):
            return None
        return QRectF(self.width() - 14 - 176, self.height() - 58, 176, 28)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            r = self._switch_rect()
            pos = event.pos() if hasattr(event, "pos") else event.position().toPoint()
            if r is not None and r.contains(QPointF(pos)):
                basemap().set_enabled(pos.x() > r.center().x())      # right half (the reader's first side) = satellite
                event.accept()
                return
            self.clicked.emit()
        super().mousePressEvent(event)

    def _advance(self) -> None:
        self._scan_t = (self._scan_t + 0.006) % 1.0
        self.update()

    # ------------------------------------------------------------------ model (geometry only)
    def _build_model(self, w: float, h: float) -> dict:
        unit = min(w, h)
        rnd = Sequence(self.seed)
        jit = Sequence(self.seed * 31 + 5)
        outline = [(fx * w + (jit.random() * 2 - 1) * 0.025 * w, fy * h + (jit.random() * 2 - 1) * 0.025 * h)
                   for fx, fy in OUTLINE]
        project = None
        merc = None
        px_per_km = (w * 0.8) / max(self.width_km, 0.1)
        if self.ring and len(self.ring) >= 3:
            # Web Mercator, so that the satellite tiles line up exactly with the outline and the footprints
            lons, lats = [p[0] for p in self.ring], [p[1] for p in self.ring]
            mx, my = [tilemath.merc_x(v) for v in lons], [tilemath.merc_y(v) for v in lats]
            cx, cy = (min(mx) + max(mx)) / 2, (min(my) + max(my)) / 2
            dx, dy = max(max(mx) - min(mx), 1e-6), max(max(my) - min(my), 1e-6)
            scale = min(w * 0.78 / dx, h * 0.78 / dy)          # pixels per Mercator metre
            clat = (min(lats) + max(lats)) / 2
            px_per_km = scale * 1000 / math.cos(math.radians(clat))
            merc = (cx, cy, scale)
            if max(lats) - min(lats) < 1.0:     # small area: the straight-line latitude approximation is off by far less than a pixel
                y_c = tilemath.merc_y(clat)
                dydl = tilemath.R * math.radians(1.0) / math.cos(math.radians(clat))
                project = lambda lon, lat: (w / 2 + (tilemath.merc_x(lon) - cx) * scale, h / 2 - (y_c + (lat - clat) * dydl - cy) * scale)  # noqa: E731
            else:
                project = lambda lon, lat: (w / 2 + (tilemath.merc_x(lon) - cx) * scale, h / 2 - (tilemath.merc_y(lat) - cy) * scale)  # noqa: E731
            outline = [project(lon, lat) for lon, lat in self.ring]
        poly = QPolygonF([QPointF(x, y) for x, y in outline])
        if self.footprints is not None:
            return {"size": (w, h), "poly": poly, "outline": outline, "paths": self._real_paths(project, w, h),
                    "canal": QPainterPath(), "half": 0.0, "px_per_km": px_per_km, "merc": merc}
        base = h * (0.5 + rnd.random() * 0.15)
        amp, phase, freq, half = 0.09 * h, rnd.random() * math.tau, 2.3 * math.pi / w, 0.028 * unit
        canal_y = lambda x: base + amp * math.sin(freq * x + phase)  # noqa: E731
        angle = math.radians((rnd.random() * 2 - 1) * 13)
        ca, sa = math.cos(angle), math.sin(angle)
        diag = math.hypot(w, h)

        def edges():
            out, v = [], -diag / 2
            while v < diag / 2:
                out.append(v)
                v += unit * (0.05 + rnd.random() * 0.05)
            out.append(v)
            return out

        xs, ys = edges(), edges()
        gap = 0.012 * unit
        paths = {(s, inside): QPainterPath() for s in SOURCES for inside in (True, False)}
        for i in range(len(xs) - 1):
            for j in range(len(ys) - 1):
                x0, x1, y0, y1 = xs[i] + gap / 2, xs[i + 1] - gap / 2, ys[j] + gap / 2, ys[j + 1] - gap / 2
                roll = rnd.random()
                block_src = DEMO_SOURCES[0] if roll < .40 else DEMO_SOURCES[1] if roll < .76 else DEMO_SOURCES[2]
                lot = unit * (0.014 + rnd.random() * 0.010)
                nx, ny = max(1, int((x1 - x0) / lot)), max(1, int((y1 - y0) / lot))
                lw, lh = (x1 - x0) / nx, (y1 - y0) / ny
                for a in range(nx):
                    for b in range(ny):
                        lx, ly = x0 + (a + .5) * lw, y0 + (b + .5) * lh
                        cx, cy = w / 2 + lx * ca - ly * sa, h / 2 + lx * sa + ly * ca
                        keep = rnd.random()
                        src_roll = rnd.random()
                        size = 0.62 + rnd.random() * 0.30
                        if not (6 < cx < w - 6 and 6 < cy < h - 6):
                            continue
                        if abs(cy - canal_y(cx)) < half + 3:
                            continue
                        dist = min(1.0, math.hypot((cx - w / 2) / (w / 2), (cy - h / 2) / (h / 2)) / 1.2)
                        if keep > self.density * (1 - 0.55 * dist * dist):
                            continue
                        src = block_src if src_roll < 0.72 else DEMO_SOURCES[int(src_roll * 97) % 3]
                        bw, bh = lw * size / 2, lh * size / 2
                        pts = [QPointF(cx + px * ca - py * sa, cy + px * sa + py * ca)
                               for px, py in ((-bw, -bh), (bw, -bh), (bw, bh), (-bw, bh))]
                        inside = poly.containsPoint(QPointF(cx, cy), Qt.FillRule.OddEvenFill)
                        paths[(src, inside)].addPolygon(QPolygonF(pts))
                        paths[(src, inside)].closeSubpath()
        canal = QPainterPath()
        x = -4.0
        canal.moveTo(x, canal_y(x))
        while x < w + 4:
            x += 6
            canal.lineTo(x, canal_y(x))
        return {"size": (w, h), "poly": poly, "outline": outline, "paths": paths, "canal": canal, "half": half,
                "px_per_km": px_per_km, "merc": merc}

    def _real_paths(self, project, w: float, h: float) -> dict:
        paths = {(s, inside): QPainterPath() for s in SOURCES for inside in (True, False)}
        if project is None:
            return paths
        for src, ring in self.footprints:
            pts = [project(lon, lat) for lon, lat in ring]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(xs) < 0 or min(xs) > w or max(ys) < 0 or min(ys) > h:
                continue
            path = paths[(src if src in SOURCES else "osm", True)]
            if max(xs) - min(xs) < 1.6 and max(ys) - min(ys) < 1.6:   # too small to see as a shape: a 1.6 px dot
                path.addRect(QRectF((min(xs) + max(xs)) / 2 - 0.8, (min(ys) + max(ys)) / 2 - 0.8, 1.6, 1.6))
            else:
                path.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
                path.closeSubpath()
        return paths

    # ------------------------------------------------------------------ satellite background
    def _satellite_wanted(self) -> bool:
        return bool(self.ring) and basemap().enabled

    def _paint_tiles(self, p: QPainter, w: int, h: int, merc, dpr: float) -> None:
        bm = basemap()
        cx, cy, scale = merc
        left, right = cx - w / 2 / scale, cx + w / 2 / scale
        bottom, top = cy - h / 2 / scale, cy + h / 2 / scale
        z = tilemath.choose_zoom(scale, dpr, 2, MAX_ZOOM)
        while z > 2 and len(tilemath.tiles_in_view(z, left, bottom, right, top)) > 36:
            z -= 1
        needed = tilemath.tiles_in_view(z, left, bottom, right, top)
        size = tilemath.tile_size(z)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        late = failed = drawn = 0
        for tx, ty in needed:
            x0, ytop = tilemath.tile_origin(z, tx, ty)
            l, t = w / 2 + (x0 - cx) * scale, h / 2 - (ytop - cy) * scale
            r, b = l + size * scale, t + size * scale
            target = QRectF(round(l), round(t), round(r) - round(l), round(b) - round(t))   # whole pixels: no seams between tiles
            pm = bm.tile(z, tx, ty)
            if pm is not None:
                p.drawPixmap(target, pm, QRectF(pm.rect()))
                drawn += 1
                continue
            late += 1
            failed += 1 if bm.recently_failed(z, tx, ty) else 0
            for az, ax, ay, up in tilemath.ancestors(z, tx, ty, 3):     # meanwhile: the coarser tile, enlarged
                apm = bm.peek(az, ax, ay)
                if apm is None:
                    continue
                n = 1 << up
                sw, sh = apm.width() / n, apm.height() / n
                p.drawPixmap(target, apm, QRectF((tx - (ax << up)) * sw, (ty - (ay << up)) * sh, sw, sh))
                drawn += 1
                break
        self._tile_state = (len(needed), late, failed)
        self._sat_drawn = drawn > 0

    # ------------------------------------------------------------------ painting
    def _render_static(self, w: int, h: int, dpr: float) -> QPixmap:
        if self._model is None or self._model["size"] != (w, h):
            self._model = self._build_model(w, h)
        m = self._model
        pm = QPixmap(int(w * dpr), int(h * dpr))
        pm.setDevicePixelRatio(dpr)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(AA)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), self.radius, self.radius)
        p.setClipPath(clip)
        bg = QLinearGradient(0, 0, w, h)
        bg.setColorAt(0, QColor(C.HERO_A))
        bg.setColorAt(1, QColor(C.HERO_B))
        p.fillRect(QRectF(0, 0, w, h), bg)
        sat = self._satellite_wanted() and m.get("merc") is not None
        self._sat_drawn = False
        if sat:
            self._paint_tiles(p, w, h, m["merc"], dpr)
            p.fillRect(QRectF(0, 0, w, h), qc(C.HERO_A, 56))        # a light brand tint keeps teal outlines readable
        if self.show_grid and not self._sat_drawn:
            p.setPen(QPen(qc(C.MICROSOFT, 0x16), 1))
            for gx in range(0, w, 48):
                p.drawLine(gx, 0, gx, h)
            for gy in range(0, h, 48):
                p.drawLine(0, gy, w, gy)
        p.setBrush(Qt.BrushStyle.NoBrush)
        if self.footprints is None:
            edge = QPen(QColor(C.CANAL_EDGE), m["half"] * 2 + 3)
            edge.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(edge)
            p.drawPath(m["canal"])
            body = QPen(QColor(C.CANAL), m["half"] * 2)
            body.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(body)
            p.drawPath(m["canal"])
        p.setPen(QPen(qc(C.INK, 170), 0.7) if self._sat_drawn and self.footprints is not None else Qt.PenStyle.NoPen)
        for inside, alpha in ((False, 0x40), (True, 0xE6 if self.footprints is None else 0xF0)):
            for src in SOURCES:
                if not self.show_source[src]:
                    continue
                color = SOURCE_COLOR[src] if self.color_by_source else C.TEAL_HI
                p.setBrush(qc(color, alpha))
                p.drawPath(m["paths"][(src, inside)])
        if self.show_area:
            poly = m["poly"]
            p.setBrush(qc(C.TEAL, 0x0C if self._sat_drawn else 0x16))
            p.setPen(QPen(qc(C.TEAL, 0x30), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolygon(poly)
            dash = QPen(QColor(C.TEAL), 1.6, Qt.PenStyle.DashLine)
            dash.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            p.setPen(dash)
            p.drawPolygon(poly)
            if self.show_handles and len(m["outline"]) <= 40:
                p.setBrush(QColor(C.TEXT))
                p.setPen(QPen(QColor(C.TEAL), 2))
                for x, y in m["outline"]:
                    p.drawRoundedRect(QRectF(x - 4.5, y - 4.5, 9, 9), 2.5, 2.5)
        p.end()
        return pm

    def paintEvent(self, _event):
        w, h = self.width(), self.height()
        if w < 10 or h < 10:
            return
        dpr = self.devicePixelRatioF()
        key = (w, h, dpr)
        if self._static is None or self._static_key != key:
            self._static = self._render_static(w, h, dpr)
            self._static_key = key
        p = QPainter(self)
        p.setRenderHint(AA)
        p.drawPixmap(0, 0, self._static)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(0, 0, w, h), self.radius, self.radius)
        p.setClipPath(clip)
        if self._scanning:
            x = w * self._scan_t
            band = QLinearGradient(x - 90, 0, x, 0)
            band.setColorAt(0, qc(C.TEAL, 0))
            band.setColorAt(1, qc(C.TEAL, 70))
            p.fillRect(QRectF(x - 90, 0, 90, h), band)
            p.setPen(QPen(qc(C.TEAL_HI, 230), 2))
            p.drawLine(QPointF(x, 0), QPointF(x, h))
        if self.show_decor:
            self._paint_decor(p, w, h)
        p.setClipping(False)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(C.LINE), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), self.radius, self.radius)

    def _paint_decor(self, p: QPainter, w: int, h: int) -> None:
        # caption pill (top, right side for an RTL reader)
        if self.caption:
            p.setFont(font(12, "semi"))
            tw = p.fontMetrics().horizontalAdvance(self.caption) + 28
            r = QRectF(w - tw - 14, 14, tw, 28)
            p.setPen(QPen(qc(C.LINE), 1))
            p.setBrush(qc(C.INK, 200))
            p.drawRoundedRect(r, 14, 14)
            p.setPen(QColor(C.TEXT))
            p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.caption)
        # north arrow (top left)
        cx, cy = 34.0, 36.0
        p.setPen(QPen(qc(C.LINE), 1))
        p.setBrush(qc(C.INK, 200))
        p.drawEllipse(QPointF(cx, cy), 18, 18)
        arrow = QPolygonF([QPointF(cx, cy - 11), QPointF(cx + 5.5, cy + 8), QPointF(cx, cy + 4), QPointF(cx - 5.5, cy + 8)])
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(C.TEAL_HI))
        p.drawPolygon(arrow)
        # scale bar (bottom left)
        px_per_km = self._model["px_per_km"] if self._model else (w * 0.8) / max(self.width_km, 0.1)
        nice = next((k for k in (0.1, 0.2, 0.5, 1, 2, 5, 10, 20, 50, 100, 200, 500) if k * px_per_km >= 70), 500)
        bar = nice * px_per_km
        y = h - 24
        if self._sat_drawn:                                       # a dark plate keeps the scale readable on imagery
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc(C.INK, 190))
            p.drawRoundedRect(QRectF(10, y - 26, bar + 16, 40), 8, 8)
        self._paint_basemap_ui(p, w, h)
        p.setPen(QPen(QColor(C.TEXT), 2))
        p.drawLine(QPointF(18, y), QPointF(18 + bar, y))
        p.drawLine(QPointF(18, y - 5), QPointF(18, y + 5))
        p.drawLine(QPointF(18 + bar, y - 5), QPointF(18 + bar, y + 5))
        p.setFont(font(11, "semi"))
        text = ("%g km" % nice)
        p.drawText(QRectF(18, y - 22, bar, 16), Qt.AlignmentFlag.AlignCenter, text)

    def _paint_basemap_ui(self, p: QPainter, w: int, h: int) -> None:
        bm = basemap()
        total, late, failed = self._tile_state
        r = self._switch_rect()
        if r is not None:
            p.setPen(QPen(qc(C.LINE), 1))
            p.setBrush(qc(C.INK, 215))
            p.drawRoundedRect(r, 14, 14)
            half = r.width() / 2
            sat_rect = QRectF(r.center().x(), r.top(), half, r.height()).adjusted(2, 2, -2, -2)
            dark_rect = QRectF(r.left(), r.top(), half, r.height()).adjusted(2, 2, -2, -2)
            on = sat_rect if bm.enabled else dark_rect
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc(C.TEAL, 235))
            p.drawRoundedRect(on, 12, 12)
            p.setFont(font(11, "semi"))
            p.setPen(QColor(C.INK) if bm.enabled else QColor(C.TEXT))
            p.drawText(sat_rect, Qt.AlignmentFlag.AlignCenter, tr("قمر صناعي"))
            p.setPen(QColor(C.INK) if not bm.enabled else QColor(C.TEXT))
            p.drawText(dark_rect, Qt.AlignmentFlag.AlignCenter, tr("خريطة داكنة"))
        if self._sat_drawn:
            p.setFont(font(9))
            text = "© " + ATTRIBUTION
            tw = p.fontMetrics().horizontalAdvance(text) + 14
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc(C.INK, 190))
            p.drawRoundedRect(QRectF(w - tw - 14, h - 26, tw, 16), 8, 8)
            p.setPen(QColor(C.MUTE))
            p.drawText(QRectF(w - tw - 14, h - 26, tw, 16), Qt.AlignmentFlag.AlignCenter, text)
        if bm.enabled and self.ring and total and failed >= max(1, total // 2):
            note = tr("تعذّر تحميل صور القمر الصناعي؛ تحقّق من الاتصال")
            p.setFont(font(11, "semi"))
            tw = p.fontMetrics().horizontalAdvance(note) + 28
            nr = QRectF((w - tw) / 2, h - 96 if r is not None else h - 60, tw, 26)
            p.setPen(QPen(qc(C.WARNING, 200), 1))
            p.setBrush(qc(C.INK, 225))
            p.drawRoundedRect(nr, 13, 13)
            p.setPen(QColor(C.TEXT))
            p.drawText(nr, Qt.AlignmentFlag.AlignCenter, note)
