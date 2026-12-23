"""A tiny anonymous S3 look-alike for the tests: serves a folder as buckets (path style), with byte ranges and listings.

    from fake_s3 import FakeS3
    with FakeS3(root) as s3:
        s3.endpoint          # "127.0.0.1:PORT", for GDAL's AWS_S3_ENDPOINT (with AWS_HTTPS=NO, AWS_VIRTUAL_HOSTING=FALSE)
        s3.requests          # [(method, path, range or ""), ...] in the order they arrived

It only exists so the Overture reader can be exercised end to end without the network; it never leaves 127.0.0.1.
"""
import http.server
import os
import gzip
import threading
import time
import urllib.parse
from xml.sax.saxutils import escape


class _Handler(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):         # keep test output quiet
        pass

    def _reply(self, code, body=b"", ctype="application/xml", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _list(self, bucket_dir, bucket, query):
        prefix = query.get("prefix", [""])[0]
        delimiter = query.get("delimiter", [""])[0]
        keys = []
        for base, _dirs, files in os.walk(bucket_dir):
            for name in files:
                keys.append(os.path.relpath(os.path.join(base, name), bucket_dir).replace(os.sep, "/"))
        keys = sorted(k for k in keys if k.startswith(prefix))
        contents, common = [], []
        for k in keys:
            rest = k[len(prefix):]
            if delimiter and delimiter in rest:
                p = prefix + rest.split(delimiter)[0] + delimiter
                if p not in common:
                    common.append(p)
            else:
                contents.append(k)
        xml = ['<?xml version="1.0" encoding="UTF-8"?><ListBucketResult xmlns="http://s3.amazonaws.com/doc/2006-03-01/">',
               "<Name>%s</Name><Prefix>%s</Prefix><Marker></Marker><KeyCount>%d</KeyCount><MaxKeys>1000</MaxKeys><IsTruncated>false</IsTruncated>"
               % (escape(bucket), escape(prefix), len(contents) + len(common))]
        for k in contents:
            size = os.path.getsize(os.path.join(bucket_dir, k))
            xml.append("<Contents><Key>%s</Key><LastModified>2026-12-16T00:00:00.000Z</LastModified><ETag>&quot;x&quot;</ETag><Size>%d</Size>"
                       "<StorageClass>STANDARD</StorageClass></Contents>" % (escape(k), size))
        for p in common:
            xml.append("<CommonPrefixes><Prefix>%s</Prefix></CommonPrefixes>" % escape(p))
        xml.append("</ListBucketResult>")
        self._reply(200, "".join(xml).encode())

    def _serve(self):
        url = urllib.parse.urlparse(self.path)
        query = urllib.parse.parse_qs(url.query, keep_blank_values=True)
        path = urllib.parse.unquote(url.path).lstrip("/")
        rng = self.headers.get("Range", "")
        self.server.requests.append((self.command, path + ("?" + url.query if url.query else ""), rng))
        if self.server.delay and path.endswith(self.server.delay_suffix):
            time.sleep(self.server.delay)
        if self.server.fail_with and path.endswith(self.server.fail_suffix):
            return self._reply(self.server.fail_with, b"<Error><Code>Boom</Code></Error>")
        bucket, _, key = path.partition("/")
        bucket_dir = os.path.join(self.server.root, bucket)
        if not os.path.isdir(bucket_dir):
            return self._reply(404, b"<Error><Code>NoSuchBucket</Code></Error>")
        if not key or "prefix" in query or "delimiter" in query or "list-type" in query:
            return self._list(bucket_dir, bucket, query)
        full = os.path.normpath(os.path.join(bucket_dir, key))
        if not full.startswith(os.path.normpath(bucket_dir)) or not os.path.isfile(full):
            return self._reply(404, b"<Error><Code>NoSuchKey</Code></Error>")
        with open(full, "rb") as fh:
            content = fh.read() if self.server.gzip_suffix and path.endswith(self.server.gzip_suffix) else None
        if content is not None:
            content = gzip.compress(content)
        size = len(content) if content is not None else os.path.getsize(full)
        start, end, code = 0, size - 1, 200
        if rng.startswith("bytes="):
            a, _, b = rng[6:].partition("-")
            start = int(a) if a else max(0, size - int(b))
            end = min(int(b), size - 1) if a and b else size - 1
            code = 206
        if content is not None:
            body = content[start:end + 1]
        else:
            with open(full, "rb") as fh:
                fh.seek(start)
                body = fh.read(end - start + 1)
        extra = {"Content-Range": "bytes %d-%d/%d" % (start, end, size)} if code == 206 else {}
        if content is not None:
            extra["Content-Encoding"] = "gzip"
        extra["Last-Modified"] = "Wed, 16 Dec 2026 00:00:00 GMT"
        extra["ETag"] = '"x"'
        if self.command == "HEAD":
            extra["Content-Length"] = str(size)
            self.send_response(200)
            for k, v in extra.items():
                self.send_header(k, v)
            self.send_header("Content-Length", str(size))
            self.end_headers()
            return
        self._reply(code, body, "application/octet-stream", extra)

    do_GET = do_HEAD = _serve


class FakeS3:
    def __init__(self, root: str):
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.root, self.server.requests = root, []
        self.server.fail_with, self.server.fail_suffix = 0, ""
        self.server.delay, self.server.delay_suffix = 0.0, ""
        self.server.gzip_suffix = ""
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def endpoint(self) -> str:
        return "127.0.0.1:%d" % self.server.server_address[1]

    @property
    def requests(self):
        return self.server.requests

    def fail(self, status: int, suffix: str = "") -> None:
        """Answer every request whose path ends with `suffix` (all of them when empty) with this HTTP status."""
        self.server.fail_with, self.server.fail_suffix = status, suffix

    def slow(self, seconds: float, suffix: str = "") -> None:
        """Wait this long before answering every request whose path ends with `suffix` (all of them when empty); 0 switches it off."""
        self.server.delay, self.server.delay_suffix = seconds, suffix

    def gzip_files(self, suffix: str = ".json") -> None:
        """Serve files ending with `suffix` gzip-compressed with Content-Encoding: gzip whatever the client asked for (a host that stores its JSON that way); "" switches it off."""
        self.server.gzip_suffix = suffix

    @property
    def stac(self) -> str:
        """Where the fixture's file catalogue is served (the `stac` folder of the root), for OvertureReader(stac_root=...)."""
        return "http://" + self.endpoint + "/stac"

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


if __name__ == "__main__":
    import sys
    with FakeS3(sys.argv[1]) as s:
        print("endpoint", s.endpoint)
        threading.Event().wait()
