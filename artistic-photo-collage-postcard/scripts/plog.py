"""Photo-background and mask primitives; never write source images."""

import math
import hashlib
import random
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFilter, ImageOps


class PlogError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def need(condition, code, message):
    if not condition:
        raise PlogError(code, message)


def crop_box(crop, size):
    return (math.floor(crop[0] * size[0]), math.floor(crop[1] * size[1]),
            math.ceil(crop[2] * size[0]), math.ceil(crop[3] * size[1]))


def background(entry, size, decoded):
    image, info = decoded(entry["source"])
    box = crop_box(entry["crop"], image.size)
    cropped = image.crop(box)
    # An explicit crop must already match the canvas. Never hide another crop
    # inside ImageOps.fit after the user has reviewed protected landmarks.
    need(abs(cropped.width / cropped.height - size[0] / size[1]) <=
         2 / min(cropped.height, size[1]), "BACKGROUND_RATIO",
         "background crop must match canvas aspect ratio")
    need(cropped.width >= size[0] and cropped.height >= size[1],
         "LOW_RESOLUTION", "background upscaling forbidden")
    for rect in entry["protected"]:
        need(entry["crop"][0] <= rect[0] and entry["crop"][1] <= rect[1]
             and entry["crop"][2] >= rect[2] and entry["crop"][3] >= rect[3],
             "CROP_PROTECTED", "background crop damages a protected landmark")
    result = cropped.resize(size, Image.Resampling.LANCZOS)
    factor = entry["brightness"] * (1 - entry["overlay"])
    result = ImageEnhance.Brightness(result).enhance(factor)
    # Preserve visible source detail. Very dark source scenes need manual
    # review; a brightness parameter alone cannot prove semantic visibility.
    need(result.convert("L").getextrema()[1] >= 32, "BACKGROUND_TOO_DARK",
         "background has no adequately visible detail")
    actual_crop = [box[0] / image.width, box[1] / image.height,
                   box[2] / image.width, box[3] / image.height]
    image.close()
    return result, info, actual_crop


def shape_mask(item, source_size, actual_crop, size, pixel_crop=None):
    shape = item.get("shape", {"kind": "rectangle"})
    kind = shape["kind"]
    mask = Image.new("L", size, 0)
    draw = ImageDraw.Draw(mask)
    bounds = (0, 0, size[0] - 1, size[1] - 1)
    if kind == "rectangle":
        draw.rectangle(bounds, fill=255)
    elif kind in {"ellipse", "circle"}:
        box = pixel_crop if pixel_crop is not None else crop_box(actual_crop, source_size)
        need(kind != "circle" or box[2] - box[0] == box[3] - box[1],
             "SHAPE_RATIO", "circle requires a square source crop")
        draw.ellipse(bounds, fill=255)
    elif kind == "polygon":
        draw.polygon([(round(p[0] * (size[0] - 1)), round(p[1] * (size[1] - 1)))
                      for p in shape["points"]], fill=255)
    elif kind in {"heart", "star"}:
        points = []
        for index in range(200 if kind == "heart" else 10):
            angle = 2 * math.pi * index / (200 if kind == "heart" else 10)
            if kind == "heart":
                x = 16 * math.sin(angle) ** 3
                y = -(13 * math.cos(angle) - 5 * math.cos(2 * angle)
                      - 2 * math.cos(3 * angle) - math.cos(4 * angle))
                points.append(((x + 17) / 34, (y + 14) / 32))
            else:
                radius = 0.49 if index % 2 == 0 else 0.23
                points.append((0.5 + radius * math.sin(angle),
                               0.5 - radius * math.cos(angle)))
        draw.polygon([(round(x * (size[0] - 1)), round(y * (size[1] - 1)))
                      for x, y in points], fill=255)
    elif kind == "cutout":
        path = Path(shape["mask"])
        need(path.stat().st_size <= 128 * 1024 * 1024,
             "INPUT_TOO_LARGE", "cutout mask too large")
        with Image.open(path) as raw:
            need(raw.format == "PNG" and getattr(raw, "n_frames", 1) == 1
                 and raw.mode in {"1", "L", "LA", "RGBA"},
                 "INVALID_MASK", "cutout requires a grayscale or alpha single-frame PNG")
            need(raw.size == source_size, "INVALID_MASK",
                 "mask must match EXIF-oriented source dimensions")
            raw.load()
            channel = raw.getchannel("A") if "A" in raw.getbands() else raw.convert("L")
            box = pixel_crop if pixel_crop is not None else crop_box(actual_crop, source_size)
            mask = channel.crop(box).resize(
                size, Image.Resampling.LANCZOS)
    need(mask.getbbox() is not None, "INVALID_MASK", "shape mask is empty")
    return mask


