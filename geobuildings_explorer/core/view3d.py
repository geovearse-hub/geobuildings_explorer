"""Heights and colour styles of the 3D block model. Pure Python."""
from __future__ import annotations

import hashlib
from typing import Iterable, Optional, Tuple

DATA, FLOORS, DEFAULT, RANDOM = "data", "floors", "default", "random"      # where a height came from
MAX_HEIGHT_M = 900.0

# (class key, filter expression or None for "the rest", wall colour, roof colour)
BY_HEIGHT = (("low", '"h_m" <= 6', "#2f8f9e", "#57c4d4"), ("mid", '"h_m" > 6 AND "h_m" <= 12', "#3d6fb5", "#6ea2ea"),
             ("high", '"h_m" > 12 AND "h_m" <= 24', "#6a56b0", "#9d88e8"), ("tower", '"h_m" > 24', "#b0475f", "#ea7590"))
BY_SOURCE = (("OSM", '"source" = \'OSM\'', "#1b9e8f", "#35d0bd"), ("Overture", '"source" = \'Overture\'', "#6a57c4", "#9a88f0"),
             ("Microsoft", '"source" = \'Microsoft\'', "#3578c4", "#62a8f5"), ("Google", '"source" = \'Google\'', "#c08a2c", "#f2b84b"))
# facade textures: "tex:<file in resources/textures>"
CONCRETE, TILES = "tex:roof_concrete", "tex:roof_tiles"
TEXTURES = {  # name: (plain colour used on the 2D map, metres covered by one tile; None means one floor height)
    "wall_brick": ("#a8553a", None), "wall_plaster": ("#d2bc96", None), "wall_stone": ("#bfae90", None),
    "wall_glass": ("#5b82a3", None), "roof_concrete": ("#9e9990", 4.0), "roof_tiles": ("#b05838", 3.0)}
MIXED_SHARE = (0, 0, 0, 0, 0, 1, 1, 1, 2, 3)      # of ten buildings: five brick, three plaster, one stone, one glass

STYLES = {
    "real_mixed": (("mix_brick", '"tex" = 0', "tex:wall_brick", CONCRETE), ("mix_plaster", '"tex" = 1', "tex:wall_plaster", CONCRETE),
                   ("mix_stone", '"tex" = 2', "tex:wall_stone", TILES), ("mix_glass", '"tex" = 3', "tex:wall_glass", CONCRETE)),
    "real_brick": (("all", None, "tex:wall_brick", CONCRETE),),
    "real_plaster": (("all", None, "tex:wall_plaster", CONCRETE),),
    "real_stone": (("all", None, "tex:wall_stone", TILES),),
    "real_glass": (("all", None, "tex:wall_glass", CONCRETE),),
    "brick": (("all", None, "#a8553a", "#b9b4aa"),),        # red brick walls under bare concrete roofs
    "white": (("all", None, "#d9dde3", "#f4f5f7"),),
    "night": (("all", None, "#17325c", "#2dd4c4"),),
    "height": BY_HEIGHT,
    "source": BY_SOURCE,
}
STYLE_KEYS = ("real_mixed", "real_brick", "real_plaster", "real_stone", "real_glass", "brick", "white", "night", "height", "source")
ESTIMATED = ("estimated", '"h_src" IN (\'default\', \'random\')', "#8a8f99", "#b8bdc6")     # grey: nothing is known about the height


# display quality, lightest first; "shadow_map" is the resolution of the sun's shadow picture
LOW, MEDIUM, HIGH = 0, 1, 2
QUALITY = (
    {"textures": False, "shadows": False, "occlusion": False, "shadow_map": 1024, "smooth": False},
    {"textures": True, "shadows": True, "occlusion": False, "shadow_map": 2048, "smooth": False},
    {"textures": True, "shadows": True, "occlusion": True, "shadow_map": 4096, "smooth": True},
)


def facade_of(key: str) -> int:
    """Which facade a building gets in the mixed style; stable for the same building."""
    return MIXED_SHARE[hashlib.sha256(str(key).encode("utf-8")).digest()[4] % len(MIXED_SHARE)]


def plain_colour(paint: str) -> str:
    return TEXTURES[paint[4:]][0] if paint.startswith("tex:") else paint


def random_floors(key: str, low: int, high: int) -> int:
    """A floor count in [low, high] taken from the building id, so the same building keeps it on every run."""
    low, high = sorted((int(low), int(high)))
    return low + int.from_bytes(hashlib.sha256(str(key).encode("utf-8")).digest()[:4], "big") % (high - low + 1)


def height_of(height_m, levels, floor_h: float, default_h: float,
              random_range: Optional[Tuple[int, int]] = None, key: str = "") -> Tuple[float, str]:
    """Recorded height first, then floor count x floor height, then a random floor count (if asked) or the default."""
    if height_m is not None and 0 < height_m <= MAX_HEIGHT_M:
        return float(height_m), DATA
    if levels is not None and 0 < levels * floor_h <= MAX_HEIGHT_M:
        return float(levels * floor_h), FLOORS
    if random_range is not None:
        return float(random_floors(key, *random_range) * floor_h), RANDOM
    return float(default_h), DEFAULT


def height_counts(buildings: Iterable, floor_h: float, default_h: float, random_range=None) -> dict:
    counts = {DATA: 0, FLOORS: 0, DEFAULT: 0, RANDOM: 0}
    for b in buildings:
        counts[height_of(b.height_m, b.levels, floor_h, default_h, random_range, b.id)[1]] += 1
    return counts


def classes(style: str, mark_estimated: bool):
    """The (key, filter, wall, roof) rows of a style; with `mark_estimated`, guessed heights get their own grey row."""
    rows = list(STYLES.get(style, STYLES["brick"]))
    if not mark_estimated:
        return rows
    guessed = ESTIMATED[1]
    known = '"h_src" NOT IN (\'default\', \'random\')'
    rows = [(k, known if f is None else "(%s) AND %s" % (f, known), w, r) for k, f, w, r in rows]
    return rows + [(ESTIMATED[0], guessed, ESTIMATED[2], ESTIMATED[3])]
