"""Reads the Overture Maps buildings with GDAL's Parquet driver. GDAL ships with QGIS, so nothing has to be installed, but the
Parquet driver is an optional part of GDAL and old GDAL versions would scan the whole world: `OvertureReader.check()` says plainly
when this QGIS cannot do it, and the other sources keep working.

GDAL talks to the network itself, not through QGIS' network manager, so the proxy that QGIS uses is handed to it explicitly
(`qgis_proxy_options`). No error handler or exception mode is switched on globally: other plugins share the same GDAL.

Two things keep a slow link from looking like a hang. The files that hold the area are found through Overture's catalogue
(STAC) and only those are opened, instead of the footers of all the files of a release. And every GDAL call runs in a helper thread while
`read()` watches it: it notices Stop within a second and says in the log what it is waiting for.
"""
from __future__ import annotations

import contextlib
import gzip
import queue
import threading
import time
from typing import Callable, Dict, Iterator, Optional, Tuple

from qgis.core import QgsBlockingNetworkRequest, QgsFeedback
from qgis.PyQt.QtCore import QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..core import osm, overture
from ..core.i18n import tr
from .network import _Call, _Worker

try:
    from osgeo import gdal, ogr
except ImportError:           # a QGIS without the GDAL Python bindings
    gdal = ogr = None

AWS_SCOPE = "/vsis3/" + overture.BUCKET         # the AWS_* options apply to this bucket only, in every GDAL thread
# a connection that sends nothing for 30 s is dropped and retried, instead of being waited for
HTTP_OPTIONS = {"GDAL_HTTP_CONNECTTIMEOUT": "20", "GDAL_HTTP_TIMEOUT": "240", "GDAL_HTTP_MAX_RETRY": "3", "GDAL_HTTP_RETRY_DELAY": "2",
                "GDAL_HTTP_LOW_SPEED_TIME": "30", "GDAL_HTTP_LOW_SPEED_LIMIT": "500"}
CHECK_EVERY = 500
BATCH = 250                  # rows handed from the GDAL thread to the reader at a time
HEARTBEAT_S = 20.0           # a log line this often while GDAL is busy and nothing arrives
INDEX_TRIES = 4
INDEX_TIMEOUT_MS = 30_000
INDEX_THREADS = 8            # the catalogue is ~240 tiny files; asked in parallel
_INDEX = {}                  # (catalogue root, release) -> [((west, south, east, north), '/vsis3/...parquet'), ...] for the rest of the QGIS session


def qgis_proxy_options() -> Dict[str, str]:
    """GDAL's names for the HTTP proxy configured in QGIS (Settings > Options > Network); {} when there is none."""
    try:
        from qgis.core import QgsNetworkAccessManager
        from qgis.PyQt.QtNetwork import QNetworkProxy
        proxy = QgsNetworkAccessManager.instance().fallbackProxy()
        http = getattr(QNetworkProxy, "HttpProxy", None) or QNetworkProxy.ProxyType.HttpProxy
        if proxy.type() != http or not proxy.hostName():
            return {}
        options = {"GDAL_HTTP_PROXY": "%s:%d" % (proxy.hostName(), proxy.port())}
        if proxy.user():
            options["GDAL_HTTP_PROXYUSERPWD"] = "%s:%s" % (proxy.user(), proxy.password())
        return options
    except Exception:     # noqa: BLE001 - a proxy lookup must never stop the read; GDAL still honours HTTPS_PROXY from the environment
        return {}


_cfg_lock = threading.Lock()
_cfg_users = 0
_cfg_saved: Dict[str, Optional[str]] = {}
_cfg_scoped = set()


@contextlib.contextmanager
def _config(scoped: Dict[str, str], plain: Dict[str, str]):
    """Sets the GDAL options for as long as any read is running and puts every one of them back when the last one ends.
    (A read that was stopped can still be finishing its last network call when the next one starts: they share the options.)"""
    global _cfg_users
    with _cfg_lock:
        for k in plain:
            _cfg_saved.setdefault(k, gdal.GetConfigOption(k))
        for k, v in scoped.items():
            gdal.SetPathSpecificOption(AWS_SCOPE, k, v)
            _cfg_scoped.add(k)
        for k, v in plain.items():
            gdal.SetConfigOption(k, v)
        _cfg_users += 1
    try:
        yield
    finally:
        with _cfg_lock:
            _cfg_users -= 1
            if _cfg_users == 0:
                for k in _cfg_scoped:
                    gdal.SetPathSpecificOption(AWS_SCOPE, k, None)
                for k, v in _cfg_saved.items():
                    gdal.SetConfigOption(k, v)
                _cfg_scoped.clear()
                _cfg_saved.clear()


