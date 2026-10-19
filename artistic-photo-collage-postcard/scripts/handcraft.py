"""Seeded paper, deckled borders and colored-pencil marks; never edits photos."""

import hashlib
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps


def paper(size, rgb, strength, seed):
    rng = random.Random(seed)
    broad = Image.frombytes("L", (80, 80), bytes(
        128 + rng.randint(-strength * 2, strength * 2) for _ in range(6400)))
    broad = broad.resize(size, Image.Resampling.BICUBIC).filter(
        ImageFilter.GaussianBlur(max(1, min(size) // 80)))
    fine_size = min(1200, size[0]), min(1600, size[1])
    fine = Image.frombytes("L", fine_size, bytes(
        128 + rng.randint(-strength * 3, strength * 3)
        for _ in range(fine_size[0] * fine_size[1])))
    fine = fine.resize(size, Image.Resampling.BILINEAR)
    grain = ImageChops.add(broad, fine, scale=2)
    image = Image.merge("RGB", [grain.point([
        max(0, min(255, value - 128 + channel)) for value in range(256)])
        for channel in rgb])
    draw = ImageDraw.Draw(image)
    for _ in range(size[0] * size[1] // 180 if strength else 0):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        delta = rng.choice((-1, 1)) * rng.randint(2, max(2, strength * 3))
        shade = tuple(max(0, min(255, value + delta)) for value in rgb)
        draw.line((x, y, x + rng.randint(2, 12), y + rng.choice((-2, -1, 0, 1, 2))),
                  fill=shade, width=1)
    return image


def kraft_paper(size, rgb, strength, seed):
    image = paper(size, rgb, strength, seed)
    if not strength:
        return image
    rng = random.Random(seed + 1847)
    width, height = size
    # Irregular perimeter wear belongs to the backing paper, never the photos.
    mask_size = min(width, 256), min(height, 384)
    edge_width = min(mask_size) * 0.13
    values = []
    for y in range(mask_size[1]):
        for x in range(mask_size[0]):
            distance = min(x, y, mask_size[0] - 1 - x, mask_size[1] - 1 - y)
            fade = max(0, 1 - distance / max(1, edge_width))
            values.append(round(fade * rng.uniform(0.6, 1.0) * strength * 11))
    mask = Image.frombytes("L", mask_size, bytes(values)).resize(
        size, Image.Resampling.BICUBIC).filter(
            ImageFilter.GaussianBlur(max(1, min(size) / 180)))
    image.paste(tuple(round(c * 0.53) for c in rgb), (0, 0, width, height), mask)
    draw = ImageDraw.Draw(image)
    for _ in range(max(12, width * height // 12000)):
        side = rng.randrange(4)
        x, y = rng.randrange(width), rng.randrange(height)
        inset = rng.randrange(max(1, round(min(size) * 0.025)))
        if side == 0:
            x = inset
        elif side == 1:
            x = width - 1 - inset
        elif side == 2:
            y = inset
        else:
            y = height - 1 - inset
        shade = tuple(max(0, c - rng.randint(4, strength * 4)) for c in rgb)
        draw.line((x, y, min(width - 1, x + rng.randint(2, 9)),
                   min(height - 1, y + rng.randint(0, 2))), fill=shade, width=1)
    return image


def element(size, entry, seed):
    points = [tuple(point) for point in entry["points"]]
    alpha = Image.new("L", size, 0)
    ImageDraw.Draw(alpha).polygon(points, fill=255)
    bounds = alpha.getbbox()
    shade = tuple(int(entry["color"][i:i + 2], 16) for i in (1, 3, 5))
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    if bounds:
        texture = paper((bounds[2] - bounds[0], bounds[3] - bounds[1]), shade, 3, seed)
        local_alpha = alpha.crop(bounds)
        texture = texture.convert("RGBA")
        texture.putalpha(local_alpha)
        layer.paste(texture, bounds)
    return layer


def torn_border(size, pad, identifier, depth_ratio=0.58):
    seed = int.from_bytes(hashlib.sha256(identifier.encode("utf-8")).digest()[:8], "big")
    rng = random.Random(seed)
    width, height = size
    depth = max(1, min(pad - 2, round(pad * depth_ratio)))
    def edge(length):
        points = []
        position, current = 0, rng.uniform(0, depth)
        while position < length:
            span = rng.randint(max(6, pad), max(7, pad * 4))
            target = rng.uniform(0, depth)
            for i in range(0, min(span, length - position), 2):
                value = current + (target - current) * i / span
                points.append((position + i, max(0, min(depth, value + rng.uniform(-1.2, 1.2)))))
            position += span
            current = target
        return points

    # The tear remains strictly outside the rectangular source-photo area.
    contour = edge(width)
    contour += [(width - 1 - value, y) for y, value in edge(height)]
    contour += [(width - 1 - x, height - 1 - value) for x, value in edge(width)]
    contour += [(value, height - 1 - y) for y, value in edge(height)]
    alpha = Image.new("L", size, 0)
    ImageDraw.Draw(alpha).polygon(contour, fill=255)
    base = paper(size, (247, 245, 238), 2, seed).convert("RGBA")
    # Darker exposed fibers and a few pale streaks live only on the added rim.
    inner = alpha.filter(ImageFilter.MinFilter(3))
    rim = ImageChops.subtract(alpha, inner)
    base.paste((213, 208, 194, 255), (0, 0), rim)
    draw = ImageDraw.Draw(base)
    for _ in range((width + height) // 9):
        x, y = rng.randrange(width), rng.randrange(height)
        if x < pad - 2 or x >= width - pad + 2 or y < pad - 2 or y >= height - pad + 2:
            draw.line((x, y, x + rng.randint(1, 5), y + rng.choice((-1, 0, 1))),
                      fill=(230, 227, 215, 255), width=1)
    base.putalpha(alpha)
    return base


def marks(image, entries, seed):
    rng = random.Random(seed)
    for entry in entries:
        points = [tuple(p) for p in entry["points"]]
        rgb = tuple(int(entry["color"][i:i + 2], 16) for i in (1, 3, 5))
        kind = entry.get("kind", "line")
        width = entry["width"]
        if kind == "ink":
            ImageDraw.Draw(image).polygon(points, fill=rgb)
            continue
        if kind == "line":
            ImageDraw.Draw(image).line(points, fill=rgb, width=width)
            continue
        mask = Image.new("L", image.size, 0)
        draw = ImageDraw.Draw(mask)
        if kind == "block":
            draw.polygon(points, fill=110)
        else:
            for _ in range(3):
                jitter = [(x + rng.uniform(-1, 1), y + rng.uniform(-1, 1)) for x, y in points]
                draw.line(jitter, fill=rng.randint(95, 165), width=width)
        bounds = mask.getbbox()
        if not bounds:
            continue
        grain = Image.frombytes("L", (bounds[2] - bounds[0], bounds[3] - bounds[1]), bytes(
            rng.randint(60, 255) for _ in range((bounds[2] - bounds[0]) * (bounds[3] - bounds[1]))))
        textured = ImageChops.multiply(mask.crop(bounds), grain)
        image.paste(rgb, bounds, textured)
