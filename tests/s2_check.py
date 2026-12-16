"""Compares core.s2 with the s2sphere reference on random points. Run with a python that has s2sphere installed."""
import os, random, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import s2sphere
from geobuildings_explorer.core import s2

random.seed(7)
bad = 0
n = 0
for _ in range(4000):
    lat, lon = random.uniform(-85, 85), random.uniform(-180, 180)
    for level in (4, 6, 12, 30):
        ref = s2sphere.CellId.from_lat_lng(s2sphere.LatLng.from_degrees(lat, lon)).parent(level)
        mine = s2.cell_id(lat, lon, level)
        n += 1
        if ref.id() != mine:
            bad += 1
            if bad < 4:
                print("MISMATCH", lat, lon, level, hex(ref.id()), hex(mine))
# the points of Egypt specifically, and the token spelling
for lat, lon in ((30.4731, 31.0412), (31.2, 29.9), (24.09, 32.9), (27.18, 31.18)):
    ref = s2sphere.CellId.from_lat_lng(s2sphere.LatLng.from_degrees(lat, lon)).parent(6)
    tok = s2.token(lat, lon, 6)
    assert tok == ref.to_token(), (tok, ref.to_token())
    print("Egypt", lat, lon, "level-6 token", tok)
print("s2: %d comparisons, %d mismatches" % (n, bad))
sys.exit(1 if bad else 0)