class _Stopped(Exception):
    """The reader went away (Stop was pressed): the helper thread leaves quietly."""


def _short(url: str) -> str:
    return url.split("://", 1)[-1][-70:]


def _get_once(url: str, call) -> str:
    """One GET through QGIS' own network stack (its proxy and certificates, and compressed answers unpacked), like a browser."""
    request = QNetworkRequest(QUrl(url))
    request.setRawHeader(b"User-Agent", osm.USER_AGENT.encode("ascii", "ignore"))
    # the index is already kept in memory; QGIS' shared cache must neither answer for a new release nor hold these files
    request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
    request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
    if hasattr(request, "setTransferTimeout"):
        request.setTransferTimeout(INDEX_TIMEOUT_MS)
    net, feedback = QgsBlockingNetworkRequest(), QgsFeedback()
    with call.lock:
        if call.stopped.is_set():
            raise _Stopped()
        call.active.add(feedback)
    try:
        code = net.get(request, True, feedback)        # True: ask the server, do not answer from the cache
    finally:
        with call.lock:
            call.active.discard(feedback)
    if call.stopped.is_set():
        raise _Stopped()
    status = net.reply().attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    if code != QgsBlockingNetworkRequest.ErrorCode.NoError or not status:
        raise overture.ReadError("%s: %s" % (_short(url), "HTTP %d" % int(status) if status and int(status) != 200 else net.errorMessage() or tr("لا يوجد ردّ")))
    data = bytes(net.reply().content())
    if not data:
        raise overture.ReadError("%s: %s" % (_short(url), tr("ردّ فارغ")))
    try:
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        return data.decode("utf-8")
    except (OSError, EOFError, ValueError) as exc:
        raise overture.ReadError("%s: %s" % (_short(url), exc))


def _read_url(url: str, call) -> str:
    """`_get_once` repeated: among hundreds of small requests on a weak link, one failing once is normal."""
    for attempt in range(1, INDEX_TRIES):
        try:
            return _get_once(url, call)
        except overture.ReadError:
            if call.stopped.wait(attempt):
                raise _Stopped()
    return _get_once(url, call)


def _listing():
    """Names in the releases folder; None when it cannot be listed (the caller falls back to a known release)."""
    try:
        return gdal.ReadDir(overture.RELEASES_PATH)
    except RuntimeError:
        return None


def _value(feature, i):
    """A field of the feature, None when the column is missing from this release or the value is null."""
    return feature.GetField(i) if i is not None and feature.IsFieldSetAndNotNull(i) else None


