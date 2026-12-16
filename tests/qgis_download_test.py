"""Real QGIS network stack against the local fake server: chunked parallel download, Range-less servers, retries of one chunk,
size guard, cancel, and the client-side deadline of Overpass requests.  Usage: python tests/qgis_download_test.py"""
import hashlib, os, sys, tempfile, threading, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from qgis.core import QgsFeedback
from qgis.PyQt.QtCore import QTimer
from qgis_smoke import Iface  # noqa: E402,F401  (starts QgsApplication)
from fake_overpass import Server  # noqa: E402
from geobuildings_explorer.core import osm
from geobuildings_explorer.qgis_bridge import network
from geobuildings_explorer.qgis_bridge.network import QgisDownloader, QgisFetcher

results = []


def check(name, cond, extra=""):
    results.append(bool(cond))
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else "  -> %r" % (extra,)))


tmp = tempfile.mkdtemp(prefix="gb_dl_")
srv = Server()
data = os.urandom(4_000_000)
sha = hashlib.sha1(data).hexdigest()
srv.routes["/big.bin"] = data
srv.routes["/small.bin"] = data[:1000]
URL, SMALL = srv.base + "/big.bin", srv.base + "/small.bin"


def fetch(dl, url=URL, name="out.bin", max_bytes=None):
    dest = os.path.join(tmp, name)
    seen = []
    t = time.time()
    dl(url, dest, lambda got, total: seen.append((got, total)), max_bytes)
    return time.time() - t, dest, seen


def same(dest):
    with open(dest, "rb") as fh:
        return hashlib.sha1(fh.read()).hexdigest() == sha


# 1. one stream vs several connections on a link limited to ~1 MB/s per connection
print("-- 1", flush=True)
srv.rate = 1_000_000
t_one, dest, _ = fetch(QgisDownloader(parallel=1, chunk=64 << 20))
check("single stream: correct file", same(dest))
srv.ranges.clear()
t_par, dest, seen = fetch(QgisDownloader(parallel=6, chunk=500_000))
check("chunked download: identical bytes", same(dest) and os.path.getsize(dest) == len(data))
check("chunked download: used Range requests", len(srv.ranges) == 8 and srv.ranges[0] == "bytes=0-499999", srv.ranges)
check("chunked download is much faster than one stream (%.1fs vs %.1fs)" % (t_par, t_one), t_par < t_one * 0.6, (t_par, t_one))
check("progress: ends at total, never goes backwards", seen and seen[-1] == (len(data), len(data)) and all(b[0] >= a[0] for a, b in zip(seen, seen[1:])), seen[-3:])
srv.rate = 0

# 2. small files: one request, no extra
print("-- 2", flush=True)
srv.ranges.clear()
_, dest, _ = fetch(QgisDownloader(), SMALL, "small.bin")
check("small file in one ranged request", len(srv.ranges) == 1 and open(dest, "rb").read() == data[:1000], srv.ranges)

# 3. a server that ignores Range
print("-- 3", flush=True)
srv.no_range = True
_, dest, seen = fetch(QgisDownloader(parallel=6, chunk=500_000))
check("server without Range: whole file in the first answer", same(dest) and seen and seen[-1][0] == len(data), seen[-2:])
srv.no_range = False

# 4. one chunk fails once (503) and is repeated; the others are kept
print("-- 4", flush=True)
srv.ranges.clear()
srv.flaky_once = {1_000_000}
_, dest, _ = fetch(QgisDownloader(parallel=4, chunk=500_000))
check("failed chunk is retried, the others are kept", same(dest) and sum(1 for r in srv.ranges if r.startswith("bytes=1000000-")) >= 2 and len(srv.ranges) <= 12, srv.ranges)

# 5. size guard
print("-- 5", flush=True)
srv.ranges.clear()
try:
    fetch(QgisDownloader(parallel=4, chunk=500_000), max_bytes=1_000_000)
    check("size guard (ranged)", False)
except osm.FetchError as exc:
    check("size guard (ranged): refused after the first chunk, not retriable", "كبير" in str(exc) and not exc.retriable and len(srv.ranges) == 1, (str(exc), srv.ranges))
srv.no_range = True
try:
    fetch(QgisDownloader(parallel=4, chunk=500_000), max_bytes=1_000_000)
    check("size guard (no Range)", False)
except osm.FetchError as exc:
    check("size guard (no Range server): refused", "كبير" in str(exc) and not exc.retriable, str(exc))
srv.no_range = False

# 6. missing file is a clear, non-retriable error
print("-- 6", flush=True)
try:
    fetch(QgisDownloader(), srv.base + "/nothing.bin")
    check("404", False)
except osm.FetchError as exc:
    check("404 -> not retriable", "404" in str(exc) and not exc.retriable, str(exc))

# 7. cancel in the middle of a slow chunked download
print("-- 7", flush=True)
srv.rate = 300_000
fb = QgsFeedback()
threading.Timer(0.8, fb.cancel).start()
t = time.time()
try:
    fetch(QgisDownloader(fb, parallel=6, chunk=500_000))
    check("cancel", False)
except osm.Cancelled:
    check("cancel: stops promptly (%.1fs)" % (time.time() - t), time.time() - t < 4.0, time.time() - t)
time.sleep(0.6)
check("cancel: worker threads are gone", threading.active_count() <= 3, threading.enumerate())
srv.rate = 0

# 8. Overpass: the client gives up soon after the query's own deadline instead of waiting on a silent server
print("-- 8", flush=True)
osm.CLIENT_MARGIN_S = 1
fetcher = QgisFetcher()
q = "[out:json][timeout:1];way[\"building\"](30,31,30.01,31.01);out body geom;"
srv.stall = 1
t = time.time()
try:
    fetcher(srv.url, ("data=" + q).encode())
    check("silent server", False)
except osm.FetchError as exc:
    el = time.time() - t
    check("silent server: gives up after ~2s, retriable (%.1fs)" % el, exc.retriable and 1.2 < el < 5.0, (str(exc), el))
srv.stall = 1
osm.OVERPASS_ENDPOINTS[:] = [srv.url, srv.url]
t = time.time()
doc = osm.fetch_overpass(fetcher, q, tries=2, sleep=lambda s: None)
check("silent server: second try answers (%.1fs)" % (time.time() - t), "elements" in doc and time.time() - t < 7.0, time.time() - t)
time.sleep(7)    # let the stalled handler thread finish before closing
srv.close()
print("qgis_download_test: %d/%d passed" % (sum(results), len(results)))
sys.exit(0 if all(results) else 1)
