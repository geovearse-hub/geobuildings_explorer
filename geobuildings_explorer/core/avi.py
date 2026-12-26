"""A minimal Motion-JPEG AVI writer (no codecs or external programs). Pure Python."""
from __future__ import annotations

import struct

MAX_BYTES = 1_900_000_000      # classic AVI limit


class MjpegAvi:
    def __init__(self, path: str, width: int, height: int, fps: int):
        self.width, self.height, self.fps = width, height, fps
        self.index = []                  # (offset from the 'movi' tag, size)
        self.largest = 0
        self.file = open(path, "w+b")
        self.file.write(self._headers(0, 0))
        self.movi = self.file.tell() - 4

    def _headers(self, frames: int, movi_bytes: int) -> bytes:
        def chunk(tag, data):
            return tag + struct.pack("<I", len(data)) + data

        def group(kind, data):
            return chunk(b"LIST", kind + data)

        avih = struct.pack("<14I", 1_000_000 // self.fps, self.largest * self.fps, 0, 0x10, frames, 0, 1, self.largest,
                           self.width, self.height, 0, 0, 0, 0)
        strh = struct.pack("<4s4sIHHIIIIIIiI4h", b"vids", b"MJPG", 0, 0, 0, 0, 1, self.fps, 0, frames, self.largest, -1, 0,
                           0, 0, self.width, self.height)
        strf = struct.pack("<IiiHH4sIiiII", 40, self.width, self.height, 1, 24, b"MJPG", self.width * self.height * 3, 0, 0, 0, 0)
        hdrl = group(b"hdrl", chunk(b"avih", avih) + group(b"strl", chunk(b"strh", strh) + chunk(b"strf", strf)))
        movi = b"LIST" + struct.pack("<I", 4 + movi_bytes) + b"movi"
        total = 4 + len(hdrl) + len(movi) + movi_bytes + (8 + 16 * frames if frames else 0)
        return b"RIFF" + struct.pack("<I", total) + b"AVI " + hdrl + movi

    def add(self, jpeg: bytes) -> None:
        if self.file.tell() + len(jpeg) > MAX_BYTES:
            raise OSError("video larger than the AVI limit")
        self.index.append((self.file.tell() - self.movi, len(jpeg)))
        self.largest = max(self.largest, len(jpeg))
        self.file.write(b"00dc" + struct.pack("<I", len(jpeg)) + jpeg + (b"\0" if len(jpeg) % 2 else b""))

    def close(self) -> None:
        if self.file.closed:
            return
        movi_bytes = self.file.tell() - self.movi - 4
        self.file.write(b"idx1" + struct.pack("<I", 16 * len(self.index)))
        for offset, size in self.index:
            self.file.write(b"00dc" + struct.pack("<III", 0x10, offset, size))
        self.file.seek(0)
        self.file.write(self._headers(len(self.index), movi_bytes))
        self.file.close()
