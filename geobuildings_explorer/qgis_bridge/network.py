"""HTTP for the extraction worker through QGIS' own network stack (honours the user's proxy and certificates)."""
from __future__ import annotations

import os
import queue
import re
import threading
import time
from urllib.parse import unquote

from qgis.core import QgsBlockingNetworkRequest, QgsFeedback
from qgis.PyQt.QtCore import QByteArray, QThread, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..core import osm
from ..core.i18n import tr

RETRIABLE_HTTP = {408, 425, 429, 500, 502, 503, 504}
HTTP_TEXT = {404: "الملف غير موجود (404)", 403: "الوصول مرفوض (403)", 429: "الخادم مشغول (429)", 502: "بوابة غير صالحة (502)", 503: "الخادم غير متاح مؤقتاً (503)",
             504: "انتهت مهلة الخادم (504)", 400: "استعلام غير صالح (400)"}


class QgisFetcher:
    """Callable `(url, body) -> bytes`; safe to call from a QgsTask thread. Cancel through `feedback`."""

    def __init__(self, feedback: QgsFeedback = None):
        self.feedback = feedback or QgsFeedback()

    def __call__(self, url: str, body: bytes) -> bytes:
        if self.feedback.isCanceled():
            raise osm.Cancelled()
        request = QNetworkRequest(QUrl(url))
        request.setHeader(QNetworkRequest.KnownHeaders.ContentTypeHeader, "application/x-www-form-urlencoded")
        request.setRawHeader(b"User-Agent", osm.USER_AGENT.encode("ascii", "ignore"))
        request.setRawHeader(b"Accept", b"application/json")
        if hasattr(request, "setTransferTimeout"):
            # the client gives up shortly after the server's own deadline instead of waiting minutes on a silent server
            request.setTransferTimeout(int((osm.query_timeout(unquote(body.decode("utf-8", "replace"))) + osm.CLIENT_MARGIN_S) * 1000))
        net = QgsBlockingNetworkRequest()
        code = net.post(request, QByteArray(body), True, self.feedback)
        if self.feedback.isCanceled():
            raise osm.Cancelled()
        if code == QgsBlockingNetworkRequest.ErrorCode.NoError:
            if not net.reply().attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute):
                raise osm.FetchError(tr("انتهت مهلة الاتصال"), True)     # Qt aborted a silent connection and reports no error
            return bytes(net.reply().content())
        status = net.reply().attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        status = int(status) if status else 0
        raise _status_error(net, code)


def _status_error(net, code) -> osm.FetchError:
    status = net.reply().attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
    status = int(status) if status else 0
    if status:
        # a "successful" status with a failed reply means the connection broke mid-answer: worth repeating
        exc = osm.FetchError(tr(HTTP_TEXT[status]) if status in HTTP_TEXT else tr("خطأ من الخادم (%d)") % status, status in RETRIABLE_HTTP or status in (200, 206))
    elif code == QgsBlockingNetworkRequest.ErrorCode.TimeoutError:
        exc = osm.FetchError(tr("انتهت مهلة الاتصال"), True)
    else:
        exc = osm.FetchError(tr("تعذّر الاتصال بالشبكة"), True)
    exc.status = status
    return exc


class _Worker(QThread):
    """A real Qt thread (plain Python threads cannot run Qt timers, which the request timeouts need)."""

    def __init__(self, fn):
        super().__init__()
        self._fn = fn

    def run(self) -> None:
        self._fn()


def _total_from_content_range(text: str):
    m = re.match(r"\s*bytes\s+(\d+)-(\d+)/(\d+)\s*$", text)
    return int(m.group(3)) if m else None


CHUNK_BYTES = 8 * 1024 * 1024
PARALLEL_CHUNKS = 6
CHUNK_TRIES = 4
CHUNK_TIMEOUT_MS = 60_000      # a chunk that receives nothing for a minute is retried, not waited for