class OvertureReader:
    """`read(bbox, log, cancelled)` yields the rows described in core/overture.py for the buildings that touch `bbox`."""

    def __init__(self, options: Optional[Dict[str, str]] = None, release: str = "", proxy: Optional[Callable[[], Dict[str, str]]] = None,
                 stac_root: str = overture.STAC_ROOT, heartbeat: float = HEARTBEAT_S):
        self.options = dict(options or {})      # extra GDAL options; the tests point AWS_S3_ENDPOINT at a local server
        self.release = release                  # a fixed release instead of the newest one (tests)
        self._proxy = qgis_proxy_options if proxy is None else proxy
        self.stac_root = stac_root              # where the file catalogue lives (tests: a local server)
        self.heartbeat = heartbeat              # seconds of silence before the log says what is being waited for

    # ------------------------------------------------------------------ what this QGIS can do
    @staticmethod
    def check() -> None:
        if gdal is None or ogr is None:
            raise overture.Unavailable(tr("نسخة QGIS هذه لا تتضمن وحدة GDAL لبايثون، فلا يمكنها قراءة بيانات Overture. استخدم المصادر الأخرى."))
        if int(gdal.VersionInfo() or 0) < overture.MIN_GDAL:
            raise overture.Unavailable(tr("إصدار GDAL في QGIS (%s) أقدم من %s، وهو لازم لقراءة بيانات Overture بسرعة. حدّث QGIS أو استخدم المصادر الأخرى.")
                                       % (gdal.VersionInfo("RELEASE_NAME"), overture.MIN_GDAL_TEXT))
        if ogr.GetDriverByName("Parquet") is None:
            raise overture.Unavailable(tr("نسخة GDAL في QGIS مبنية بلا مشغّل Parquet، وهو لازم لقراءة بيانات Overture. استخدم نسخة QGIS تدعمه أو المصادر الأخرى."))

    @classmethod
    def available(cls) -> bool:
        try:
            cls.check()
            return True
        except overture.Unavailable:
            return False

    # ------------------------------------------------------------------ reading
    def _options(self) -> Tuple[Dict[str, str], Dict[str, str]]:
        scoped = {"AWS_NO_SIGN_REQUEST": "YES", "AWS_REGION": "us-west-2"}
        plain = dict(HTTP_OPTIONS)
        plain.update(self._proxy())
        for k, v in self.options.items():
            (scoped if k.startswith("AWS_") else plain)[k] = v
        return scoped, plain

    def read(self, bbox, log: Callable[[str, str], None], cancelled: Callable[[], bool]) -> Iterator[dict]:
        """Yields the rows. The GDAL work happens in a helper thread; this generator relays what it finds, writes the helper's log
        lines, says every `heartbeat` seconds what is being waited for, and returns within a second of `cancelled()` turning true."""
        self.check()
        out = queue.Queue(maxsize=8)
        stop = threading.Event()
        state = {"step": tr("الاتصال بخادم Overture")}
        threading.Thread(target=self._work, args=(bbox, out, stop, state), daemon=True, name="overture-read").start()
        began = last = time.monotonic()
        try:
            while True:
                try:
                    kind, *payload = out.get(timeout=min(1.0, max(0.05, self.heartbeat)))
                except queue.Empty:
                    if cancelled():
                        return
                    now = time.monotonic()
                    if now - last >= self.heartbeat:
                        last = now
                        log("info", tr("Overture: ما زلنا في خطوة «%s» (%d ثانية).") % (state["step"], round(now - began)))
                    continue
                last = time.monotonic()
                if kind == "log":
                    log(payload[0], payload[1])
                elif kind == "rows":
                    for row in payload[0]:
                        yield row
                elif kind == "error":
                    raise payload[0]
                else:                                    # "done"
                    return
                if cancelled():
                    return
        finally:
            stop.set()                                   # a helper still inside a network call leaves as soon as it returns

    # ---- the helper thread
    def _work(self, bbox, out, stop, state) -> None:
        def put(*item):
            while True:
                if stop.is_set():
                    raise _Stopped()
                try:
                    out.put(item, timeout=0.5)
                    return
                except queue.Full:
                    continue

        scoped, plain = self._options()
        try:
            with _config(scoped, plain):
                gdal.PushErrorHandler("CPLQuietErrorHandler")      # errors are read back with GetLastErrorMsg and reported in the plugin's own log
                try:
                    self._pipeline(bbox, put, stop, state)
                finally:
                    gdal.PopErrorHandler()
            put("done")
        except _Stopped:
            return
        except BaseException as exc:                      # noqa: BLE001 - whatever went wrong is handed to the reader, which raises it
            try:
                put("error", exc)
            except _Stopped:
                return

    def _pipeline(self, bbox, put, stop, state) -> None:
        gdal.VSICurlPartialClearCache(AWS_SCOPE)          # GDAL caches listings and ranges for the whole QGIS session: a new release must be seen
        state["step"] = tr("قراءة قائمة إصدارات Overture")
        release = self.release or overture.newest_release(_listing())
        if not release:
            release = overture.FALLBACK_RELEASE
            put("log", "warning", tr("Overture: تعذّرت قراءة قائمة الإصدارات، سأستخدم الإصدار %s.") % release)
        put("log", "info", tr("Overture: قراءة الإصدار %s.") % release)
        files = self._files(release, bbox, put, stop, state)
        if not files:
            put("log", "warning", tr("Overture: لا يوجد في Overture ملف يغطي هذه المنطقة."))
            return
        for n, path in enumerate(files, 1):
            self._read(path, bbox, put, stop, state, tr("قراءة المباني من الملف %d من %d") % (n, len(files)))

    def _files(self, release, bbox, put, stop, state):
        """The Parquet files (/vsis3/...) whose area touches `bbox`. Without the catalogue the read fails: opening every file
        of the release instead takes far longer than anyone waits."""
        key = (self.stac_root, release)
        index = _INDEX.get(key)
        if index is None:
            state["step"] = tr("قراءة فهرس ملفات Overture")
            began = time.monotonic()
            try:
                index = self._index(release, stop, state)
            except overture.ReadError as exc:
                raise overture.ReadError(tr("فهرس الملفات: %s") % str(exc)[:150])
            _INDEX[key] = index
            put("log", "info", tr("Overture: قُرئ فهرس %d ملفاً في %d ثانية.") % (len(index), round(time.monotonic() - began)))
        chosen = [path for box, path in index if overture.intersects(box, bbox)]
        put("log", "info", tr("Overture: منطقتك داخل %d من %d ملفاً، وسأقرأ هذه فقط.") % (len(chosen), len(index)))
        return chosen

    def _index(self, release, stop, state):
        """Reads the catalogue in Qt threads (request time limits need them); Stop cancels every request in flight."""
        base = overture.stac_collection_url(release, self.stac_root)
        call, todo, found, failed = _Call(), queue.Queue(), {}, []
        urls = []

        def collection():
            try:
                urls.extend(overture.item_urls(_read_url(base, call), base))
                if not urls:
                    failed.append(overture.ReadError("%s: %s" % (_short(base), tr("الفهرس لا يضم ملفات"))))
            except _Stopped:
                pass
            except Exception as exc:                      # noqa: BLE001 - handed to the reader below
                failed.append(exc if isinstance(exc, overture.ReadError) else overture.ReadError("%s: %s" % (_short(base), exc)))

        def items():
            while not call.stopped.is_set() and not failed:
                try:
                    i, url = todo.get_nowait()
                except queue.Empty:
                    return
                try:
                    found[i] = overture.parse_item(_read_url(url, call), release)
                    state["step"] = tr("قراءة فهرس ملفات Overture (%d من %d)") % (len(found), len(urls))
                except _Stopped:
                    return
                except Exception as exc:                  # noqa: BLE001 - handed to the reader below
                    failed.append(exc if isinstance(exc, overture.ReadError) else overture.ReadError("%s: %s" % (_short(url), exc)))

        def run(fn, count):
            threads = [_Worker(fn) for _ in range(count)]
            for t in threads:
                t.start()
            try:
                for t in threads:
                    while not t.wait(200):
                        if stop.is_set():
                            raise _Stopped()
            finally:                                      # a QThread must never be dropped while it runs
                if stop.is_set():
                    call.stop()
                for t in threads:
                    t.wait()
            if failed:
                raise failed[0]

        run(collection, 1)
        for i, url in enumerate(urls):
            todo.put((i, url))
        run(items, min(INDEX_THREADS, len(urls)))
        return [found[i] for i in range(len(urls))]

    def _read(self, path, bbox, put, stop, state, step) -> None:
        """Opens one Parquet file and hands over the rows inside `bbox`."""
        state["step"] = step
        gdal.ErrorReset()
        try:
            ds = gdal.OpenEx(path, gdal.OF_VECTOR | gdal.OF_READONLY, allowed_drivers=["Parquet"])
            layer = ds.GetLayer(0) if ds is not None else None
        except RuntimeError as exc:                        # GDAL with exceptions switched on (by another plugin, or GDAL 4)
            raise overture.ReadError(str(exc))
        if layer is None:
            raise overture.ReadError(gdal.GetLastErrorMsg() or tr("تعذّر فتح بيانات Overture"))
        try:
            batch = []
            for row in self._rows(layer, bbox, stop.is_set):
                batch.append(row)
                if len(batch) >= BATCH:
                    put("rows", batch)
                    batch = []
            if batch:
                put("rows", batch)
        finally:
            layer = ds = None

    @staticmethod
    def _rows(layer, bbox, cancelled) -> Iterator[dict]:
        defn = layer.GetLayerDefn()
        index = {defn.GetFieldDefn(i).GetName(): i for i in range(defn.GetFieldCount())}
        if "id" not in index:
            raise overture.ReadError(tr("أعمدة بيانات Overture ليست كما هو متوقع؛ ربما تغيّر مخطط البيانات."))
        layer.SetIgnoredFields([name for name in index if name not in overture.FIELDS])      # names, roofs, facades... are never decoded
        west, south, east, north = bbox
        layer.SetSpatialFilterRect(west, south, east, north)
        slot = {name: index.get(name) for name in overture.FIELDS}
        gdal.ErrorReset()
        n = 0
        while True:
            try:
                feature = layer.GetNextFeature()
            except RuntimeError as exc:
                raise overture.ReadError(str(exc))
            if feature is None:
                break
            n += 1
            if n % CHECK_EVERY == 0 and cancelled():
                return
            geometry = feature.GetGeometryRef()
            if geometry is None:
                continue

            yield {"id": _value(feature, slot["id"]), "wkb": bytes(geometry.ExportToIsoWkb()), "class": _value(feature, slot["class"]),
                   "subtype": _value(feature, slot["subtype"]), "height": _value(feature, slot["height"]),
                   "num_floors": _value(feature, slot["num_floors"]), "sources": _value(feature, slot["sources"]),
                   "underground": bool(_value(feature, slot["is_underground"]))}
        if gdal.GetLastErrorType() >= gdal.CE_Failure:
            raise overture.ReadError(gdal.GetLastErrorMsg())