def outlined_frame(photo, pad, border, options, identifier):
    """Draw heavier pen outlines entirely outside the rectangular photo."""
    size = photo.width + 2 * pad, photo.height + 2 * pad
    scale = 3
    layer = Image.new("RGBA", (size[0] * scale, size[1] * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    stroke = options["stroke_width"]
    inset = pad / 2
    corners = [(inset, inset), (size[0] - 1 - inset, inset),
               (size[0] - 1 - inset, size[1] - 1 - inset),
               (inset, size[1] - 1 - inset), (inset, inset)]
    seed = int.from_bytes(hashlib.sha256(identifier.encode("utf-8")).digest()[:8], "big")
    rng = random.Random(seed)
    points = []
    for start, end in zip(corners, corners[1:]):
        length = math.dist(start, end)
        count = max(2, math.ceil(length / 18))
        phase = rng.uniform(0, math.pi * 2)
        for index in range(count):
            t = index / count
            wobble = (math.sin(t * math.pi * 5 + phase) * stroke * 0.2 *
                      math.sin(t * math.pi)) if border == "handdrawn" else 0
            points.append((start[0] + (end[0] - start[0]) * t +
                           (wobble if start[0] == end[0] else 0),
                           start[1] + (end[1] - start[1]) * t +
                           (wobble if start[1] == end[1] else 0)))
    points.append(points[0])
    pen = (255, 252, 240, 255)
    if border == "handdrawn":
        draw.line([(round(x * scale), round(y * scale)) for x, y in points],
                  fill=pen, width=stroke * scale, joint="curve")
    else:
        dash = options.get("dash_length", max(12, stroke * 3))
        gap = options.get("gap_length", max(10, stroke * 2))
        period, travelled = dash + gap, 0
        for start, end in zip(points, points[1:]):
            length = math.dist(start, end)
            position = 0
            while position < length - 1e-7:
                phase = travelled % period
                painting = phase < dash
                remaining = (dash if painting else period) - phase
                step = min(length - position, max(1e-6, remaining))
                if painting:
                    segment = [(round((start[0] + (end[0] - start[0]) * t / length) * scale),
                                round((start[1] + (end[1] - start[1]) * t / length) * scale))
                               for t in (position, position + step)]
                    draw.line(segment, fill=pen, width=stroke * scale)
                position += step
                travelled += step
    tile = layer.resize(size, Image.Resampling.LANCZOS)
    tile.paste(photo, (pad, pad))
    return tile


def shaped_frame(photo, mask, pad, bottom, border, options=None, identifier="frame"):
    if options is not None:
        need(mask.getextrema() == (255, 255), "INVALID_PLAN",
             "pen frame options require a rectangular photo")
        return outlined_frame(photo, pad, border, options, identifier)
    size = (photo.width + 2 * pad, photo.height + pad + bottom)
    content = Image.new("L", size, 0)
    content.paste(mask, (pad, pad))
    outer = content.filter(ImageFilter.MaxFilter(2 * pad + 1)) if pad else content.copy()
    if border == "instant":
        need(mask.getextrema() == (255, 255), "INVALID_PLAN",
             "instant frame requires a rectangular photo")
        outer = Image.new("L", size, 255)
    tile = Image.new("RGBA", size, (250, 250, 247, 0))
    tile.putalpha(outer)
    if border in {"handdrawn", "dashed"}:
        inset = ImageOps.expand(outer, border=1, fill=0).filter(
            ImageFilter.MinFilter(3)).crop((1, 1, size[0] + 1, size[1] + 1))
        edge = ImageChops.subtract(outer, inset)
        if border == "dashed":
            stripe = Image.new("L", size, 0)
            draw = ImageDraw.Draw(stripe)
            for x in range(-size[1], size[0], 14):
                draw.line((x, 0, x + size[1], size[1]), fill=255, width=7)
            edge = ImageChops.multiply(edge, stripe)
            tile.putalpha(ImageChops.lighter(content, edge))
        tile.paste((255, 252, 240), (0, 0, size[0], size[1]), edge)
    # Paste unmodified RGB under the actual alpha, without blending twice.
    tile.paste(photo, (pad, pad))
    photo_alpha = tile.getchannel("A")
    photo_alpha.paste(mask, (pad, pad))
    tile.putalpha(photo_alpha)
    return tile
