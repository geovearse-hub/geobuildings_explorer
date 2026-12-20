"""Extraction pipeline. Pure Python: runs in a worker thread and talks to the UI only through events.

Events are plain tuples, applied to a JobState on the main thread by `JobState.apply`:
  ("step", index, state, progress)        ("log", level, text)
  ("source", kind, english, state, progress, total)
  ("counts", raw, unique, duplicates, footprint_km2, processed_text)
"""
from __future__ import annotations

import os
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Callable, Dict, List, Optional

from . import google, merge, microsoft, osm, overture, s2
from .aoi import Aoi
from .geom import polygon_area_m2, point_in_ring, ring_centroid, ring_perimeter_m, simplify_ring
from .stats import Building, ResultSet
from .i18n import tr

MAX_TILES = 400
MAX_MS_FILES = 12
MAX_GOOGLE_FILES = 6
MAX_MS_FILE_MB = 500
MAX_GOOGLE_FILE_MB = 900
ABORT_AFTER_FAILURES = 3
PROBE_MIN_TILES = 3          # areas of at least this many tiles are first asked "how many buildings?"
SINGLE_MAX_BUILDINGS = 20000  # up to this many, the whole area is fetched in ONE request instead of tile by tile
MIN_REQUEST_GAP = 0.3        # seconds between Overpass requests, so empty tiles do not hammer the public servers
METER_MIN_S = 2.0           # no speed lines in the first seconds, when the estimate is still noise
WAIT_NOTICE_S = 20.0         # a log line this often while the server is silent
STEP_VALIDATE, STEP_PREPARE, STEP_EXTRACT, STEP_MERGE, STEP_SAVE = range(5)
IMPLEMENTED = ("osm", "microsoft", "google", "overture")     # the quick one first: a problem with it shows before any big download
NAMES = {"osm": "OpenStreetMap", "microsoft": "Microsoft Global Building Footprints", "google": "Google Open Buildings",
         "overture": "Overture Maps Buildings"}
SHORT = {"osm": "OpenStreetMap", "microsoft": "Microsoft", "google": "Google", "overture": "Overture"}
ID_PREFIX = {"osm": "OSM-", "microsoft": "MS-", "google": "GG-", "overture": "OV-"}

Downloader = Callable[..., None]    # (url, destination file, on_progress(received, total), max_bytes=None)


class ExtractionError(Exception):
    pass


@dataclass
class Request:
    aoi: Aoi
    settings: Dict
    sources: List[str]
    area_name: str = ""
    cache_dir: str = ""


class _Filter:
    """Turns raw source buildings into result buildings: AOI test, size and confidence limits, simplification."""

    def __init__(self, aoi: Aoi, cfg: dict):
        self.aoi, self.cfg = aoi, cfg
        self.west, self.south, self.east, self.north = aoi.bbox
        self.min_a, self.max_a = float(cfg.get("min_area", 0)), float(cfg.get("max_area", 1e12))
        self.tol = float(cfg.get("tolerance", 0.5)) if cfg.get("simplify") else 0.0
        self.min_conf = float(cfg.get("min_conf", 0))
        self.seen = set()
        self.raw = self.dup = self.outside = self.small = self.large = self.low_conf = 0

    def __call__(self, b: osm.RawBuilding) -> Optional[Building]:
        self.raw += 1
        key = (b.source, b.id)
        if key in self.seen:
            self.dup += 1
            return None
        self.seen.add(key)
        outer = b.polygons[0][0]
        cx, cy = ring_centroid(outer)
        if not (self.west <= cx <= self.east and self.south <= cy <= self.north and point_in_ring(cx, cy, self.aoi.ring)):
            self.outside += 1
            return None
        if b.conf is not None and b.conf < self.min_conf:
            self.low_conf += 1
            return None
        area = sum(polygon_area_m2(p) for p in b.polygons)
        if area < self.min_a:
            self.small += 1
            return None
        if area > self.max_a:
            self.large += 1
            return None
        polys = [[simplify_ring(r, self.tol) for r in p] for p in b.polygons] if self.tol else b.polygons
        perim = sum(ring_perimeter_m(p[0]) for p in polys)
        prefix = ID_PREFIX.get(b.source, b.source + "-")
        return Building(id=prefix + b.id, source=b.source, polygons=polys, type_ar=b.type_ar, area_m2=area,
                        perimeter_m=perim, centroid=(cx, cy), levels=b.levels, height_m=b.height_m, confidence=b.conf,
                        tags=b.tags if self.cfg.get("f_tags") else {})


