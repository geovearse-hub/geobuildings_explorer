"""Draws the facade and roof textures of the 3D view (original artwork, seamless tiles).
Each wall tile is one window bay of one floor. Usage: python scripts/make_textures.py  (needs Pillow and numpy)"""
import os
import random

import numpy as np
from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "geobuildings_explorer", "resources", "textures")
S = 512
rnd = random.Random(7)


def grain(img, amount, seed):
    a = np.asarray(img).astype(float)
    g = np.random.default_rng(seed)
    a += g.normal(0, amount, a.shape[:2])[..., None]
    coarse = np.asarray(Image.fromarray((g.random((16, 16)) * 255).astype(np.uint8)).resize((S, S), Image.BICUBIC)).astype(float)
    a += ((coarse - 128) / 128 * amount * 1.2)[..., None]
    return Image.fromarray(np.clip(a, 0, 255).astype(np.uint8))


def shade(c, f):
    return tuple(max(0, min(255, int(v * f))) for v in c)


def bricks(base, mortar, rows, per_row):
    img = Image.new("RGB", (S, S), mortar)
    d = ImageDraw.Draw(img)
    h, w = S / rows, S / per_row
    for r in range(rows):
        shift = (r % 2) * w / 2
        tones = [rnd.uniform(.82, 1.12) for _ in range(per_row)]
        for i in range(-1, per_row + 1):
            x = i * w + shift
            d.rectangle([x + 2, r * h + 2, x + w - 3, r * h + h - 3], fill=shade(base, tones[i % per_row]))
    return img


def window(img, box, frame, shutters=None, balcony=False):
    d = ImageDraw.Draw(img)
    x0, y0, x1, y1 = box
    d.rectangle([x0 - 12, y0 - 16, x1 + 12, y0 - 4], fill=(196, 190, 178))                 # lintel
    d.rectangle([x0 - 8, y0 - 6, x1 + 8, y1 + 6], fill=frame)
    for y in range(y0, y1):
        t = (y - y0) / (y1 - y0)
        d.line([x0, y, x1, y], fill=(int(120 - 80 * t), int(160 - 95 * t), int(195 - 105 * t)))  # sky in the glass
    d.polygon([(x0, y1 - 60), (x0 + 70, y0), (x0 + 110, y0), (x0, y1)], fill=(150, 185, 212))     # reflection
    mid = (x0 + x1) // 2
    d.rectangle([mid - 4, y0, mid + 4, y1], fill=frame)
    d.rectangle([x0, y0 + 66, x1, y0 + 72], fill=frame)
    if shutters:
        for sx0, sx1 in ((x0 - 62, x0 - 12), (x1 + 12, x1 + 62)):
            d.rectangle([sx0, y0 - 4, sx1, y1 + 4], fill=shutters)
            for y in range(y0 + 8, y1, 16):
                d.line([sx0 + 5, y, sx1 - 5, y], fill=shade(shutters, .65), width=4)
    d.rectangle([x0 - 22, y1 + 8, x1 + 22, y1 + 22], fill=(205, 200, 190))                  # sill
    d.rectangle([x0 - 22, y1 + 22, x1 + 22, y1 + 30], fill=(95, 85, 75))
    if balcony:
        d.rectangle([x0 - 56, y1 + 6, x1 + 56, y1 + 30], fill=(188, 180, 166))
        d.rectangle([x0 - 56, y1 - 74, x1 + 56, y1 - 64], fill=(55, 55, 58))
        for x in range(x0 - 52, x1 + 56, 24):
            d.rectangle([x, y1 - 68, x + 6, y1 + 8], fill=(55, 55, 58))


def slab(img, colour):
    """The floor slab line that separates two storeys."""
    d = ImageDraw.Draw(img)
    d.rectangle([0, S - 34, S, S], fill=colour)
    d.rectangle([0, S - 40, S, S - 34], fill=shade(colour, .7))
    return img


def save(name, img):
    # the 3D view's lights brighten a surface (roofs almost twice), so the files are drawn darker than they should look
    gain = 0.42 if name.startswith("roof") else 0.8
    img = img.convert("RGB").point(lambda v: int(v * gain))
    img.convert("P", palette=Image.ADAPTIVE, colors=128).save(os.path.join(OUT, name + ".png"), optimize=True)


def main():
    os.makedirs(OUT, exist_ok=True)
    img = slab(grain(bricks((170, 82, 56), (189, 176, 160), 26, 9), 9, 1), (168, 164, 156))    # Egyptian red brick + concrete frame
    ImageDraw.Draw(img).rectangle([0, 0, 22, S], fill=(160, 156, 148))
    window(img, (168, 120, 344, 356), (92, 62, 42))
    save("wall_brick", img)

    img = slab(grain(Image.new("RGB", (S, S), (214, 190, 150)), 9, 2), (178, 152, 116))
    window(img, (176, 100, 336, 360), (110, 74, 48), balcony=True)
    save("wall_plaster", img)

    img = slab(grain(bricks((198, 183, 152), (150, 138, 115), 10, 4), 12, 3), (160, 146, 120))
    window(img, (188, 112, 324, 364), (70, 52, 38), shutters=(62, 104, 92))
    save("wall_stone", img)

    img = Image.new("RGB", (S, S), (40, 52, 66))
    d = ImageDraw.Draw(img)
    for y in range(S - 90):
        t = y / (S - 90)
        d.line([0, y, S, y], fill=(int(128 - 70 * t), int(178 - 88 * t), int(208 - 88 * t)))
    d.polygon([(40, S - 90), (260, 0), (330, 0), (110, S - 90)], fill=(160, 205, 228))
    for x in (0, 170, 341, 504):
        d.rectangle([x, 0, x + 8, S], fill=(205, 212, 220))
    d.rectangle([0, S - 90, S, S], fill=(52, 66, 82))
    d.rectangle([0, S - 96, S, S - 86], fill=(205, 212, 220))
    save("wall_glass", grain(img, 3, 4))

    img = grain(Image.new("RGB", (S, S), (158, 153, 144)), 16, 5)
    d = ImageDraw.Draw(img)
    for p in (0, 256):
        d.line([p, 0, p, S], fill=(128, 124, 116), width=4)
        d.line([0, p, S, p], fill=(128, 124, 116), width=4)
    save("roof_concrete", img)

    img = Image.new("RGB", (S, S), (130, 60, 40))
    d = ImageDraw.Draw(img)
    for r in range(8):
        for c in range(8):
            x, y = c * 64, r * 64
            f = rnd.uniform(.85, 1.15)
            d.rounded_rectangle([x + 3, y - 10, x + 61, y + 58], 28, fill=shade((184, 88, 56), f))
            d.line([x + 20, y, x + 20, y + 46], fill=shade((214, 118, 80), f), width=8)
    save("roof_tiles", grain(img, 7, 6))


if __name__ == "__main__":
    main()
