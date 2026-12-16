"""Fake Overpass API: a deterministic lattice of small houses; neighbouring tiles return the same buildings twice."""
import json, math, re, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote


def sq(x, y, d=0.0002):
    return [{"lat": y, "lon": x}, {"lat": y, "lon": x + d}, {"lat": y + d, "lon": x + d}, {"lat": y + d, "lon": x}, {"lat": y, "lon": x}]


def fake_overpass(url, body):
    q = unquote(body.decode()[5:])
    s, w, n, e = [float(x) for x in re.search(r"\(([\d.\-]+),([\d.\-]+),([\d.\-]+),([\d.\-]+)\)", q).groups()]
    els = []
    gx0, gy0 = math.floor(w / 0.0007) - 1, math.floor(s / 0.0007) - 1
    for i in range(int((e - w) / 0.0007) + 3):
        for j in range(int((n - s) / 0.0007) + 3):
            x, y = (gx0 + i) * 0.0007, (gy0 + j) * 0.0007
            if x + 0.0002 < w or x > e or y + 0.0002 < s or y > n:
                continue
            tags = {"building": "residential" if (gx0 + i + gy0 + j) % 3 else "yes"}
            if (gx0 + i) % 7 == 0:
                tags["building:levels"] = "3"
            els.append({"type": "way", "id": (gx0 + i) * 100000 + (gy0 + j) % 100000, "tags": tags, "geometry": sq(x, y)})
    els.append({"type": "way", "id": 1, "tags": {"building": "shed"}, "geometry": sq(w + 0.01, s + 0.01, 0.00002)})
    if "out count" in q:
        return json.dumps({"elements": [{"type": "count", "id": 0, "tags": {"nodes": "0", "ways": str(len(els)), "relations": "0", "total": str(len(els))}}]}).encode()
    return json.dumps({"elements": els}).encode()


def fake_overpass_empty(url, body):
    """An area without a single building (desert)."""
    q = unquote(body.decode()[5:])
    if "out count" in q:
        return json.dumps({"elements": [{"type": "count", "id": 0, "tags": {"nodes": "0", "ways": "0", "relations": "0", "total": "0"}}]}).encode()
    return json.dumps({"elements": []}).encode()


class Server:
    """Local HTTP server speaking the fake API. `fail_first` makes the first N requests answer 429; `delay` slows each."""

    def __init__(self, delay=0.0, fail_first=0):
        self.delay, self.fail_first, self.count = delay, fail_first, 0
        self.empty = False            # True: Overpass answers as if no building existed
        self.stall = 0                # the next N POSTs are accepted but never answered (until the client gives up)
        self.posts = []               # the query text of every POST
        self.rate = 0                 # bytes per second per GET connection (0 = unlimited)
        self.no_range = False         # True: ignore Range headers and always send the whole file
        self.flaky_once = set()       # start offsets whose first ranged request answers 503
        self.ranges = []              # the Range header of every ranged GET
        self.tile_png = b""           # served for /tiles/{z}/{y}/{x}
        self.tile_status = 200        # HTTP status of those tile answers
        self.tile_hits = []           # (z, y, x) of every tile request
        self.routes, self.gets = {}, []          # GET path -> bytes (static files such as the Microsoft release)
        outer = self

        class H(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.count += 1
                data = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                outer.posts.append(unquote(data.decode()[5:]))
                if outer.stall > 0:
                    outer.stall -= 1
                    time.sleep(8)                 # silent server; the client must not wait for it
                    return
                time.sleep(outer.delay)
                if outer.count <= outer.fail_first:
                    self.send_response(429)
                    self.end_headers()
                    return
                out = (fake_overpass_empty if outer.empty else fake_overpass)(self.path, data)
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(out)))
                self.end_headers()
                self.wfile.write(out)

            def do_GET(self):
                outer.gets.append(self.path)
                mt = re.match(r"/tiles/(\d+)/(\d+)/(\d+)(\?.*)?$", self.path)
                if mt:
                    outer.tile_hits.append(tuple(int(v) for v in mt.groups()[:3]))
                    if outer.tile_status != 200:
                        self.send_response(outer.tile_status)
                        self.end_headers()
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(outer.tile_png)))
                    self.end_headers()
                    self.wfile.write(outer.tile_png)
                    return
                time.sleep(outer.delay)
                body = outer.routes.get(self.path)
                if body is None:
                    self.send_response(404)
                    self.end_headers()
                    return
                rng = self.headers.get("Range")
                m = re.match(r"bytes=(\d+)-(\d*)", rng) if rng and not outer.no_range else None
                if m:
                    outer.ranges.append(rng)
                    a = int(m.group(1))
                    b = min(int(m.group(2)) if m.group(2) else len(body) - 1, len(body) - 1)
                    if a in outer.flaky_once:
                        outer.flaky_once.discard(a)
                        self.send_response(503)
                        self.end_headers()
                        return
                    if a >= len(body):
                        self.send_response(416)
                        self.end_headers()
                        return
                    part = body[a:b + 1]
                    self.send_response(206)
                    self.send_header("Content-Range", "bytes %d-%d/%d" % (a, b, len(body)))
                else:
                    part = body
                    self.send_response(200)
                self.send_header("Content-Length", str(len(part)))
                self.end_headers()
                if outer.rate:
                    for i in range(0, len(part), 32768):
                        self.wfile.write(part[i:i + 32768])
                        time.sleep(32768 / outer.rate)
                else:
                    self.wfile.write(part)

            def log_message(self, *a):
                pass

        class Quiet(ThreadingHTTPServer):
            def handle_error(self, request, client_address):   # clients that cancel mid-response are expected
                pass

        self.httpd = Quiet(("127.0.0.1", 0), H)
        self.base = "http://127.0.0.1:%d" % self.httpd.server_address[1]
        self.url = self.base + "/api/interpreter"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()


