#!/usr/bin/env python3
"""Deterministic local compositing; no network calls or source-file writes."""

import argparse
import hashlib
import io
import json
import math
import random
import re
import sys
import warnings
from pathlib import Path

from PIL import Image, ImageChops, ImageCms, ImageDraw, ImageFilter, ImageFont, ImageOps

import handcraft
import plog


Image.MAX_IMAGE_PIXELS = 40_000_000
INTERMEDIATE = {"plan.json", "candidate.png", "preview.png", "phone-preview.png"}
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".heic", ".heif", ".raw", ".cr2", ".cr3", ".nef",
    ".arw", ".dng", ".tif", ".tiff", ".webp", ".avif", ".bmp", ".gif",
}


class CollageError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def need(condition, code, message):
    if not condition:
        raise CollageError(code, message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def file_hash(path):
    with Path(path).open("rb") as stream:
        result = hashlib.sha256()
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(chunk)
        return result.hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def load_json(path):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            need(key not in result, "INVALID_JSON", "duplicate field: " + key)
            result[key] = value
        return result

    def invalid_constant(value):
        raise CollageError("INVALID_JSON", "non-finite JSON number: " + value)

    return json.loads(Path(path).read_text(encoding="utf-8-sig"),
                      object_pairs_hook=unique,
                      parse_constant=invalid_constant)


def write_new(path, data):
    with Path(path).open("xb") as stream:
        stream.write(data)


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def integer(value, low, high):
    return type(value) is int and low <= value <= high


def color(value):
    need(isinstance(value, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", value),
         "INVALID_PLAN", "colors must be #RRGGBB")
    return tuple(int(value[index:index + 2], 16) for index in (1, 3, 5))


def pair(value):
    return isinstance(value, list) and len(value) == 2 and all(number(v) for v in value)


def rectangle(value):
    need(isinstance(value, list) and len(value) == 4
         and all(number(v) and 0 <= v <= 1 for v in value)
         and value[0] < value[2] and value[1] < value[3],
         "INVALID_PLAN", "normalized rectangle must satisfy 0 <= left < right <= 1")
    return value


def decoded(path):
    path = Path(path).resolve(strict=True)
    need(path.stat().st_size <= 128 * 1024 * 1024, "INPUT_TOO_LARGE", str(path))
    data = path.read_bytes()
    with warnings.catch_warnings():
        warnings.simplefilter("error", Image.DecompressionBombWarning)
        with Image.open(io.BytesIO(data)) as raw:
            need(raw.format in {"JPEG", "PNG"}, "UNSUPPORTED_FORMAT",
                 "Only JPEG/PNG supported: " + path.name)
            need(getattr(raw, "n_frames", 1) == 1, "UNSUPPORTED_FORMAT",
                 "Animated/multiframe input: " + path.name)
            raw.load()
            image = ImageOps.exif_transpose(raw)
            alpha = image.convert("RGBA").getchannel("A")
            profile = image.info.get("icc_profile")
            if profile:
                try:
                    source = image if image.mode in {"RGB", "RGBA", "L", "CMYK", "LAB"} \
                        else image.convert("RGB")
                    image = ImageCms.profileToProfile(
                        source, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                        ImageCms.createProfile("sRGB"), outputMode="RGB")
                except Exception as exc:
                    raise CollageError("INVALID_COLOR_PROFILE", path.name) from exc
            else:
                need(image.mode != "CMYK", "INVALID_COLOR_PROFILE",
                     "CMYK requires a valid ICC profile: " + path.name)
            rgb = Image.new("RGB", image.size, "white")
            rgb.paste(image.convert("RGB"), mask=alpha)
            # Recreate from pixels so EXIF, comments and textual PNG chunks do
            # not leak through Pillow's info dictionary into exported files.
            clean = Image.frombytes("RGB", rgb.size, rgb.tobytes())
    return clean, {
        "source": str(path), "sha256": digest(data), "size": list(clean.size),
        "pixels_sha256": digest(canonical(list(clean.size)) + clean.tobytes()),
    }


def inspect(folder):
    folder = Path(folder).resolve(strict=True)
    need(folder.is_dir(), "INVALID_INPUT", "input must be a photo directory")
    photos, issues, ignored = [], [], []
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            ignored.append(path.name)
            continue
        try:
            image, info = decoded(path)
            image.close()
            photos.append(info)
        except (ValueError, OSError, Image.DecompressionBombWarning) as exc:
            issues.append({"file": path.name,
                           "code": getattr(exc, "code", "UNREADABLE_PHOTO"),
                           "message": str(exc)})
    hashes = [p["pixels_sha256"] for p in photos]
    if len(hashes) != len(set(hashes)):
        issues.append({"code": "DUPLICATE_PHOTO", "message": "Duplicate decoded content"})
    count = len(photos)
    return {"ok": count >= 5 and not issues, "count": count, "photos": photos,
            "issues": issues, "ignored_files": ignored,
            "next": "request_more" if count < 5 else "select_background_and_five_to_ten"}


def normalize_plan(path):
    path = Path(path).resolve(strict=True)
    plan = load_json(path)
    need(isinstance(plan, dict) and set(plan) <=
         {"canvas", "background", "photos", "marks", "text", "elements"},
         "INVALID_PLAN", "plan requires canvas and photos; unknown top-level field")
    canvas = plan.get("canvas", {})
    required_canvas = {"width", "height", "seed"} if "background" in plan else \
        {"width", "height", "paper", "seed", "texture"}
    need(isinstance(canvas, dict) and required_canvas <= set(canvas)
         and set(canvas) <= required_canvas | {"paper", "texture", "finish"},
         "INVALID_PLAN", "canvas fields")
    need(canvas.get("finish", "plain") in {"plain", "journal", "kraft"},
         "INVALID_PLAN", "paper finish must be plain, journal or kraft")
    width, height = canvas["width"], canvas["height"]
    need(integer(width, 1, 8192) and integer(height, 1, 8192) and width < height
         and width * height <= 20_000_000, "INVALID_PLAN", "explicit portrait canvas required")
    color(canvas.get("paper", "#ffffff"))
    need(integer(canvas.get("texture", 0), 0, 4) and type(canvas["seed"]) is int,
         "INVALID_PLAN", "invalid texture or seed")
    if "background" in plan:
        entry = plan["background"]
        need(isinstance(entry, dict) and set(entry) ==
             {"source", "subject", "crop", "protected", "brightness", "overlay"},
             "INVALID_PLAN", "background fields")
        need(isinstance(entry["source"], str) and bool(entry["source"])
             and isinstance(entry["subject"], str) and bool(entry["subject"].strip()),
             "INVALID_PLAN", "background source and recognizable scene required")
        entry["source"] = str((path.parent / entry["source"]).resolve(strict=True))
        rectangle(entry["crop"])
        need(isinstance(entry["protected"], list) and bool(entry["protected"]),
             "INVALID_PLAN", "background requires at least one visible landmark region")
        for rect in entry["protected"]:
            rectangle(rect)
        need(number(entry["brightness"]) and 0.65 <= entry["brightness"] <= 1
             and number(entry["overlay"]) and 0 <= entry["overlay"] <= 0.2
             and entry["brightness"] * (1 - entry["overlay"]) >= 0.6,
             "INVALID_PLAN", "background darkening must retain scene detail")
    photos = plan.get("photos")
    total = len(photos) + int("background" in plan) if isinstance(photos, list) else 0
    need(isinstance(photos, list) and 5 <= total <= 10, "INPUT_COUNT",
         "select five to ten distinct photos including the background")
    ids = set()
    for item in photos:
        required_photo = {
            "id", "source", "subject", "protected", "coverable", "crop",
            "width", "center", "angle", "border"}
        need(isinstance(item, dict) and required_photo <= set(item)
             and set(item) <= required_photo | {"torn_options", "shape", "frame_options"},
             "INVALID_PLAN", "photo fields")
        identifier = item["id"]
        need(isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9-]{1,24}", identifier)
             and identifier not in ids, "INVALID_PLAN", "photo IDs must be unique")
        ids.add(identifier)
        need(isinstance(item["subject"], str) and bool(item["subject"].strip()),
             "INVALID_PLAN", "subject confirmation required: " + identifier)
        need(isinstance(item["source"], str) and bool(item["source"]),
             "INVALID_PLAN", "source path required")
        item["source"] = str((path.parent / item["source"]).resolve(strict=True))
        rectangle(item["crop"])
        need(isinstance(item["protected"], list) and item["protected"]
             and isinstance(item["coverable"], list), "INVALID_PLAN", "protection list required")
        for rect in item["protected"] + item["coverable"]:
            rectangle(rect)
        need(integer(item["width"], 1, width) and pair(item["center"])
             and number(item["angle"]) and abs(item["angle"]) <= 12
             and item["border"] in {"none", "thin", "instant", "torn", "handdrawn", "dashed"},
             "INVALID_PLAN", "photo geometry invalid: " + identifier)
        if "shape" in item:
            shape = item["shape"]
            need(isinstance(shape, dict) and shape.get("kind") in
                 {"rectangle", "circle", "ellipse", "polygon", "cutout", "heart", "star"},
                 "INVALID_PLAN", "shape kind invalid")
            kind = shape["kind"]
            need(set(shape) == ({"kind", "points"} if kind == "polygon" else
                                {"kind", "mask"} if kind == "cutout" else {"kind"}),
                 "INVALID_PLAN", "shape fields")
            need(kind == "rectangle" or item["border"] not in {"instant", "torn"},
                 "INVALID_PLAN", "instant/torn frames require a rectangle")
            if kind == "polygon":
                points = shape["points"]
                need(isinstance(points, list) and 3 <= len(points) <= 256
                     and all(pair(p) and all(0 <= v <= 1 for v in p) for p in points),
                     "INVALID_PLAN", "normalized polygon points required")
            if kind == "cutout":
                need(isinstance(shape["mask"], str) and bool(shape["mask"]),
                     "INVALID_MASK", "local mask path required")
                shape["mask"] = str((path.parent / shape["mask"]).resolve(strict=True))
        if "torn_options" in item:
            options = item["torn_options"]
            need(item["border"] == "torn" and isinstance(options, dict)
                 and bool(options) and set(options) <= {"width_ratio", "depth_ratio"},
                 "INVALID_PLAN", "torn_options require torn border and known fields")
            for key, low, high in (("width_ratio", 0.015, 0.08), ("depth_ratio", 0.2, 0.8)):
                value = options.get(key, 0.045 if key == "width_ratio" else 0.58)
                need(number(value) and low <= value <= high,
                     "INVALID_PLAN", "invalid torn_options " + key)
        if "frame_options" in item:
            options = item["frame_options"]
            need(item["border"] in {"handdrawn", "dashed"}
                 and item.get("shape", {}).get("kind", "rectangle") == "rectangle"
                 and isinstance(options, dict) and "stroke_width" in options
                 and set(options) <= ({"stroke_width", "dash_length", "gap_length"}
                                      if item["border"] == "dashed" else {"stroke_width"}),
                 "INVALID_PLAN", "frame_options require rectangular pen frames")
            need(integer(options["stroke_width"], 2, 24), "INVALID_PLAN", "invalid frame stroke")
            if item["border"] == "dashed":
                need(integer(options.get("dash_length", 24), 8, 100)
                     and integer(options.get("gap_length", 14), 6, 80),
                     "INVALID_PLAN", "invalid frame dash/gap")
    need(isinstance(plan.setdefault("text", []), list), "INVALID_PLAN", "text must be an array")
    for entry in plan["text"]:
        required_text = {"value", "font", "size", "position", "color"}
        need(isinstance(entry, dict) and required_text <= set(entry)
             and set(entry) <= required_text |
             {"spacing", "align", "stroke_width", "stroke_color", "embolden"},
             "INVALID_PLAN", "text fields")
        need(isinstance(entry["value"], str) and entry["value"]
             and "\r" not in entry["value"] and len(entry["value"]) <= 500
             and integer(entry["size"], 1, min(width, height))
             and pair(entry["position"])
             and integer(entry.get("spacing", 4), 0, 100)
             and integer(entry.get("stroke_width", 0), 0, 4)
             and integer(entry.get("embolden", 0), 0, 3)
             and entry.get("align", "left") in {"left", "center", "right"},
             "INVALID_PLAN", "invalid multiline text")
        if "background" in plan:
            need(entry["size"] * min(390, width) / width >= 10,
                 "TEXT_TOO_SMALL", "text must remain readable at phone size")
        entry["font"] = str((path.parent / entry["font"]).resolve(strict=True))
        color(entry["color"])
        if "stroke_color" in entry:
            need(entry.get("stroke_width", 0) > 0, "INVALID_PLAN", "text stroke width required")
            color(entry["stroke_color"])
    need(isinstance(plan.setdefault("marks", []), list), "INVALID_PLAN", "marks must be an array")
    for entry in plan["marks"]:
        need(isinstance(entry, dict) and {"points", "color", "width"} <= set(entry)
             and set(entry) <= {"points", "color", "width", "kind"}
             and isinstance(entry["points"], list) and len(entry["points"]) >= 2
             and integer(entry["width"], 1, 20), "INVALID_PLAN", "mark fields")
        need(entry.get("kind", "line") in {"line", "pencil", "block", "ink"},
             "INVALID_PLAN", "mark kind invalid")
        need(entry.get("kind") not in {"block", "ink"} or len(entry["points"]) >= 3,
             "INVALID_PLAN", "block requires at least three polygon points")
        color(entry["color"])
        need(all(pair(p) and 0 <= p[0] < width and 0 <= p[1] < height
                 for p in entry["points"]), "OUT_OF_BOUNDS", "paper mark outside canvas")
    elements = plan.get("elements", [])
    need(isinstance(elements, list) and len(elements) <= 16,
         "INVALID_PLAN", "elements must be an array of at most 16 items")
    element_ids = set()
    for entry in elements:
        need(isinstance(entry, dict) and set(entry) ==
             {"id", "points", "color", "layer", "shadow"},
             "INVALID_PLAN", "element fields")
        identifier = entry["id"]
        need(isinstance(identifier, str) and re.fullmatch(r"[A-Za-z0-9-]{1,24}", identifier)
             and identifier not in element_ids, "INVALID_PLAN", "element IDs must be unique")
        element_ids.add(identifier)
        need(entry["layer"] in {"under", "over"} and isinstance(entry["points"], list)
             and 3 <= len(entry["points"]) <= 256, "INVALID_PLAN", "element polygon and layer")
        need(all(pair(p) and 0 <= p[0] < width and 0 <= p[1] < height
                 for p in entry["points"]), "OUT_OF_BOUNDS", "element outside canvas")
        points = entry["points"]
        area = abs(sum(p[0] * points[(i + 1) % len(points)][1]
                       - points[(i + 1) % len(points)][0] * p[1]
                       for i, p in enumerate(points)))
        need(area > 0, "INVALID_PLAN", "element polygon must have positive area")
        color(entry["color"])
        shadow = entry["shadow"]
        need(isinstance(shadow, dict) and set(shadow) == {"offset", "blur", "opacity"}
             and pair(shadow["offset"]) and all(0 <= v <= 40 for v in shadow["offset"])
             and integer(shadow["blur"], 0, 30) and integer(shadow["opacity"], 0, 100),
             "INVALID_PLAN", "element shadow must point down/right with limited blur and opacity")
    return plan


def paint_rect(mask, rect, crop, size, pad, fill):
    left, top, right, bottom = crop
    x0, y0, x1, y1 = rect
    x0, y0, x1, y1 = max(x0, left), max(y0, top), min(x1, right), min(y1, bottom)
    if x0 >= x1 or y0 >= y1:
        return
    box = (pad + math.floor((x0 - left) / (right - left) * size[0]),
           pad + math.floor((y0 - top) / (bottom - top) * size[1]),
           pad + math.ceil((x1 - left) / (right - left) * size[0]) - 1,
           pad + math.ceil((y1 - top) / (bottom - top) * size[1]) - 1)
    ImageDraw.Draw(mask).rectangle(box, fill=fill)


def make_tile(item, image):
    crop = item["crop"]
    for rect in item["protected"]:
        need(crop[0] <= rect[0] and crop[1] <= rect[1]
             and crop[2] >= rect[2] and crop[3] >= rect[3],
             "CROP_PROTECTED", "crop damages protected subject: " + item["id"])
    box = (math.floor(crop[0] * image.width), math.floor(crop[1] * image.height),
           math.ceil(crop[2] * image.width), math.ceil(crop[3] * image.height))
    # Map protection masks through the actual rounded pixel crop, not a nearby
    # ideal fractional crop, so masks and photo pixels share one transform.
    actual_crop = [box[0] / image.width, box[1] / image.height,
                   box[2] / image.width, box[3] / image.height]
    need(item["width"] <= box[2] - box[0], "LOW_RESOLUTION",
         "upscaling forbidden: " + item["id"])
    photo = image.crop(box)
    size = (item["width"], max(1, round(photo.height * item["width"] / photo.width)))
    photo = photo.resize(size, Image.Resampling.LANCZOS)
    shape = plog.shape_mask(item, image.size, actual_crop, size, box) if "shape" in item else None
    torn_options = item.get("torn_options", {})
    border_ratio = torn_options.get("width_ratio", 0.045) if item["border"] == "torn" else 0.025
    pad = 0 if item["border"] == "none" else max(2, round(size[0] * border_ratio))
    if "frame_options" in item:
        pad = max(pad, item["frame_options"]["stroke_width"] + 6)
    bottom = max(pad, round(size[0] * 0.12)) if item["border"] == "instant" else pad
    tile = Image.new("RGBA", (size[0] + pad * 2, size[1] + pad + bottom), (250, 250, 247, 255))
    if item["border"] == "torn":
        tile = handcraft.torn_border(
            tile.size, pad, item["id"], torn_options.get("depth_ratio", 0.58))
    tile.paste(photo, (pad, pad))
    if shape is not None or item["border"] in {"handdrawn", "dashed"}:
        tile = plog.shaped_frame(photo, shape if shape is not None else
                                Image.new("L", size, 255), pad, bottom, item["border"],
                                item.get("frame_options"), item["id"])
    protected = Image.new("L", tile.size, 0)
    unsafe = Image.new("L", tile.size, 0)
    ImageDraw.Draw(unsafe).rectangle(
        (pad, pad, pad + size[0] - 1, pad + size[1] - 1), fill=255)
    for rect in item["coverable"]:
        paint_rect(unsafe, rect, actual_crop, size, pad, 0)
    for rect in item["protected"]:
        paint_rect(protected, rect, actual_crop, size, pad, 255)
    if shape is not None:
        alpha = Image.new("L", tile.size, 0)
        alpha.paste(shape, (pad, pad))
        need(ImageChops.subtract(protected, alpha).getbbox() is None,
             "SHAPE_PROTECTED", "shape cuts protected subject: " + item["id"])
        unsafe = ImageChops.multiply(unsafe, alpha)
    if "shape" in item and item["shape"]["kind"] == "rectangle" and item["border"] == "torn":
        # Explicit rectangle shape retains the historical torn-frame renderer.
        tile = handcraft.torn_border(
            tile.size, pad, item["id"], torn_options.get("depth_ratio", 0.58))
        tile.paste(photo, (pad, pad))
    protected = protected.filter(ImageFilter.MaxFilter(3))
    unsafe = ImageChops.lighter(unsafe, protected)
    angle = item["angle"]
    tile = tile.rotate(angle, Image.Resampling.BICUBIC, expand=True)
    masks = []
    for mask in (protected, unsafe):
        mask = mask.rotate(angle, Image.Resampling.BICUBIC, expand=True)
        masks.append(mask.point(lambda value: 255 if value else 0))
    x = round(item["center"][0] - tile.width / 2)
    y = round(item["center"][1] - tile.height / 2)
    return {"id": item["id"], "image": tile, "protected": masks[0], "unsafe": masks[1],
            "alpha": tile.getchannel("A").point(lambda v: 255 if v else 0),
            "x": x, "y": y, "size": size}


def intersects(lower, mask_name, upper):
    left, top = max(lower["x"], upper["x"]), max(lower["y"], upper["y"])
    right = min(lower["x"] + lower["image"].width, upper["x"] + upper["image"].width)
    bottom = min(lower["y"] + lower["image"].height, upper["y"] + upper["image"].height)
    if left >= right or top >= bottom:
        return False
    a = lower[mask_name].crop((left - lower["x"], top - lower["y"],
                              right - lower["x"], bottom - lower["y"]))
    b = upper["alpha"].crop((left - upper["x"], top - upper["y"],
                             right - upper["x"], bottom - upper["y"]))
    return ImageChops.multiply(a, b).getbbox() is not None


def element_layer(entry, size, seed):
    image = handcraft.element(size, entry, seed)
    alpha = image.getchannel("A")
    need(alpha.getbbox() is not None, "INVALID_PLAN", "empty element")
    return {"id": entry["id"], "image": image, "alpha": alpha, "x": 0, "y": 0,
            "entry": entry}


def paste_element(image, element, safe=None):
    entry = element["entry"]
    shadow = Image.new("L", image.size, 0)
    shadow.paste(element["alpha"].point(lambda v: round(v * entry["shadow"]["opacity"] / 100)),
                 tuple(round(v) for v in entry["shadow"]["offset"]))
    shadow = shadow.filter(ImageFilter.GaussianBlur(entry["shadow"]["blur"]))
    if safe is not None:
        shadow = ImageChops.multiply(shadow, safe)
    image.paste((0, 0, 0), (0, 0, image.width, image.height), shadow)
    image.paste(element["image"], (0, 0), element["image"])


def compose(plan):
    canvas = plan["canvas"]
    size = canvas["width"], canvas["height"]
    tiles, inputs, seen_files, seen_pixels = [], [], set(), set()
    background_info, mask_inputs, landmark = None, [], None
    if "background" in plan:
        paper, background_info, crop = plog.background(plan["background"], size, decoded)
        seen_files.add(background_info["source"])
        seen_pixels.add(background_info["pixels_sha256"])
        protected = Image.new("L", size, 0)
        for rect in plan["background"]["protected"]:
            paint_rect(protected, rect, crop, size, 0, 255)
        landmark = {"image": paper, "x": 0, "y": 0, "protected": protected}
    pixels = 0
    for item in plan["photos"]:
        image, info = decoded(item["source"])
        need(info["source"] not in seen_files and info["pixels_sha256"] not in seen_pixels,
             "DUPLICATE_PHOTO", "duplicate photo: " + item["id"])
        seen_files.add(info["source"])
        seen_pixels.add(info["pixels_sha256"])
        info["id"] = item["id"]
        inputs.append(info)
        tile = make_tile(item, image)
        image.close()
        x, y = tile["x"], tile["y"]
        need(x >= 0 and y >= 0 and x + tile["image"].width <= size[0]
             and y + tile["image"].height <= size[1],
             "OUT_OF_BOUNDS", "photo or border outside canvas: " + item["id"])
        if background_info:
            need(min(tile["size"]) * min(390, size[0]) / size[0] >= 48,
                 "PHOTO_TOO_SMALL", "photo is unreadable at phone size: " + item["id"])
            need(not intersects(landmark, "protected", tile), "OVERLAP_BACKGROUND",
                 "photo hides protected background landmark: " + item["id"])
        if item.get("shape", {}).get("kind") == "cutout":
            mask_inputs.append({"source": item["shape"]["mask"],
                                "sha256": file_hash(item["shape"]["mask"])})
        pixels += tile["image"].width * tile["image"].height
        need(pixels <= size[0] * size[1] * 3, "RESOURCE_LIMIT", "excessive stacked tile area")
        for previous in tiles:
            need(not intersects(previous, "protected", tile), "OVERLAP_PROTECTED",
                 previous["id"] + " protected by " + item["id"])
            need(not intersects(previous, "unsafe", tile), "OVERLAP_UNCONFIRMED",
                 previous["id"] + " overlap not in coverable area: " + item["id"])
        tiles.append(tile)
    base_color = color(canvas.get("paper", "#ffffff"))
    rng = random.Random(canvas["seed"])
    noise_size = max(1, min(512, size[0])), max(1, min(512, size[1]))
    strength = canvas.get("texture", 0)
    noise = Image.frombytes("L", noise_size, bytes(
        128 + rng.randint(-strength, strength) for _ in range(noise_size[0] * noise_size[1])))
    noise = noise.resize(size, Image.Resampling.BILINEAR)
    if not background_info:
        paper = Image.merge("RGB", [noise.point([max(0, min(255, value - 128 + channel))
                                               for value in range(256)]) for channel in base_color])
    draw = ImageDraw.Draw(paper)
    for _ in range(size[0] * size[1] // 900 if strength and not background_info else 0):
        x, y = rng.randrange(size[0]), rng.randrange(size[1])
        delta = rng.choice((-strength, strength))
        draw.line((x, y, x + rng.randint(2, 10), y + rng.choice((-1, 0, 1))),
                  fill=tuple(max(0, min(255, c + delta)) for c in base_color))
    if not background_info and canvas.get("finish") == "journal":
        paper = handcraft.paper(size, base_color, strength, canvas["seed"])
    elif not background_info and canvas.get("finish") == "kraft":
        paper = handcraft.kraft_paper(size, base_color, strength, canvas["seed"])
    if landmark and plan["marks"]:
        mark_mask = Image.new("L", size, 0)
        mark_draw = ImageDraw.Draw(mark_mask)
        for entry in plan["marks"]:
            points = [tuple(p) for p in entry["points"]]
            if entry.get("kind") in {"block", "ink"}:
                mark_draw.polygon(points, fill=255)
            else:
                mark_draw.line(points, fill=255, width=entry["width"] + 4)
        need(ImageChops.multiply(mark_mask, landmark["protected"]).getbbox() is None,
             "OVERLAP_BACKGROUND", "mark hides protected background landmark")
    handcraft.marks(paper, plan["marks"], canvas["seed"])
    elements = [element_layer(entry, size, canvas["seed"] + index * 29)
                for index, entry in enumerate(plan.get("elements", []))]
    if landmark:
        for element in elements:
            need(not intersects(landmark, "protected", element), "OVERLAP_BACKGROUND",
                 "element hides protected background landmark: " + element["id"])
    for element in elements:
        if element["entry"]["layer"] == "under":
            paste_element(paper, element, ImageOps.invert(landmark["protected"])
                          if landmark else None)
    draw = ImageDraw.Draw(paper)
    occupied = Image.new("L", size, 0)
    for tile in tiles:
        local = Image.new("L", size, 0)
        local.paste(tile["alpha"], (tile["x"], tile["y"]))
        occupied = ImageChops.lighter(occupied, local)
    safe = Image.new("L", size, 255) if elements else None
    for element in elements:
        if element["entry"]["layer"] == "over":
            for tile in tiles:
                need(not intersects(tile, "protected", element), "OVERLAP_PROTECTED",
                     tile["id"] + " protected by element " + element["id"])
                need(not intersects(tile, "unsafe", element), "OVERLAP_UNCONFIRMED",
                     tile["id"] + " element overlap not in coverable area: " + element["id"])
    if elements:
        blocked = Image.new("L", size, 0)
        for tile in tiles:
            local = Image.new("L", size, 0)
            local.paste(tile["unsafe"], (tile["x"], tile["y"]))
            blocked = ImageChops.lighter(blocked, local)
        safe = ImageOps.invert(blocked)
        if landmark:
            safe = ImageChops.multiply(safe, ImageOps.invert(landmark["protected"]))
    font_inputs = []
    text_area = Image.new("L", size, 0)
    for entry in plan["text"]:
        font = ImageFont.truetype(entry["font"], entry["size"])
        options = {"font": font, "spacing": entry.get("spacing", 4),
                   "align": entry.get("align", "left")}
        if "stroke_width" in entry or "embolden" in entry:
            options["stroke_width"] = entry.get("stroke_width", 0) + entry.get("embolden", 0)
        bounds = draw.multiline_textbbox(tuple(entry["position"]), entry["value"], **options)
        need(bounds[0] >= 0 and bounds[1] >= 0 and bounds[2] <= size[0]
             and bounds[3] <= size[1], "OUT_OF_BOUNDS", "text outside canvas")
        need(occupied.crop(bounds).getbbox() is None, "TEXT_OVERLAP", "text touches photo/border")
        need(text_area.crop(bounds).getbbox() is None, "TEXT_OVERLAP", "text touches another note")
        if landmark:
            need(landmark["protected"].crop(bounds).getbbox() is None,
                 "OVERLAP_BACKGROUND", "text hides protected background landmark")
        for element in elements:
            need(element["alpha"].crop(bounds).getbbox() is None,
                 "TEXT_OVERLAP", "text touches decorative element")
        if safe is not None:
            ImageDraw.Draw(safe).rectangle(bounds, fill=0)
        ImageDraw.Draw(text_area).rectangle(bounds, fill=255)
        draw.multiline_text(tuple(entry["position"]), entry["value"],
                            fill=color(entry["color"]),
                            stroke_fill=color(entry.get("stroke_color", entry["color"])), **options)
        if entry.get("embolden", 0):
            ink_options = dict(options, stroke_width=entry["embolden"])
            draw.multiline_text(tuple(entry["position"]), entry["value"],
                                fill=color(entry["color"]), stroke_fill=color(entry["color"]),
                                **ink_options)
        font_inputs.append({"source": entry["font"], "sha256": file_hash(entry["font"])})
    # Shadows only affect exposed paper, never source-photo pixels.
    shadow = Image.new("L", size, 0)
    offset = max(1, round(min(size) * 0.003))
    for tile in tiles:
        local = Image.new("L", size, 0)
        local.paste(tile["image"].getchannel("A").point(lambda value: value // 6),
                    (tile["x"] + offset, tile["y"] + offset))
        local = local.filter(ImageFilter.GaussianBlur(max(1, offset)))
        shadow = ImageChops.lighter(shadow, local)
    shadow = ImageChops.multiply(shadow, ImageOps.invert(ImageChops.lighter(occupied, text_area)))
    if landmark:
        shadow = ImageChops.multiply(shadow, ImageOps.invert(landmark["protected"]))
    paper.paste(Image.new("RGB", size, (0, 0, 0)), mask=shadow)
    for tile in tiles:
        paper.paste(tile["image"], (tile["x"], tile["y"]), tile["image"])
    for element in elements:
        if element["entry"]["layer"] == "over":
            paste_element(paper, element, safe)
    fingerprints = {"photos": inputs, "fonts": font_inputs}
    if background_info:
        fingerprints["background"] = [background_info]
    if mask_inputs:
        fingerprints["masks"] = mask_inputs
    return paper, tiles, fingerprints


def png_bytes(image):
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def session(work):
    work = Path(work).resolve(strict=True)
    need((work / "session.json").is_file() and not (work / "session.json").is_symlink(),
         "INVALID_SESSION", "missing regular session file")
    state = load_json(work / "session.json")
    need(state.get("work") == str(work), "INVALID_SESSION", "session moved or directory mismatch")
    return work, state


def preview(plan_path, work, previous_work=None, change_request=None):
    plan = normalize_plan(plan_path)
    candidate, tiles, inputs = compose(plan)
    revision = 0
    need(change_request is None or (previous_work and isinstance(change_request, str)
                                    and bool(change_request.strip())),
         "INVALID_SESSION", "user change request requires previous session and reason")
    if previous_work:
        _, previous = session(previous_work)
        revision = 0 if change_request else previous["revision"] + 1
        need(revision <= 2, "REVISION_LIMIT", "only two automatic corrections permitted")
        old = sorted(p["sha256"] for p in previous["inputs"]["photos"])
        new = sorted(p["sha256"] for p in inputs["photos"])
        need(old == new, "SOURCE_SET_CHANGED", "changing photos requires a new user-confirmed task")
        need(previous["inputs"].get("background", []) == inputs.get("background", []),
             "SOURCE_SET_CHANGED", "changing background requires a new user-confirmed task")
    work = Path(work).resolve()
    need(not work.exists(), "OUTPUT_EXISTS", "task directory must be new: " + str(work))
    work.mkdir(parents=True, exist_ok=False)
    owned = {}

    def save(name, data):
        write_new(work / name, data)
        owned[name] = digest(data)

    save("plan.json", canonical(plan))
    save("candidate.png", png_bytes(candidate))
    numbered = candidate.copy()
    draw = ImageDraw.Draw(numbered)
    # Number labels belong to the inspection preview only.
    font = ImageFont.load_default(size=max(12, min(candidate.size) // 50))
    for tile in tiles:
        xy = tile["x"] + 2, tile["y"] + 2
        bounds = draw.textbbox(xy, tile["id"], font=font)
        draw.rectangle((bounds[0] - 1, bounds[1] - 1, bounds[2] + 1, bounds[3] + 1), fill="white")
        draw.text(xy, tile["id"], font=font, fill="black")
    save("preview.png", png_bytes(numbered))
    phone_width = min(390, candidate.width)
    phone = candidate.resize((phone_width, max(1, round(candidate.height * phone_width / candidate.width))),
                             Image.Resampling.LANCZOS)
    save("phone-preview.png", png_bytes(phone))
    token = digest(canonical({"owned": owned, "inputs": inputs, "revision": revision}))
    state = {"work": str(work), "status": "preview", "revision": revision,
             "owned": owned, "inputs": inputs, "approval_token": token}
    if change_request:
        state["user_change_request"] = change_request
        state["previous_work"] = str(Path(previous_work).resolve())
    write_new(work / "session.json", canonical(state))
    return {"ok": True, "work": str(work), "revision": revision, "approval_token": token,
            "candidate": str(work / "candidate.png"), "preview": str(work / "preview.png"),
            "phone_preview": str(work / "phone-preview.png"),
            "requires_user_confirmation": True}


def render(work, token):
    work, state = session(work)
    need(state["status"] == "preview", "INVALID_SESSION", "session is not awaiting approval")
    expected = digest(canonical({key: state[key] for key in ("owned", "inputs", "revision")}))
    need(token == expected == state["approval_token"], "STALE_APPROVAL", "approval token mismatch")
    need(set(state["owned"]) == INTERMEDIATE, "INVALID_SESSION", "unexpected owned files")
    for name, expected_hash in state["owned"].items():
        item = work / name
        need(not item.is_symlink() and item.is_file() and file_hash(item) == expected_hash,
             "STALE_APPROVAL", "preview or plan changed: " + name)
    plan = normalize_plan(work / "plan.json")
    image, _, inputs = compose(plan)
    need(inputs == state["inputs"] and digest(png_bytes(image)) == state["owned"]["candidate.png"],
         "STALE_APPROVAL", "source, font or rendering environment changed; preview again")
    data = (work / "candidate.png").read_bytes()
    need(not (work / "final.png").exists(), "OUTPUT_EXISTS", "final already exists")
    write_new(work / "final.png", data)
    state["status"] = "rendered_pending_visual_acceptance"
    state["final_sha256"] = digest(data)
    (work / "session.json").write_bytes(canonical(state))
    return {"ok": True, "final": str(work / "final.png"),
            "requires_visual_acceptance": True, "width": image.width, "height": image.height}


def cleanup(work, accepted):
    need(accepted, "ACCEPTANCE_REQUIRED", "user must accept final before cleanup")
    work, state = session(work)
    need(state["status"] in {"rendered_pending_visual_acceptance", "accepted"},
         "INVALID_SESSION", "no final available for acceptance")
    final = work / "final.png"
    need(not final.is_symlink() and final.is_file()
         and file_hash(final) == state["final_sha256"], "FINAL_CHANGED", "final changed")
    deleted, kept = [], []
    need(set(state["owned"]) == INTERMEDIATE, "INVALID_SESSION", "unexpected cleanup file list")
    for name, expected in state["owned"].items():
        path = work / name
        if not path.exists() and not path.is_symlink():
            continue
        if path.is_symlink() or path.resolve().parent != work or not path.is_file():
            kept.append({"file": name, "reason": "not a regular task file"})
        elif file_hash(path) != expected:
            kept.append({"file": name, "reason": "modified since creation"})
        else:
            path.unlink()
            deleted.append(name)
    for item in work.iterdir():
        if item.name not in INTERMEDIATE | {"session.json", "final.png"}:
            kept.append({"file": item.name, "reason": "not task-owned"})
    state["status"] = "accepted"
    state["cleanup"] = {"deleted": deleted, "kept": kept}
    # Remove absolute source paths from the surviving status record.
    for item in (state["inputs"]["photos"] + state["inputs"]["fonts"]
                 + state["inputs"].get("background", []) + state["inputs"].get("masks", [])):
        item.pop("source", None)
    (work / "session.json").write_bytes(canonical(state))
    return {"ok": True, "final": str(final), "deleted": deleted, "kept": kept}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    inspect_parser = commands.add_parser("inspect")
    inspect_parser.add_argument("--input", required=True)
    preview_parser = commands.add_parser("preview")
    preview_parser.add_argument("--plan", required=True)
    preview_parser.add_argument("--work", required=True)
    preview_parser.add_argument("--previous-work")
    preview_parser.add_argument("--user-change-request")
    render_parser = commands.add_parser("render")
    render_parser.add_argument("--work", required=True)
    render_parser.add_argument("--approval-token", required=True)
    cleanup_parser = commands.add_parser("cleanup")
    cleanup_parser.add_argument("--work", required=True)
    cleanup_parser.add_argument("--accepted", action="store_true")
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            result = inspect(args.input)
        elif args.command == "preview":
            result = preview(args.plan, args.work, args.previous_work, args.user_change_request)
        elif args.command == "render":
            result = render(args.work, args.approval_token)
        else:
            result = cleanup(args.work, args.accepted)
    except Exception as exc:
        result = {"ok": False, "code": getattr(exc, "code", "EXECUTION_FAILED"),
                  "message": str(exc)}
        if getattr(args, "work", None):
            result["work"] = str(Path(args.work).resolve())
    print(json.dumps(result, ensure_ascii=True))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
