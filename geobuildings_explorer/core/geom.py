"""Tiny planar geometry helpers (degrees as plain x/y). Pure Python."""
from __future__ import annotations

from typing import List, Tuple

Point = Tuple[float, float]


def point_in_ring(x: float, y: float, ring: List[Point]) -> bool:
    inside = False
    n = len(ring)
    j = n - 1
    for i in range(n):
        xi, yi = ring[i]
        xj, yj = ring[j]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            inside = not inside
        j = i
    return inside


def _ccw(a: Point, b: Point, c: Point) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def segments_intersect(p1: Point, p2: Point, p3: Point, p4: Point) -> bool:
    d1, d2 = _ccw(p3, p4, p1), _ccw(p3, p4, p2)
    d3, d4 = _ccw(p1, p2, p3), _ccw(p1, p2, p4)
    return ((d1 > 0) != (d2 > 0)) and ((d3 > 0) != (d4 > 0))


def rect_intersects_ring(west: float, south: float, east: float, north: float, ring: List[Point]) -> bool:
    if any(west <= x <= east and south <= y <= north for x, y in ring):
        return True
    corners = [(west, south), (east, south), (east, north), (west, north)]
    if any(point_in_ring(x, y, ring) for x, y in corners):
        return True
    edges = list(zip(corners, corners[1:] + corners[:1]))
    for i in range(len(ring)):
        a, b = ring[i], ring[(i + 1) % len(ring)]
        if any(segments_intersect(a, b, c, d) for c, d in edges):
            return True
    return False


def ring_centroid(ring: List[Point]) -> Point:
    """Area-weighted centroid (computed relative to the first vertex for numerical stability)."""
    ox, oy = ring[0]
    a = cx = cy = 0.0
    n = len(ring)
    for i in range(n):
        x1, y1 = ring[i][0] - ox, ring[i][1] - oy
        x2, y2 = ring[(i + 1) % n][0] - ox, ring[(i + 1) % n][1] - oy
        cross = x1 * y2 - x2 * y1
        a += cross
        cx += (x1 + x2) * cross
        cy += (y1 + y2) * cross
    if abs(a) < 1e-18:
        return sum(p[0] for p in ring) / n, sum(p[1] for p in ring) / n
    return ox + cx / (3 * a), oy + cy / (3 * a)


# --------------------------------------------------------------------------- metric helpers (building scale)
import math  # noqa: E402

M_PER_DEG_LAT = 111132.0
M_PER_DEG_LON_EQ = 111320.0


def _to_metres(ring: List[Point], lat0: float = None) -> List[Point]:
    """Local equirectangular projection around the ring itself. Error is far below 0.1% at building scale."""
    if lat0 is None:
        lat0 = sum(p[1] for p in ring) / len(ring)
    kx = M_PER_DEG_LON_EQ * math.cos(math.radians(lat0))
    return [(x * kx, y * M_PER_DEG_LAT) for x, y in ring]


def ring_area_m2(ring: List[Point]) -> float:
    pts = _to_metres(ring)
    s = 0.0
    for i in range(len(pts)):
        x1, y1 = pts[i]
        x2, y2 = pts[(i + 1) % len(pts)]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def ring_perimeter_m(ring: List[Point]) -> float:
    pts = _to_metres(ring)
    return sum(math.hypot(pts[i][0] - pts[(i + 1) % len(pts)][0], pts[i][1] - pts[(i + 1) % len(pts)][1])
               for i in range(len(pts)))


def polygon_area_m2(rings: List[List[Point]]) -> float:
    """Outer ring minus its holes."""
    return max(0.0, ring_area_m2(rings[0]) - sum(ring_area_m2(h) for h in rings[1:]))


def _dp(pts: List[Point], tol: float) -> List[Point]:
    """Douglas-Peucker on an open polyline; keeps both ends."""
    if len(pts) < 3:
        return pts
    keep = [False] * len(pts)
    keep[0] = keep[-1] = True
    stack = [(0, len(pts) - 1)]
    while stack:
        a, b = stack.pop()
        (ax, ay), (bx, by) = pts[a], pts[b]
        dx, dy = bx - ax, by - ay
        norm = math.hypot(dx, dy)
        far, far_d = -1, tol
        for i in range(a + 1, b):
            px, py = pts[i]
            d = abs(dx * (ay - py) - (ax - px) * dy) / norm if norm else math.hypot(px - ax, py - ay)
            if d > far_d:
                far, far_d = i, d
        if far >= 0:
            keep[far] = True
            stack.append((a, far))
            stack.append((far, b))
    return [p for p, k in zip(pts, keep) if k]


def simplify_ring(ring: List[Point], tol_m: float) -> List[Point]:
    """Simplifies a closed ring (open representation) with a tolerance in metres. Never returns < 3 points."""
    if len(ring) <= 4 or tol_m <= 0:
        return ring
    lat0 = sum(p[1] for p in ring) / len(ring)
    kx = M_PER_DEG_LON_EQ * math.cos(math.radians(lat0))
    metric = [(x * kx, y * M_PER_DEG_LAT) for x, y in ring]
    far = max(range(len(ring)), key=lambda i: (metric[i][0] - metric[0][0]) ** 2 + (metric[i][1] - metric[0][1]) ** 2)
    first = _dp(metric[:far + 1], tol_m)
    second = _dp(metric[far:] + [metric[0]], tol_m)
    # map simplified metric points back to the original lon/lat points (they are a subset, in order)
    by_metric = {m: p for m, p in zip(metric, ring)}
    out = [by_metric[m] for m in first] + [by_metric[m] for m in second[1:-1]]
    return out if len(out) >= 3 else ring