# ======================================================================= fake Microsoft release
import gzip as _gzip

BASE = "https://fake.example"
README_OLD = BASE + "/release/2026-07-24/dataset-links.csv"
README_NEW = BASE + "/release/2026-08-13/dataset-links.csv"
STEP = 0.0007


def tile_from_quadkey(qk):
    x = y = 0
    for d in qk:
        x, y = x * 2 + (int(d) & 1), y * 2 + (int(d) >> 1)
    return x, y


def ms_line(x, y, d=0.0002, height=-1.0, conf=0.9):
    ring = [[x, y], [x + d, y], [x + d, y + d], [x, y + d], [x, y]]
    return json.dumps({"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
                       "properties": {"height": height, "confidence": conf}}, separators=(",", ":"))


def ms_file(quadkey, window, bounds):
    """A level-9 file: lattice houses inside `window`∩tile. Cells with (i+j) even sit on top of the OSM house of the same
    cell (shifted a little, ~76% overlap); odd cells stand apart. A few decoys far away and one broken line."""
    w, s, e, n = window
    tw, ts, te, tn = bounds
    lines = []
    for i in range(int(w // STEP) - 1, int(e // STEP) + 2):
        for j in range(int(s // STEP) - 1, int(n // STEP) + 2):
            x, y = i * STEP, j * STEP
            if (i + j) % 2:
                x, y = x + 0.00035, y + 0.00035
            else:
                x, y = x + 0.00003, y + 0.00002
            if not (tw <= x < te and ts <= y < tn):
                continue
            height = 6.5 if (i % 5 == 0) else -1.0
            conf = 0.95 if (i + j) % 4 else 0.4        # every fourth house is a low-confidence guess
            lines.append(ms_line(x, y, height=height, conf=conf))
    lines.insert(5, "this line is not json")
    lines.insert(9, ms_line(tw + 0.2, ts + 0.2))        # decoy far from the area
    lines.insert(11, ms_line(tw + 0.3, ts + 0.1))
    return _gzip.compress(("\n".join(lines) + "\n").encode())


def ms_routes(rows, window, with_readme=True, base=BASE):
    """rows: [(location, quadkey)]. Returns {url: bytes}; routes["README"] is the project page."""
    routes = {}
    readme_old, readme_new = base + "/release/2026-07-24/dataset-links.csv", base + "/release/2026-08-13/dataset-links.csv"
    manifest = ["Location,QuadKey,Url,Size,UploadDate"]
    for loc, qk in rows:
        url = "%s/data/%s/%s.csv.gz" % (base, loc, qk)
        manifest.append("%s,%s,%s,%s,2026-08-01" % (loc, qk, url, "1.5MB"))
        routes[url] = ms_file(qk, window, _bounds(qk))
    manifest.append("Elsewhere,122320113,%s/data/x.csv.gz,9MB,2026-08-01" % base)
    routes[readme_new] = ("\n".join(manifest) + "\n").encode()
    routes[readme_old] = ("Location,QuadKey,Url\nOld,000000000,%s/old.csv.gz\n" % base).encode()
    if with_readme:
        routes["README"] = ("# Global ML Building Footprints\nOlder: [csv](%s)\nLatest: [csv](%s)\n" % (readme_old, readme_new)).encode()
    return routes


def _bounds(qk):
    from geobuildings_explorer.core import microsoft
    x, y = tile_from_quadkey(qk)
    return microsoft.tile_bounds(x, y, len(qk))


def make_downloader(routes, readme_url, counter=None, fail=None):
    """Downloader double: serves `routes`; the README url maps to routes["README"]."""
    from geobuildings_explorer.core import osm

    def download(url, dest, on_progress, max_bytes=None):
        if counter is not None:
            counter.append(url)
        if fail is not None and fail(url):
            raise osm.FetchError("تعذّر الاتصال بالشبكة", True)
        body = routes.get("README") if url == readme_url else routes.get(url)
        if body is None:
            raise osm.FetchError("الملف غير موجود (404)", False)
        half = len(body) // 2
        on_progress(half, len(body))
        with open(dest, "wb") as fh:
            fh.write(body)
        on_progress(len(body), len(body))
    return download


# ======================================================================= fake Google Open Buildings
import csv as _csv
import io as _io
def g_row(x, y, d, conf, code):
    ring = [(x, y), (x + d, y), (x + d, y + d), (x, y + d), (x, y)]
    wkt = "POLYGON((%s))" % ", ".join("%.7f %.7f" % p for p in ring)
    return [round(y + d / 2, 7), round(x + d / 2, 7), round(d * d * 1.2e10, 2), conf, wkt, code]


def google_files(window, level=6):
    """{token: gzip bytes} for the lattice houses inside `window`. Three kinds of house:
    i%3==0 sits on the OSM house (and on Microsoft's even cells); i%3==1 sits on Microsoft's odd cells;
    i%3==2 stands alone (every fifth of them with a low confidence). Plus a header-less decoy far away and one broken row."""
    from geobuildings_explorer.core import s2
    w, s, e, n = window
    rows = {}
    for i in range(int(w // STEP) - 1, int(e // STEP) + 2):
        for j in range(int(s // STEP) - 1, int(n // STEP) + 2):
            x0, y0 = i * STEP, j * STEP
            k = i % 3
            if k == 0:
                x, y, d, conf = x0 + 0.00004, y0 - 0.00002, 0.0002, 0.9
            elif k == 1:
                x, y, d, conf = x0 + 0.00036, y0 + 0.00033, 0.0002, 0.88
            else:
                x, y, d, conf = x0 + 0.00022, y0 + 0.00022, 0.00012, (0.66 if j % 5 == 0 else 0.82)
            tok = s2.token(y + d / 2, x + d / 2, level)
            rows.setdefault(tok, []).append(g_row(x, y, d, conf, "7GFAKE%d+%d" % (i, j)))
    out = {}
    for tok, lst in rows.items():
        lst.insert(4, ["abc", "def", "1", "0.9", "not wkt", "bad"])
        lst.insert(8, g_row(w + 0.5, s + 0.5, 0.0002, 0.9, "FAR1"))
        lst.insert(10, g_row(w + 0.6, s + 0.4, 0.0002, 0.9, "FAR2"))
        out[tok] = lst
    return out


def google_bytes(rows, header):
    buf = _io.StringIO()
    wr = _csv.writer(buf, lineterminator="\n")
    if header:
        wr.writerow(["latitude", "longitude", "area_in_meters", "confidence", "geometry", "full_plus_code"])
    wr.writerows(rows)
    return _gzip.compress(buf.getvalue().encode())


def google_routes(window, base=BASE, header_layout=False, skip=()):
    """{url: bytes}: the cell files, in the header-less folder (or only the with-header folder when header_layout)."""
    from geobuildings_explorer.core import google
    routes = {}
    for tok, rows in google_files(window).items():
        if tok in skip:
            continue
        for url in google.urls_for(tok):
            wanted = "_gzip/" in url if header_layout else "no_header" in url
            if wanted:
                routes[url.replace(google.BUCKET, base.rstrip("/") + "/open-buildings-data/v3/")] = google_bytes(rows, header_layout)
    return routes
