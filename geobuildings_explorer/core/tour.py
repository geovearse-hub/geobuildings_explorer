"""Camera paths of the 3D presentation. Pure Python: progress 0..1 in, camera pose out."""
from __future__ import annotations

from typing import Tuple

PRESETS = ("cinematic", "orbit", "flyover")
DURATIONS = (10, 20, 30)          # seconds
FPS = 24

# (progress, distance as a share of the framing distance, pitch from straight down, heading) in degrees
KEYS = {
    "cinematic": ((0.00, 1.60, 0.0, 0.0), (0.30, 1.10, 52.0, 25.0), (0.75, 0.90, 62.0, 200.0), (1.00, 0.55, 70.0, 250.0)),
    "orbit": ((0.00, 1.00, 55.0, 0.0), (1.00, 1.00, 55.0, 360.0)),
    "flyover": ((0.00, 1.80, 25.0, -30.0), (0.55, 0.90, 60.0, 20.0), (1.00, 0.45, 72.0, 70.0)),
}


def pose(preset: str, u: float) -> Tuple[float, float, float]:
    """(distance share, pitch, heading) at progress `u`, eased between the key poses."""
    keys = KEYS[preset]
    u = min(1.0, max(0.0, u))
    for a, b in zip(keys, keys[1:]):
        if u <= b[0]:
            t = (u - a[0]) / (b[0] - a[0])
            if len(keys) > 2:            # ease in and out; a single orbit keeps a constant speed
                t = t * t * (3 - 2 * t)
            return tuple(a[i] + (b[i] - a[i]) * t for i in (1, 2, 3))
    return keys[-1][1:]
