"""Removes buildings that two sources both describe. Pure Python; the polygon overlap test is injectable
(QGIS supplies GEOS, tests use the small clipper below)."""
from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

from .geom import Point
from .stats import Building

CELL = 0.002          # degrees (~200 m) for the candidate index
# strategy index (see data.MERGE_STRATEGIES) -> source priority; None means "no merging"
PRIORITY = {0: ["osm", "overture", "microsoft", "google"],       # recommended: OSM wins because it carries the building type; Overture (itself
                                                                  # a merge of OSM and the AI sources, with heights) comes before the raw AI footprints
            1: ["microsoft", "google", "osm", "overture"],       # one source takes priority, in the order of the source cards
            2: None}

Poly = List[List[Point]]
Overlap = Callable[[Poly, Poly], float]


def _area(ring: List[Point]) -> float:
    return abs(sum(ring[i][0] * ring[(i + 1) % len(ring)][1] - ring[(i + 1) % len(ring)][0] * ring[i][1]
                   for i in range(len(ring)))) / 2.0


def poly_area(poly: Poly) -> float:
    return max(0.0, _area(poly[0]) - sum(_area(h) for h in poly[1:]))


def clip_area(a: Poly, b: Poly) -> float:
    """Intersection area (outer rings only). Sutherland-Hodgman: exact when `b` is convex, which holds for the usual
    rectangular buildings; production code passes a GEOS-based function instead."""
    def clip(subject: List[Point], clipper: List[Point]) -> List[Point]:
        orient = 1 if sum(clipper[i][0] * clipper[(i + 1) % len(clipper)][1] - clipper[(i + 1) % len(clipper)][0] * clipper[i][1]
                          for i in range(len(clipper))) > 0 else -1
        out = subject
        for i in range(len(clipper)):
            p1, p2 = clipper[i], clipper[(i + 1) % len(clipper)]
            inp, out = out, []
            if not inp:
                break

            def inside(p):
                return orient * ((p2[0] - p1[0]) * (p[1] - p1[1]) - (p2[1] - p1[1]) * (p[0] - p1[0])) >= 0

            def cross(p, q):
                d1x, d1y, d2x, d2y = q[0] - p[0], q[1] - p[1], p2[0] - p1[0], p2[1] - p1[1]
                den = d1x * d2y - d1y * d2x
                t = 0.0 if den == 0 else ((p1[0] - p[0]) * d2y - (p1[1] - p[1]) * d2x) / den
                return p[0] + t * d1x, p[1] + t * d1y
            prev = inp[-1]
            for cur in inp:
                if inside(cur):
                    if not inside(prev):
                        out.append(cross(prev, cur))
                    out.append(cur)
                elif inside(prev):
                    out.append(cross(prev, cur))
                prev = cur
        return out
    inter = clip(a[0], b[0])
    return _area(inter) if len(inter) >= 3 else 0.0


def _bbox(b: Building) -> Tuple[float, float, float, float]:
    xs = [p[0] for poly in b.polygons for p in poly[0]]
    ys = [p[1] for poly in b.polygons for p in poly[0]]
    return min(xs), min(ys), max(xs), max(ys)


def _cells(box):
    x0, y0, x1, y1 = box
    for cx in range(int(x0 // CELL), int(x1 // CELL) + 1):
        for cy in range(int(y0 // CELL), int(y1 // CELL) + 1):
            yield cx, cy


def merge_sources(by_source: Dict[str, List[Building]], strategy: int, overlap_pct: float,
                  overlap_area: Overlap = clip_area, progress: Optional[Callable[[float], None]] = None,
                  cancelled: Callable[[], bool] = lambda: False) -> Tuple[List[Building], Dict[str, int]]:
    """Returns (buildings, removed_per_source). A lower-priority building is dropped when it overlaps an already kept
    one by `overlap_pct` percent of the smaller footprint; the survivor inherits a missing height."""
    order = PRIORITY.get(strategy)
    present = [k for k, v in by_source.items() if v]
    if order is None or len(present) < 2:
        return [b for k in sorted(by_source) for b in by_source[k]], {}
    ranked = [k for k in order if k in by_source] + [k for k in by_source if k not in order]
    threshold = overlap_pct / 100.0
    index: Dict[Tuple[int, int], List[Tuple[Building, tuple]]] = {}
    kept: List[Building] = []
    removed: Dict[str, int] = {}
    total = sum(len(v) for v in by_source.values()) or 1
    done = 0
    for pos, kind in enumerate(ranked):
        for b in by_source[kind]:
            done += 1
            if done % 2000 == 0:
                if cancelled():
                    return kept, removed
                if progress:
                    progress(done / total)
            box = _bbox(b)
            duplicate = None
            if pos:
                seen = set()
                for cell in _cells(box):
                    for other, obox in index.get(cell, ()):
                        if id(other) in seen or other.source == b.source:
                            continue
                        seen.add(id(other))
                        if obox[2] < box[0] or obox[0] > box[2] or obox[3] < box[1] or obox[1] > box[3]:
                            continue
                        small = min(sum(poly_area(p) for p in b.polygons), sum(poly_area(p) for p in other.polygons))
                        if small > 0 and sum(overlap_area(p, q) for p in b.polygons for q in other.polygons) / small >= threshold:
                            duplicate = other
                            break
                    if duplicate:
                        break
            if duplicate is not None:
                removed[kind] = removed.get(kind, 0) + 1
                if duplicate.height_m is None and b.height_m is not None:
                    duplicate.height_m = b.height_m
                if duplicate.confidence is None and b.confidence is not None:
                    duplicate.confidence = b.confidence
                continue
            kept.append(b)
            for cell in _cells(box):
                index.setdefault(cell, []).append((b, box))
    if progress:
        progress(1.0)
    return kept, removed
