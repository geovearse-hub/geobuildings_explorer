"""Web-Mercator tile arithmetic for the satellite background of the map widget (pure Python)."""
from __future__ import annotations

import math
from typing import Iterator, List, Tuple

R = 6378137.0
HALF = math.pi * R               # half the width of the Web-Mercator world, in metres
MAX_LAT = 85.0511287798
RES0 = 2 * HALF / 256            # metres per pixel of a 256-pixel tile at zoom 0


def merc_x(lon: float) -> float:
    return math.radians(lon) * R


def merc_y(lat: float) -> float:
    lat = max(-MAX_LAT, min(MAX_LAT, lat))
    return R * math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def choose_zoom(px_per_metre: float, dpr: float = 1.0, lo: int = 2, hi: int = 19) -> int:
    """The zoom whose tile pixels are about as big as screen pixels (`px_per_metre` = Mercator metres on screen)."""
    z = round(math.log2(max(RES0 * px_per_metre * dpr, 1e-9)))
    return max(lo, min(hi, z))


def tile_size(z: int) -> float:
    return 2 * HALF / (1 << z)


def tile_origin(z: int, x: int, y: int) -> Tuple[float, float]:
    """Top-left corner of the tile in Mercator metres (x east, y north)."""
    size = tile_size(z)
    return -HALF + x * size, HALF - y * size


def tiles_in_view(z: int, left: float, bottom: float, right: float, top: float) -> List[Tuple[int, int]]:
    n = 1 << z
    size = tile_size(z)
    x0, x1 = int(math.floor((left + HALF) / size)), int(math.floor((right + HALF) / size))
    y0, y1 = int(math.floor((HALF - top) / size)), int(math.floor((HALF - bottom) / size))
    return [(x, y) for y in range(max(0, y0), min(n - 1, y1) + 1) for x in range(max(0, x0), min(n - 1, x1) + 1)]


def tile_of(lon: float, lat: float, z: int) -> Tuple[int, int]:
    size = tile_size(z)
    n = 1 << z
    return (min(n - 1, max(0, int((merc_x(lon) + HALF) // size))), min(n - 1, max(0, int((HALF - merc_y(lat)) // size))))


def ancestors(z: int, x: int, y: int, up: int = 3) -> Iterator[Tuple[int, int, int, int]]:
    """Coarser tiles covering the same ground: (z, x, y, levels_up)."""
    for k in range(1, up + 1):
        if z - k < 0:
            return
        yield z - k, x >> k, y >> k, k


def fill_url(template: str, z: int, x: int, y: int) -> str:
    return template.replace("{z}", str(z)).replace("{x}", str(x)).replace("{y}", str(y))