class _Ctx:
    def __init__(self, req, emit, cancelled, sleep):
        self.req, self.emit, self.cancelled, self.sleep = req, emit, cancelled, sleep
        self.cfg = req.settings
        self.filter = _Filter(req.aoi, req.settings)

    def log(self, level: str, text: str) -> None:
        self.emit(("log", level, text))

    def check(self) -> None:
        if self.cancelled():
            raise osm.Cancelled()

    def retry_logger(self, label: str):
        return lambda attempt, tries, why: self.log("warning", tr("%s: تعذّر الطلب (%s)؛ المحاولة %d من %d.") % (label, str(why)[:150], attempt, tries))

    def source(self, kind: str, state: str, progress: float, total: int = 0) -> None:
        self.emit(("source", kind, NAMES[kind], state, progress, total))


# =============================================================================== OpenStreetMap
class _Waiting:
    """While a request is pending, writes a line to the log every WAIT_NOTICE_S seconds, so a silent server does not look like a hang."""

    def __init__(self, ctx: "_Ctx", text: str):
        self.ctx, self.text, self.stop = ctx, text, threading.Event()

    def __enter__(self):
        threading.Thread(target=self._run, daemon=True).start()
        return self

    def _run(self) -> None:
        waited = 0.0
        while not self.stop.wait(WAIT_NOTICE_S):
            waited += WAIT_NOTICE_S
            self.ctx.log("info", tr("%s (%d ثانية).") % (self.text, round(waited)))

    def __exit__(self, *exc) -> None:
        self.stop.set()