class _Call:
    """State of one file download: every in-flight request has its own QgsFeedback, and stopping cancels them all.
    (One feedback shared by several threads, cancelled from yet another, can leave a request waiting for ever.)"""

    def __init__(self):
        self.lock = threading.Lock()
        self.stopped = threading.Event()
        self.active = set()

    def stop(self) -> None:
        with self.lock:
            self.stopped.set()
            for fb in list(self.active):
                fb.cancel()


class QgisDownloader:
    """Callable `(url, destination, on_progress(received, total), max_bytes=None)`: saves a (possibly large) file.

    The file is fetched in `chunk` byte ranges over several connections at once, which is much faster than one stream on
    long-distance links, and a dropped connection only repeats that chunk. A server that ignores Range simply sends the whole
    file in the first answer. Cancel through `feedback`; a file larger than `max_bytes` is refused as soon as its size is known."""

    def __init__(self, feedback: QgsFeedback = None, parallel: int = PARALLEL_CHUNKS, chunk: int = CHUNK_BYTES):
        self.feedback = feedback or QgsFeedback()
        self.parallel, self.chunk = max(1, parallel), max(1, chunk)

    def _get(self, call: _Call, url: str, first=None, last=None, progress=None):
        request = QNetworkRequest(QUrl.fromEncoded(url.encode("utf-8")))   # keep %24 and friends exactly as given
        request.setRawHeader(b"User-Agent", osm.USER_AGENT.encode("ascii", "ignore"))
        request.setRawHeader(b"Accept-Encoding", b"gzip")     # stated by us, so Qt does not unpack .gz files behind our back
        # big data files must not pass through (or poison) QGIS' shared network cache
        request.setAttribute(QNetworkRequest.Attribute.CacheLoadControlAttribute, QNetworkRequest.CacheLoadControl.AlwaysNetwork)
        request.setAttribute(QNetworkRequest.Attribute.CacheSaveControlAttribute, False)
        if first is not None:
            request.setRawHeader(b"Range", b"bytes=%d-%d" % (first, last))
        if hasattr(request, "setTransferTimeout"):
            request.setTransferTimeout(CHUNK_TIMEOUT_MS)
        net = QgsBlockingNetworkRequest()
        if progress is not None:
            net.downloadProgress.connect(progress)
        fb = QgsFeedback()
        with call.lock:
            if call.stopped.is_set():
                raise osm.Cancelled()
            call.active.add(fb)
        try:
            code = net.get(request, True, fb)
        finally:
            with call.lock:
                call.active.discard(fb)
        if call.stopped.is_set() or fb.isCanceled():
            raise osm.Cancelled()
        if code != QgsBlockingNetworkRequest.ErrorCode.NoError:
            raise _status_error(net, code)
        reply = net.reply()
        status = reply.attribute(QNetworkRequest.Attribute.HttpStatusCodeAttribute)
        if not status:                              # no HTTP answer at all: Qt aborted a silent connection
            exc = osm.FetchError(tr("انتهت مهلة الاتصال"), True)
            exc.status = 0
            raise exc
        content = reply.content()
        announced = bytes(reply.rawHeader(b"Content-Length")).decode("ascii", "replace").strip()
        if announced.isdigit() and int(announced) != len(content):
            exc = osm.FetchError(tr("انقطع الاتصال قبل اكتمال الجزء"), True)
            exc.status = 0
            raise exc
        return int(status), bytes(reply.rawHeader(b"Content-Range")).decode("ascii", "replace"), content

    @staticmethod
    def _write(path: str, content) -> None:
        with open(path, "wb") as fh:
            try:
                fh.write(memoryview(content))      # no second copy of a large body
            except TypeError:
                fh.write(bytes(content))

    def __call__(self, url: str, dest: str, on_progress, max_bytes=None) -> None:
        if self.feedback.isCanceled():
            raise osm.Cancelled()
        call = _Call()
        self.feedback.canceled.connect(call.stop)
        try:
            self._download(call, url, dest, on_progress, max_bytes)
        finally:
            try:
                self.feedback.canceled.disconnect(call.stop)
            except TypeError:
                pass

    def _too_big(self, total) -> osm.FetchError:
        exc = osm.FetchError(tr("حجم الملف كبير جداً (%d ميغابايت)؛ صغّر المنطقة أو استخدم مصدراً آخر.") % round(total / 1e6), False)
        exc.too_large = True
        return exc

    def _download(self, call, url, dest, on_progress, max_bytes) -> None:
        too_big = []

        def first_progress(got, total):            # only matters when the server ignores Range and streams everything
            if total > self.chunk:                 # a Range answer never exceeds one chunk
                if max_bytes and total > max_bytes and not too_big:
                    too_big.append(int(total))
                    call.stop()
                on_progress(int(got), int(total))

        def first(rng):
            try:
                return self._get(call, url, 0 if rng else None, self.chunk - 1 if rng else None, first_progress)
            except osm.Cancelled:
                if too_big:
                    raise self._too_big(too_big[0])
                raise
        try:
            status, crange, content = first(True)
        except osm.FetchError as exc:
            if getattr(exc, "status", 0) not in (200, 206, 416, 501):
                raise
            status, crange, content = first(False)  # a server or proxy that mishandles Range: ask for the whole file the plain way
        total = _total_from_content_range(crange) if status == 206 else None
        if total is None:                          # 200: the whole file came in one answer
            if max_bytes and len(content) > max_bytes:
                raise self._too_big(len(content))
            self._write(dest, content)
            on_progress(len(content), len(content))
            return
        if max_bytes and total > max_bytes:
            raise self._too_big(total)
        self._write(dest, content)
        got = len(content)
        ranges = [(a, min(a + self.chunk, total) - 1) for a in range(got, total, self.chunk)]
        if ranges:
            self._fetch_rest(call, url, dest, ranges, total, got, on_progress)
        if os.path.getsize(dest) != total:
            raise osm.FetchError(tr("الملف المنزَّل ناقص"), True)
        on_progress(total, total)

    def _fetch_rest(self, call, url, dest, ranges, total, got, on_progress) -> None:
        todo = queue.Queue()
        for r in ranges:
            todo.put(r)
        lock = threading.Lock()
        done, errors = [got], []
        fh = open(dest, "r+b")

        def worker():
            while not call.stopped.is_set():
                try:
                    first, last = todo.get_nowait()
                except queue.Empty:
                    return
                for attempt in range(CHUNK_TRIES):
                    if call.stopped.is_set():
                        return
                    try:
                        status, _cr, data = self._get(call, url, first, last)
                        if status != 206 or len(data) != last - first + 1:
                            raise osm.FetchError(tr("جزء غير مكتمل من الملف"), True)
                        with lock:
                            fh.seek(first)
                            try:
                                fh.write(memoryview(data))
                            except TypeError:
                                fh.write(bytes(data))
                            done[0] += last - first + 1
                        break
                    except osm.Cancelled:
                        return
                    except osm.FetchError as exc:
                        if not exc.retriable or attempt == CHUNK_TRIES - 1:
                            errors.append(exc)
                            call.stop()
                            return
                        call.stopped.wait(min(2 ** attempt, 8))

        threads = [_Worker(worker) for _ in range(min(self.parallel, len(ranges)))]
        try:
            for t in threads:
                t.start()
            while any(t.isRunning() for t in threads):
                time.sleep(0.15)
                if self.feedback.isCanceled():     # this thread runs no event loop here, so the signal alone may not arrive
                    call.stop()
                on_progress(min(done[0], total), total)
            for t in threads:
                t.wait()
        finally:
            fh.close()
        if errors:
            raise errors[0]
        if self.feedback.isCanceled():
            raise osm.Cancelled()
