"""A tiny deterministic number generator (splitmix64) for the decorative demo map.

The demo picture only needs repeatable numbers in [0, 1) for a given seed; nothing here is security related.
"""
from __future__ import annotations

_MASK = (1 << 64) - 1


class Sequence:
    """Repeatable stream of floats in [0, 1): the same seed always gives the same numbers."""

    def __init__(self, seed: int = 0):
        self._state = int(seed) & _MASK

    def random(self) -> float:
        self._state = (self._state + 0x9E3779B97F4A7C15) & _MASK
        z = self._state
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & _MASK
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & _MASK
        z ^= z >> 31
        return (z >> 11) / float(1 << 53)