def _extract_osm(ctx: _Ctx, fetcher: osm.Fetcher, tiles, progress: Callable[[float], None]) -> List[Building]:
    cache = osm.TileCache(os.path.join(ctx.req.cache_dir, "osm")) if ctx.cfg.get("use_cache") and ctx.req.cache_dir else None
    f, kept, failed, consecutive = ctx.filter, [], 0, 0
    last_request = [0.0]

    def ask(query: str, what: str, tries: int = 5) -> dict:
        wait = MIN_REQUEST_GAP - (time.monotonic() - last_request[0])
        if wait > 0:
            ctx.sleep(wait)
        try:
            with _Waiting(ctx, tr("OpenStreetMap: ما زلنا ننتظر ردّ الخادم على ") + what):
                return osm.fetch_query(fetcher, query, cache, tries=tries, sleep=ctx.sleep, on_retry=ctx.retry_logger("OpenStreetMap"), cancelled=ctx.cancelled)
        finally:
            last_request[0] = time.monotonic()

    if len(tiles) >= PROBE_MIN_TILES:
        w, s, e, n = ctx.req.aoi.bbox
        count = None
        try:
            count = osm.count_from_doc(ask(osm.build_count_query(s, w, n, e), tr("سؤال العدد"), tries=2))
        except osm.FetchError as exc:
            ctx.log("warning", tr("OpenStreetMap: تعذّر الفحص السريع للمنطقة (%s)، سأنزّل البلاطات مباشرة.") % str(exc)[:60])
        if count == 0:
            ctx.log("info", tr("OpenStreetMap: لا توجد مبانٍ مسجّلة في هذه المنطقة (فحص سريع بطلب واحد بدل %d بلاطة).") % len(tiles))
            progress(1.0)
            ctx.source("osm", "running", 1.0, 0)
            return []
        if count is not None and count <= SINGLE_MAX_BUILDINGS:
            ctx.log("info", tr("OpenStreetMap: نحو %s مبنى فقط، سأنزّل المنطقة كلها بطلب واحد.") % format(count, ","))
            try:
                doc = ask(osm.build_query(s, w, n, e, osm.SINGLE_TIMEOUT), tr("تنزيل المنطقة"))
                for rb in osm.parse_overpass(doc):
                    b = f(rb)
                    if b is not None:
                        kept.append(b)
                progress(1.0)
                ctx.source("osm", "running", 1.0, len(kept))
                return kept
            except osm.FetchError as exc:
                ctx.log("warning", tr("OpenStreetMap: فشل الطلب الواحد (%s)، سأنزّل بلاطة بلاطة.") % str(exc)[:60])
        elif count is not None:
            ctx.log("info", tr("OpenStreetMap: نحو %s مبنى، سأنزّلها على %d بلاطة.") % (format(count, ","), len(tiles)))
    for i, tile in enumerate(tiles, 1):
        ctx.check()
        try:
            doc = ask(osm.build_query(*tile), tr("البلاطة %d من %d") % (i, len(tiles)))
            consecutive = 0
        except osm.FetchError as exc:
            failed += 1
            consecutive += 1
            ctx.log("error", tr("OpenStreetMap: تعذّر تنزيل البلاطة %d من %d (%s).") % (i, len(tiles), str(exc)[:80]))
            if consecutive >= ABORT_AFTER_FAILURES or failed == len(tiles):
                raise ExtractionError(tr("تعذّر الاتصال بخادم OpenStreetMap بعد عدة محاولات. تحقّق من الإنترنت أو من إعدادات الوكيل في QGIS ثم حاول مجدداً."))
            continue
        for rb in osm.parse_overpass(doc):
            b = f(rb)
            if b is not None:
                kept.append(b)
        progress(i / len(tiles))
        ctx.source("osm", "running", i / len(tiles), len(kept))
        if i == 1 or i == len(tiles) or i % max(1, len(tiles) // 5) == 0:
            ctx.log("info", tr("OpenStreetMap: معالجة البلاطة %d من %d، وصل عدد المباني إلى %s.") % (i, len(tiles), format(len(kept), ",")))
    if failed:
        ctx.log("warning", tr("OpenStreetMap: تعذّر تنزيل %d من %d بلاطة، فالنتائج قد تكون ناقصة في أجزاء من المنطقة.") % (failed, len(tiles)))
    return kept


# =============================================================================== data files (Microsoft, Google)
def _duration(seconds: float) -> str:
    if seconds < 90:
        return tr("نحو %d ثانية") % max(1, round(seconds))
    if seconds < 5400:
        return tr("نحو %d دقيقة") % round(seconds / 60)
    return tr("نحو %.1f ساعة") % (seconds / 3600)


class _Meter:
    """Download progress for the log: one line per 10 %, with size, speed and time left, so a long download is visibly alive."""

    def __init__(self, ctx: "_Ctx", label: str, what: str):
        self.ctx, self.label, self.what = ctx, label, what
        self.t0 = self.step = None

    def __call__(self, got: int, total: int) -> None:
        if not total or total < 5_000_000:     # small files finish before a speed line would help
            return
        now = time.monotonic()
        if self.t0 is None:
            self.t0, self.step = now, 0
            self.ctx.log("info", tr("%s: %s، حجم الملف نحو %d ميغابايت.") % (self.label, self.what, round(total / 1e6)))
        pct = int(got * 100 / total)
        if pct // 10 > self.step and got < total and now - self.t0 >= METER_MIN_S:
            self.step = pct // 10
            speed = got / max(now - self.t0, 1e-3)
            self.ctx.log("info", tr("%s: تم تنزيل %d بالمئة (%d من %d ميغابايت) بسرعة %.1f ميغابايت/ث، المتبقي %s.") % (
                self.label, pct, round(got / 1e6), round(total / 1e6), speed / 1e6, _duration((total - got) / max(speed, 1.0))))
        elif pct // 10 > self.step:
            self.step = pct // 10


def _download(ctx: _Ctx, download: Downloader, url: str, dest: str, label: str, on_bytes=None, max_mb: int = 0) -> str:
    os.makedirs(os.path.dirname(dest), exist_ok=True)

    def call(_attempt: int) -> str:
        part = dest + ".part"
        try:
            download(url, part, on_bytes or (lambda got, total: None), max_mb * 1_000_000 if max_mb else None)
            os.replace(part, dest)
        except OSError as exc:
            raise osm.FetchError(tr("تعذّر حفظ الملف المؤقت: %s") % exc, False)
        finally:
            if os.path.exists(part):
                os.remove(part)
        return dest
    return osm.with_retries(call, 3, ctx.sleep, ctx.retry_logger(label), ctx.cancelled)


def _text(path: str) -> str:
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def _extract_microsoft(ctx: _Ctx, download: Downloader, progress: Callable[[float], None]) -> List[Building]:
    label = SHORT["microsoft"]
    folder = os.path.join(ctx.req.cache_dir or tempfile.gettempdir(), "microsoft")
    cache = microsoft.FileCache(folder, microsoft.CACHE_DAYS)
    cache.purge_old()
    use_cache = bool(ctx.cfg.get("use_cache"))
    try:
        # which release is current?
        readme = cache.path_for(microsoft.README_URL, ".md")
        manifest_url = microsoft.FALLBACK_MANIFEST
        try:
            if not (use_cache and cache.fresh(readme)):
                _download(ctx, download, microsoft.README_URL, readme, label)
            manifest_url = microsoft.latest_manifest_url(_text(readme))
        except osm.FetchError:
            ctx.log("warning", tr("Microsoft: تعذّرت قراءة صفحة المشروع، سيُستخدم آخر فهرس معروف."))
        manifest = cache.path_for(manifest_url, ".csv")
        if not (use_cache and cache.fresh(manifest)):
            ctx.log("info", tr("Microsoft: تنزيل فهرس الملفات."))
            _download(ctx, download, manifest_url, manifest, label)
        quadkeys = microsoft.quadkeys_for_ring(ctx.req.aoi.ring)
        try:
            entries = microsoft.parse_manifest(_text(manifest), set(quadkeys))
        except ValueError as exc:
            raise ExtractionError(tr("فهرس Microsoft بصيغة غير متوقعة (%s). ربما تغيّر موقع البيانات؛ حدّث البلجن أو استخدم OpenStreetMap.") % exc)
    except osm.FetchError as exc:
        raise ExtractionError(tr("تعذّر الوصول إلى بيانات Microsoft (%s). تحقّق من الإنترنت أو من إعدادات الوكيل في QGIS.") % str(exc)[:80])
    files = [e for qk in quadkeys for e in entries.get(qk, [])]
    if not files:
        ctx.log("warning", tr("Microsoft: لا توجد ملفات بيانات تغطي هذه المنطقة؛ قد تكون خارج نطاق التغطية."))
        return []
    if len(files) > MAX_MS_FILES:
        raise ExtractionError(tr("المنطقة تتطلب %d ملف بيانات من Microsoft وهذا كثير (الحد %d). صغّر المنطقة.") % (len(files), MAX_MS_FILES))
    total_mb = sum(e.size for e in files) / 1e6
    ctx.log("info", tr("Microsoft: تغطي المنطقة %d ملف بيانات%s.") % (len(files), tr(" (نحو %d ميغابايت)") % total_mb if total_mb else ""))
    ctx.check()

    f, kept = ctx.filter, []
    n = len(files)
    for i, entry in enumerate(files):
        ctx.check()
        path = cache.path_for(entry.url, ".csv.gz")
        base = i / n

        meter = _Meter(ctx, label, tr("الملف %d من %d") % (i + 1, n))

        def on_bytes(got, total, base=base, meter=meter):
            meter(got, total)
            frac = got / total if total else 0.0
            progress(base + frac * 0.5 / n)
            ctx.source("microsoft", "running", base + frac * 0.5 / n, len(kept))
        if use_cache and cache.fresh(path):
            ctx.log("info", tr("Microsoft: استخدام الملف %d من %d من الذاكرة المؤقتة.") % (i + 1, n))
        else:
            ctx.log("info", tr("Microsoft: تنزيل الملف %d من %d%s.") % (i + 1, n, tr(" (%d ميغابايت)") % round(entry.size / 1e6) if entry.size else ""))
            _download(ctx, download, entry.url, path, label, on_bytes, MAX_MS_FILE_MB)

        def on_parse(frac, base=base):
            progress(base + (0.5 + frac * 0.5) / n)
            ctx.source("microsoft", "running", base + (0.5 + frac * 0.5) / n, len(kept))
        for rb in microsoft.iter_file(path, entry.quadkey, ctx.req.aoi.bbox, on_parse, ctx.cancelled):
            b = f(rb)
            if b is not None:
                kept.append(b)
        ctx.check()
        ctx.log("info", tr("Microsoft: اكتملت معالجة الملف %d من %d، وصل عدد المباني إلى %s.") % (i + 1, n, format(len(kept), ",")))
        if not use_cache:
            try:
                os.remove(path)
            except OSError:
                pass
    return kept


# =============================================================================== Google
def _extract_google(ctx: _Ctx, download: Downloader, progress: Callable[[float], None]) -> List[Building]:
    label = SHORT["google"]
    tokens = s2.tokens_for_ring(ctx.req.aoi.ring, google.LEVEL)
    if len(tokens) > MAX_GOOGLE_FILES:
        raise ExtractionError(tr("المنطقة تتطلب %d ملف بيانات من Google وهذا كثير (الحد %d). صغّر المنطقة.") % (len(tokens), MAX_GOOGLE_FILES))
    cache = microsoft.FileCache(os.path.join(ctx.req.cache_dir or tempfile.gettempdir(), "google"), google.CACHE_DAYS, "gg")
    cache.purge_old()
    use_cache = bool(ctx.cfg.get("use_cache"))
    ctx.log("info", tr("Google: تغطي المنطقة %d خلية بيانات (S2).") % len(tokens))
    f, kept, n, missing = ctx.filter, [], len(tokens), 0
    for i, token in enumerate(tokens):
        ctx.check()
        base = i / n
        found, started = None, False
        for url in google.urls_for(token):
            path = cache.path_for(url, ".csv.gz")
            if use_cache and cache.fresh(path):
                ctx.log("info", tr("Google: استخدام الخلية %d من %d من الذاكرة المؤقتة.") % (i + 1, n))
                found = path
                break
            if not started:
                started = True
                ctx.log("info", tr("Google: تنزيل الخلية %d من %d.") % (i + 1, n))
            meter = _Meter(ctx, label, tr("الخلية %d من %d") % (i + 1, n))

            def on_bytes(got, total, base=base, meter=meter):
                meter(got, total)
                frac = got / total if total else 0.0
                progress(base + frac * 0.5 / n)
                ctx.source("google", "running", base + frac * 0.5 / n, len(kept))
            try:
                _download(ctx, download, url, path, label, on_bytes, MAX_GOOGLE_FILE_MB)
                found = path
                break
            except osm.FetchError as exc:
                if "404" in str(exc):
                    continue                      # try the other file layout, then give up on this cell
                if exc.too_large:
                    raise ExtractionError(str(exc))
                raise ExtractionError(tr("تعذّر الوصول إلى بيانات Google (%s). تحقّق من الإنترنت أو من إعدادات الوكيل في QGIS.") % str(exc)[:80])
        if found is None:
            ctx.log("warning", tr("Google: لا توجد بيانات للخلية %d من %d (قد تكون خارج نطاق التغطية).") % (i + 1, n))
            missing += 1
            continue

        def on_parse(frac, base=base):
            progress(base + (0.5 + frac * 0.5) / n)
            ctx.source("google", "running", base + (0.5 + frac * 0.5) / n, len(kept))
        for rb in google.iter_file(found, token, ctx.req.aoi.bbox, on_parse, ctx.cancelled):
            b = f(rb)
            if b is not None:
                kept.append(b)
        ctx.check()
        ctx.log("info", tr("Google: اكتملت معالجة الخلية %d من %d، وصل عدد المباني إلى %s.") % (i + 1, n, format(len(kept), ",")))
        if not use_cache:
            try:
                os.remove(found)
            except OSError:
                pass
    if missing == n:
        ctx.log("warning", tr("Google: لم يُعثر على أي ملف للمنطقة. إن كانت المنطقة ضمن نطاق التغطية فقد يكون عنوان الملفات قد تغيّر؛ جرّب مصدراً آخر."))
    return kept


# =============================================================================== Overture
OVERTURE_LOG_EVERY = 50000     # a log line per this many rows read
OVERTURE_PROGRESS_SCALE = 60000   # the total is unknown until the read ends, so progress follows n / (n + scale)


def _extract_overture(ctx: _Ctx, reader, progress: Callable[[float], None]) -> List[Building]:
    """Reads the Overture buildings of the area through `reader` (qgis_bridge/overture.py): one filtered read of the whole dataset."""
    f, kept, seen = ctx.filter, [], 0
    ctx.log("info", tr("Overture: الاتصال بالبيانات المفتوحة. قد تستغرق القراءة الأولى بضع دقائق لأن الخادم يبحث عن منطقتك بين ملفات العالم كله."))
    waiting = _Waiting(ctx, tr("Overture: ما زلنا ننتظر ردّ الخادم"))
    waiting.__enter__()
    rows = reader.read(ctx.req.aoi.bbox, ctx.log, ctx.cancelled)
    try:
        for row in rows:
            waiting.stop.set()                                   # rows are flowing: the data speaks for itself now
            seen += 1
            if seen % 500 == 0:
                ctx.check()
            rb = overture.to_raw(row)
            if rb is None:
                continue
            b = f(rb)
            if b is not None:
                kept.append(b)
                if len(kept) > overture.MAX_BUILDINGS:
                    raise ExtractionError(tr("في هذه المنطقة أكثر من %s مبنى في Overture، وهذا فوق ما يتحمّله البلجن (%s). صغّر المنطقة.") % (
                        format(overture.MAX_BUILDINGS, ","), format(overture.MAX_BUILDINGS, ",")))
            if seen % 2000 == 0:
                frac = seen / (seen + OVERTURE_PROGRESS_SCALE)
                progress(frac)
                ctx.source("overture", "running", frac, len(kept))
            if seen % OVERTURE_LOG_EVERY == 0:
                ctx.log("info", tr("Overture: قُرئ %s مبنى حتى الآن، وصل عدد المقبول منها إلى %s.") % (format(seen, ","), format(len(kept), ",")))
    except overture.Unavailable as exc:
        raise ExtractionError(str(exc))
    except overture.ReadError as exc:
        raise ExtractionError(tr("تعذّرت قراءة بيانات Overture (%s). تحقّق من الإنترنت أو من إعدادات الوكيل في QGIS.") % str(exc)[:120])
    finally:
        waiting.stop.set()
        close = getattr(rows, "close", None)
        if close:
            close()                                              # puts the GDAL options back even when the loop ended early
    ctx.check()
    if not seen:
        ctx.log("warning", tr("Overture: لا توجد مبانٍ في بيانات Overture لهذه المنطقة."))
    progress(1.0)
    return kept


# =============================================================================== the job
def run_extraction(req: Request, fetcher: Optional[osm.Fetcher], emit: Callable[[tuple], None],
                   cancelled: Callable[[], bool] = lambda: False,
                   save: Optional[Callable[[ResultSet, Callable[[float], None]], str]] = None,
                   sleep: Callable[[float], None] = time.sleep, download: Optional[Downloader] = None,
                   overlap_area: merge.Overlap = merge.clip_area, overture_reader=None) -> ResultSet:
    aoi, cfg = req.aoi, req.settings
    ctx = _Ctx(req, emit, cancelled, sleep)
    log, check = ctx.log, ctx.check
    step = lambda i, state, p=None: emit(("step", i, state, p))     # noqa: E731

    log("info", tr("بدء مهمة جديدة للمنطقة «%s».") % req.area_name if req.area_name else tr("بدء مهمة جديدة."))
    # 1. validate ---------------------------------------------------------------------------------------------
    step(STEP_VALIDATE, "running", 0.3)
    problem = aoi.validate()
    if problem:
        raise ExtractionError(problem)
    sources = [k for k in IMPLEMENTED if k in req.sources]
    if not sources:
        raise ExtractionError(tr("فعّل مصدراً واحداً على الأقل من صفحة «مصادر بيانات المباني»."))
    if "osm" in sources and fetcher is None or ("microsoft" in sources or "google" in sources) and download is None:
        raise ExtractionError(tr("خدمة الشبكة غير متاحة في هذه البيئة."))
    if "overture" in sources and overture_reader is None:
        raise ExtractionError(tr("قراءة بيانات Overture غير متاحة في هذه البيئة."))
    step(STEP_VALIDATE, "done")
    log("success", tr("تم التحقق من حدود المنطقة: مساحتها نحو %.1f كم².") % aoi.area_km2)
    check()
    # 2. prepare ----------------------------------------------------------------------------------------------
    step(STEP_PREPARE, "running", 0.3)
    tiles = osm.tiles_for_ring(aoi.ring) if "osm" in sources else []
    if "osm" in sources:
        if not tiles:
            raise ExtractionError(tr("تعذّر تقسيم المنطقة إلى بلاطات؛ تحقّق من حدودها."))
        if len(tiles) > MAX_TILES:
            raise ExtractionError(tr("المنطقة تتطلب %d بلاطة وهذا يتجاوز الحد المسموح (%d). صغّر المنطقة وحاول مجدداً.") % (len(tiles), MAX_TILES))
        log("info", tr("OpenStreetMap: تمت فهرسة %d بلاطة لتغطية المنطقة.") % len(tiles))
    for kind in sources:
        ctx.source(kind, "waiting", 0.0)
    step(STEP_PREPARE, "done")
    check()

    # 3. extract ----------------------------------------------------------------------------------------------
    step(STEP_EXTRACT, "running", 0.0)
    by_source: Dict[str, List[Building]] = {}
    failures: Dict[str, str] = {}
    for n, kind in enumerate(sources):
        share = lambda p, n=n: step(STEP_EXTRACT, "running", (n + p) / len(sources))     # noqa: E731
        ctx.source(kind, "running", 0.0)
        try:
            by_source[kind] = (_extract_osm(ctx, fetcher, tiles, share) if kind == "osm" else
                               _extract_microsoft(ctx, download, share) if kind == "microsoft" else
                               _extract_google(ctx, download, share) if kind == "google" else
                               _extract_overture(ctx, overture_reader, share))
        except (ExtractionError, osm.FetchError) as exc:
            if len(sources) == 1:
                raise
            # one source failing must not throw away what the others already brought: carry on and say so
            failures[kind] = str(exc)
            ctx.source(kind, "failed", 0.0, 0)
            log("error", "%s: %s" % (SHORT[kind], exc))
            if len(failures) < len(sources):
                log("warning", tr("%s: تعذّر هذا المصدر، وسأتابع بالمصادر الأخرى؛ ستنقص النتيجة مباني هذا المصدر.") % SHORT[kind])
            continue
        ctx.source(kind, "done", 1.0, len(by_source[kind]))
        log("success", tr("%s: اكتمل استخراج %s مبنى.") % (SHORT[kind], format(len(by_source[kind]), ",")))
        total = sum(len(v) for v in by_source.values())
        emit(("counts", ctx.filter.raw, total, ctx.filter.dup, sum(b.area_m2 for v in by_source.values() for b in v) / 1e6,
              tr("%d من %d مصدراً") % (len(by_source), len(sources))))
    if not by_source:
        raise ExtractionError(tr("تعذّر الحصول على بيانات من أي مصدر: ") + " | ".join("%s: %s" % (SHORT[k], v) for k, v in failures.items()))
    sources = list(by_source)
    step(STEP_EXTRACT, "done")
    f = ctx.filter
    check()

    # 4. merge ------------------------------------------------------------------------------------------------
    step(STEP_MERGE, "running", 0.0)
    strategy = int(cfg.get("merge_index", 0))
    kept, removed = merge.merge_sources(by_source, strategy, float(cfg.get("overlap", 50)), overlap_area,
                                        lambda p: step(STEP_MERGE, "running", p), cancelled)
    check()
    notes = []
    if len(sources) < 2:
        notes.append(tr("مصدر واحد دون دمج بين المصادر"))
    elif strategy == 2:
        notes.append(tr("بقيت جميع المصادر دون دمج بحسب الإعدادات"))
    elif removed:
        notes.append(tr("دُمج %s مبنى متطابقاً بين المصادر") % format(sum(removed.values()), ","))
    else:
        notes.append(tr("لا توجد مبانٍ متطابقة بين المصادر"))
    if failures:
        notes.append(tr("تنبيه: ينقص النتيجة مباني %s لتعذّر هذا المصدر") % tr(" و").join(SHORT[k] for k in failures))
    if f.dup:
        notes.append(tr("أُزيل %s تكراراً عند حدود البلاطات") % format(f.dup, ","))
    if f.outside:
        notes.append(tr("استُبعد %s مبنى خارج الحدود") % format(f.outside, ","))
    if f.small or f.large:
        notes.append(tr("استُبعد %s مبنى بمساحة خارج النطاق") % format(f.small + f.large, ","))
    if f.low_conf:
        notes.append(tr("استُبعد %s مبنى بثقة أقل من %.2f") % (format(f.low_conf, ","), f.min_conf))
    step(STEP_MERGE, "done")
    log("info", tr("، ").join(notes) + ".")
    emit(("counts", f.raw, len(kept), f.dup + sum(removed.values()), sum(x.area_m2 for x in kept) / 1e6, tr("%d مبنى") % len(kept)))

    result = ResultSet(aoi=aoi, buildings=kept, raw_count=f.raw, duplicates=f.dup + sum(removed.values()), outside=f.outside,
                       too_small=f.small, too_large=f.large, missing_tiles=0, tiles=len(tiles), area_name=req.area_name,
                       failed_sources=tuple(failures))
    # 5. save -------------------------------------------------------------------------------------------------
    step(STEP_SAVE, "running", 0.0)
    if save is not None and kept:
        result.output_path = save(result, lambda p: step(STEP_SAVE, "running", p))
        log("success", tr("حُفظت النتائج في %s.") % result.output_path)
    elif not kept:
        log("warning", tr("لم يُعثر على مبانٍ في هذه المنطقة ضمن المعايير الحالية، فلم يُنشأ ملف."))
    step(STEP_SAVE, "done")
    return result
