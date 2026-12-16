"""Minimal S2 geometry: the token of the cell that contains a point, and the cells that cover an area. Pure Python.

Google Open Buildings is split into one file per S2 cell, named by the cell token. The face / projection / Hilbert-curve
steps below follow the S2 reference definition (quadratic ST projection, kPosToIJ tables)."""
from __future__ import annotations

import math
from typing import List, Set, Tuple

Point = Tuple[float, float]
MAX_LEVEL = 30
_SWAP, _INVERT = 1, 2
_POS_TO_IJ = ((0, 1, 3, 2), (0, 2, 3, 1), (3, 2, 0, 1), (3, 1, 0, 2))
_POS_TO_ORIENTATION = (_SWAP, 0, 0, _INVERT | _SWAP)
_IJ_TO_POS = tuple({ij: pos for pos, ij in enumerate(row)} for row in _POS_TO_IJ)


def _face_uv(x: float, y: float, z: float) -> Tuple[int, float, float]:
    ax, ay, az = abs(x), abs(y), abs(z)
    face = 0 if ax >= ay and ax >= az else 1 if ay >= az else 2
    if (x, y, z)[face] < 0:
        face += 3
    if face == 0:
        return face, y / x, z / x
    if face == 1:
        return face, -x / y, z / y
    if face == 2:
        return face, -x / z, -y / z
    if face == 3:
        return face, z / x, y / x
    if face == 4:
        return face, z / y, -x / y
    return face, -y / z, -x / z


def _uv_to_st(u: float) -> float:
    return 0.5 * math.sqrt(1 + 3 * u) if u >= 0 else 1 - 0.5 * math.sqrt(1 - 3 * u)


def cell_id(lat: float, lon: float, level: int) -> int:
    phi, theta = math.radians(lat), math.radians(lon)
    c = math.cos(phi)
    face, u, v = _face_uv(c * math.cos(theta), c * math.sin(theta), math.sin(phi))
    limit = (1 << MAX_LEVEL) - 1
    i = max(0, min(limit, int(_uv_to_st(u) * (1 << MAX_LEVEL))))
    j = max(0, min(limit, int(_uv_to_st(v) * (1 << MAX_LEVEL))))
    orientation, pos = face & _SWAP, 0
    for k in range(MAX_LEVEL - 1, MAX_LEVEL - 1 - level, -1):
        digit = _IJ_TO_POS[orientation][(((i >> k) & 1) << 1) | ((j >> k) & 1)]
        pos = (pos << 2) | digit
        orientation ^= _POS_TO_ORIENTATION[digit]
    return (face << 61) | (pos << (61 - 2 * level)) | (1 << (60 - 2 * level))


def token(lat: float, lon: float, level: int) -> str:
    return format(cell_id(lat, lon, level), "016x").rstrip("0") or "X"


def tokens_for_ring(ring: List[Point], level: int = 6) -> List[str]:
    """Tokens of the cells that touch the polygon: a coarse grid inside, fine sampling along the outline."""
    xs, ys = [p[0] for p in ring], [p[1] for p in ring]
    west, east, south, north = min(xs), max(xs), min(ys), max(ys)
    found: Set[str] = set()
    step = min(0.05, max(0.005, max(east - west, north - south) / 40))
    nx, ny = int((east - west) / step) + 1, int((north - south) / step) + 1
    for a in range(nx + 1):
        for b in range(ny + 1):
            found.add(token(min(north, south + b * step), min(east, west + a * step), level))
    edge = 0.002
    for k in range(len(ring)):
        (x1, y1), (x2, y2) = ring[k], ring[(k + 1) % len(ring)]
        n = max(1, int(max(abs(x2 - x1), abs(y2 - y1)) / edge))
        for t in range(n + 1):
            found.add(token(y1 + (y2 - y1) * t / n, x1 + (x2 - x1) * t / n, level))
    return sorted(found)
