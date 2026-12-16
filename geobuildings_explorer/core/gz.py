"""Opens a downloaded data file for reading text, whether or not it is still gzip-compressed.

A server may send `.csv.gz` as stored, or (with Content-Encoding) already decompressed; the first two bytes tell which."""
from __future__ import annotations

import gzip
import io


def open_text(raw):
    """`raw` is an open binary file. Returns a text stream over its (decompressed) lines."""
    magic = raw.read(2)
    raw.seek(0)
    stream = gzip.GzipFile(fileobj=raw) if magic == b"\x1f\x8b" else raw
    return io.TextIOWrapper(stream, encoding="utf-8", errors="replace")
