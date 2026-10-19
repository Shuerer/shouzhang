"""Independent Plog regressions using only generated images and temporary files.

Run with: python -B -m unittest discover -s eval -p test_plog.py -v
"""

import copy
import hashlib
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont, PngImagePlugin


ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "scripts"))
import collage
import plog


FONT = Path("C:/Windows/Fonts/arial.ttf")
ERRORS = (collage.CollageError, plog.PlogError)


class PlogTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="plog-forward-test-")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.sources = self.base / "sources"
        self.sources.mkdir()
        self.plan_path = self.base / "proposal.json"

        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("private_location", "synthetic-only")
        background = Image.new("RGB", (720, 1200), (80, 130, 180))
        draw = ImageDraw.Draw(background)
        for y in range(0, 1200, 40):
            draw.rectangle((0, y, 719, y + 19),
                           fill=(90 + y // 20, 145, 195 - y // 40))
        draw.rectangle((576, 18, 684, 72), fill=(235, 210, 90))
        background.save(self.sources / "background.png", pnginfo=metadata)
        background.close()

        photos = []
        for index in range(10):
            image = Image.new("RGB", (240, 240),
                              (45 + index * 17, 190 - index * 11, 65 + index * 13))
            draw = ImageDraw.Draw(image)
            draw.rectangle((84, 84, 156, 156),
                           fill=(220 - index * 9, 55 + index * 12, 210))
            draw.line((0, 25 + index * 3, 239, 220 - index * 4),
                      fill=(240, 225, 200), width=5)
            source = self.sources / ("photo-%02d.png" % index)
            image.save(source, pnginfo=metadata)
            image.close()
            photos.append({
                "id": "p%d" % index, "source": str(source),
                "subject": "generated symbol %d" % index,
                "crop": [0, 0, 1, 1], "protected": [[0.35, 0.35, 0.65, 0.65]],
                "coverable": [], "width": 84,
                "center": [65 + index % 3 * 115, 140 + index // 3 * 130],
                "angle": 0, "border": "none",
            })
        self.all_photos = photos
        self.plan = {
            "canvas": {"width": 360, "height": 600, "seed": 23},
            "background": {
                "source": str(self.sources / "background.png"),
                "subject": "generated striped scene with yellow landmark",
                "crop": [0, 0, 1, 1], "protected": [[0.8, 0.015, 0.95, 0.06]],
                "brightness": 1, "overlay": 0,
            },
            "photos": copy.deepcopy(photos[:4]), "marks": [], "text": [],
        }

    def save(self):
        self.plan_path.write_text(json.dumps(self.plan), encoding="utf-8")
        return self.plan_path

    def normalized(self):
        return collage.normalize_plan(self.save())

    def compose(self):
        return collage.compose(self.normalized())

    def preview(self, name="run", previous=None):
        return collage.preview(self.save(), self.base / name, previous)

    def rejects(self, code, callback):
        with self.assertRaises(ERRORS) as raised:
            callback()
        self.assertEqual(raised.exception.code, code)

    def mask(self, mode="L", size=(240, 240), name="mask.png"):
        path = self.sources / name
        value = (255, 255, 255, 255) if mode == "RGBA" else 255
        with Image.new(mode, size, value) as image:
            image.save(path)
        return path

    def use_cutout(self, path=None):
        path = path or self.mask()
        self.plan["photos"][0]["shape"] = {"kind": "cutout", "mask": str(path)}
        return path

    def note(self, **changes):
        result = {"value": "WWW\nI", "font": str(FONT), "size": 18,
                  "position": [15, 38], "color": "#f32791",
                  "spacing": 12, "align": "left"}
        result.update(changes)
        return result

    def assert_no_final(self, work):
        self.assertFalse((Path(work) / "final.png").exists())
        self.assertEqual(collage.load_json(Path(work) / "session.json")["status"],
                         "preview")

    def test_background_source_and_brightness_preserve_all_foreground_pixels(self):
        self.plan["background"]["source"] = "sources/background.png"
        original, tiles, fingerprints = self.compose()
        with Image.open(self.sources / "background.png") as source:
            expected = source.convert("RGB").resize((360, 600), Image.Resampling.LANCZOS)
        for point in ((15, 15), (150, 40), (320, 20), (20, 570)):
            self.assertEqual(original.getpixel(point), expected.getpixel(point))
        info = fingerprints["background"][0]
        self.assertEqual(info["source"], str((self.sources / "background.png").resolve()))
        self.assertEqual(info["sha256"],
                         hashlib.sha256((self.sources / "background.png").read_bytes()).hexdigest())
        for brightness, overlay in ((0.8, 0), (1, 0.2), (0.75, 0.2)):
            with self.subTest(brightness=brightness, overlay=overlay):
                self.plan["background"].update(brightness=brightness, overlay=overlay)
                # Paper effects must not replace the selected photograph.
                self.plan["canvas"].update(paper="#ff00ff", texture=4, finish="kraft")
                darkened, changed_tiles, _ = self.compose()
                for point in ((15, 15), (150, 40), (320, 20), (20, 570)):
                    factor = brightness * (1 - overlay)
                    target = tuple(int(channel * factor) for channel in expected.getpixel(point))
                    self.assertEqual(darkened.getpixel(point), target)
                for item, tile, changed in zip(self.plan["photos"], tiles, changed_tiles):
                    box = (tile["x"], tile["y"], tile["x"] + 84, tile["y"] + 84)
                    with Image.open(item["source"]) as source:
                        photo = source.convert("RGB").resize((84, 84), Image.Resampling.LANCZOS)
                    self.assertEqual(original.crop(box).tobytes(), photo.tobytes())
                    self.assertEqual(darkened.crop(box).tobytes(), photo.tobytes())
                    self.assertEqual(tile["image"].tobytes(), changed["image"].tobytes())

    def test_total_five_seven_ten_includes_exactly_one_background(self):
        for total in (5, 7, 10):
            with self.subTest(total=total):
                self.plan["photos"] = copy.deepcopy(self.all_photos[:total - 1])
                result = self.preview("count-%d" % total)
                work = Path(result["work"])
                state = collage.load_json(work / "session.json")
                self.assertEqual(len(state["inputs"]["photos"]), total - 1)
                self.assertEqual(len(state["inputs"]["background"]), 1)
                sources = [entry["source"] for group in ("photos", "background")
                           for entry in state["inputs"][group]]
                self.assertEqual(len(set(sources)), total)
                final = collage.render(work, result["approval_token"])
                self.assertEqual(Path(final["final"]).read_bytes(),
                                 (work / "candidate.png").read_bytes())
                with Image.open(final["final"]) as image:
                    self.assertEqual(image.size, (360, 600))
                    self.assertNotIn("private_location", image.info)
                    self.assertNotIn("exif", image.info)

    def test_total_outside_five_to_ten_is_rejected(self):
        for total in (1, 4, 11):
            with self.subTest(total=total):
                self.plan["photos"] = copy.deepcopy(self.all_photos[:total - 1])
                self.rejects("INPUT_COUNT", self.normalized)

    def test_legacy_without_background_preserves_paper_and_photo_pixels(self):
        del self.plan["background"]
        self.plan["canvas"].update(paper="#dce8d1", texture=0)
        for total in (5, 7, 9, 10):
            with self.subTest(total=total):
                self.plan["photos"] = copy.deepcopy(self.all_photos[:total])
                image, tiles, inputs = self.compose()
                self.assertNotIn("background", inputs)
                self.assertEqual(len(tiles), total)
                self.assertEqual(image.getpixel((15, 15)), (220, 232, 209))
                tile = tiles[0]
                with Image.open(self.plan["photos"][0]["source"]) as source:
                    expected = source.convert("RGB").resize((84, 84), Image.Resampling.LANCZOS)
                box = (tile["x"], tile["y"], tile["x"] + 84, tile["y"] + 84)
                self.assertEqual(image.crop(box).tobytes(), expected.tobytes())
        result = self.preview("legacy")
        self.assertTrue(collage.render(result["work"], result["approval_token"])["ok"])

    def test_background_schema_requires_the_exact_six_fields(self):
        valid = copy.deepcopy(self.plan["background"])
        self.assertEqual(set(valid),
                         {"source", "subject", "crop", "protected", "brightness", "overlay"})
        for field in valid:
            with self.subTest(missing=field):
                self.plan["background"] = {key: value for key, value in valid.items()
                                           if key != field}
                self.rejects("INVALID_PLAN", self.normalized)
        for field in ("mask", "opacity", "lightness", "unknown"):
            with self.subTest(extra=field):
                self.plan["background"] = dict(valid, **{field: 0.1})
                self.rejects("INVALID_PLAN", self.normalized)

    def test_background_darkening_bounds_and_required_landmarks(self):
        valid = copy.deepcopy(self.plan["background"])
        cases = [
            {"brightness": 0.64}, {"brightness": 1.01}, {"brightness": True},
            {"overlay": -0.01}, {"overlay": 0.21}, {"overlay": False},
            {"brightness": 0.65, "overlay": 0.2},
            {"subject": " "}, {"protected": []},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                self.plan["background"] = dict(valid, **changes)
                self.rejects("INVALID_PLAN", self.normalized)

    def test_explicit_background_crop_has_no_hidden_second_crop(self):
        self.plan["background"].update(
            crop=[0.1, 0.1, 0.9, 0.9], protected=[[0.7, 0.12, 0.85, 0.15]])
        image, _, _ = self.compose()
        with Image.open(self.sources / "background.png") as source:
            expected = source.convert("RGB").crop((72, 120, 648, 1080)).resize(
                (360, 600), Image.Resampling.LANCZOS)
        self.assertEqual(image.crop((0, 0, 360, 80)).tobytes(),
                         expected.crop((0, 0, 360, 80)).tobytes())

    def test_background_ratio_crop_protection_and_upscaling(self):
        valid = copy.deepcopy(self.plan["background"])
        self.plan["background"].update(crop=[0, 0, 1, 0.8])
        self.rejects("BACKGROUND_RATIO", self.compose)
        self.plan["background"] = dict(valid, crop=[0.1, 0.1, 0.9, 0.9])
        self.rejects("CROP_PROTECTED", self.compose)
        small = self.sources / "small-background.png"
        with Image.new("RGB", (180, 300), (120, 180, 210)) as image:
            image.save(small)
        self.plan["background"] = dict(valid, source=str(small))
        self.rejects("LOW_RESOLUTION", self.compose)

    def test_background_landmark_blocks_foreground_and_elements(self):
        self.plan["photos"][0]["center"] = [310, 44]
        self.rejects("OVERLAP_BACKGROUND", self.compose)
        self.plan["photos"][0]["center"] = [65, 140]
        for layer in ("under", "over"):
            with self.subTest(layer=layer):
                self.plan["elements"] = [{
                    "id": "landmark-cover", "points": [[290, 10], [335, 10],
                                                        [335, 32], [290, 32]],
                    "color": "#e02040", "layer": layer,
                    "shadow": {"offset": [0, 0], "blur": 0, "opacity": 0},
                }]
                self.rejects("OVERLAP_BACKGROUND", self.compose)

    def test_background_landmark_cannot_be_painted_over_by_marks(self):
        baseline, _, _ = self.compose()
        self.plan["marks"] = [{"points": [[288, 22], [342, 22]],
                               "color": "#ff0000", "width": 12}]
        try:
            marked, _, _ = self.compose()
        except ERRORS as exc:
            self.assertEqual(exc.code, "OVERLAP_BACKGROUND")
        else:
            self.assertEqual(
                marked.getpixel((315, 22)), baseline.getpixel((315, 22)),
                "Accepted marks changed a pixel inside the protected background landmark")

    def test_background_cannot_reappear_as_foreground_by_path_or_pixels(self):
        valid = self.plan["photos"][0]["source"]
        for same_path in (True, False):
            with self.subTest(same_path=same_path):
                background = self.sources / "background.png"
                if same_path:
                    duplicate = background
                else:
                    duplicate = self.sources / "reencoded-background.png"
                    with Image.open(background) as image:
                        image.convert("RGB").save(duplicate, compress_level=0)
                    self.assertNotEqual(background.read_bytes(), duplicate.read_bytes())
                self.plan["photos"][0]["source"] = str(duplicate)
                self.rejects("DUPLICATE_PHOTO", self.compose)
        self.plan["photos"][0]["source"] = valid
        self.assertEqual(len(self.compose()[1]), 4)

    def test_real_shape_alpha_and_opaque_foreground_content(self):
        mask_path = self.mask()
        with Image.new("L", (240, 240), 0) as image:
            ImageDraw.Draw(image).rectangle((30, 30, 209, 209), fill=255)
            image.save(mask_path)
        shapes = [
            {"kind": "circle"}, {"kind": "ellipse"},
            {"kind": "polygon", "points": [[0.5, 0], [1, 1], [0, 1]]},
            {"kind": "cutout", "mask": str(mask_path)},
        ]
        for shape in shapes:
            with self.subTest(kind=shape["kind"]):
                item = self.plan["photos"][0]
                item["shape"] = shape
                item["crop"] = [0, 0.125, 1, 0.875] if shape["kind"] == "ellipse" else [0, 0, 1, 1]
                image, tiles, _ = self.compose()
                tile = tiles[0]
                alpha = tile["image"].getchannel("A")
                self.assertEqual(alpha.getpixel((0, 0)), 0)
                self.assertEqual(alpha.getpixel((alpha.width // 2, alpha.height // 2)), 255)
                self.assertEqual(alpha.getextrema(), (0, 255))
                with Image.open(item["source"]) as source:
                    crop = item["crop"]
                    box = (math.floor(crop[0] * 240), math.floor(crop[1] * 240),
                           math.ceil(crop[2] * 240), math.ceil(crop[3] * 240))
                    expected = source.convert("RGB").crop(box).resize(
                        tile["size"], Image.Resampling.LANCZOS)
                actual = image.crop((tile["x"], tile["y"],
                                     tile["x"] + alpha.width, tile["y"] + alpha.height))
                diff = ImageChops.difference(actual, expected)
                opaque = alpha.point(lambda value: 255 if value == 255 else 0)
                self.assertIsNone(ImageChops.multiply(
                    diff, Image.merge("RGB", (opaque, opaque, opaque))).getbbox())
                self.assertNotEqual(actual.getpixel((0, 0)), expected.getpixel((0, 0)))

    def test_line_frames_are_visible_and_dashed_frame_has_real_gaps(self):
        item = self.plan["photos"][0]
        image, _ = collage.decoded(item["source"])
        tiles = {}
        for border in ("thin", "handdrawn", "dashed"):
            item["border"] = border
            tiles[border] = collage.make_tile(item, image)["image"]
        thin = tiles["thin"].getchannel("A")
        dashed = tiles["dashed"].getchannel("A")
        self.assertEqual(thin.getextrema(), (255, 255))
        self.assertEqual(dashed.getextrema(), (0, 255))
        self.assertGreater(sum(v == 255 for v in dashed.crop((0, 0, dashed.width, 1)).getdata()), 0)
        self.assertNotEqual(tiles["handdrawn"].tobytes(), tiles["thin"].tobytes())
        self.assertEqual(dashed.crop((2, 2, 86, 86)).getextrema(), (255, 255))

    def test_heavier_pen_frames_preserve_entire_source_photo_and_real_dashes(self):
        item = self.plan["photos"][0]
        image, _ = collage.decoded(item["source"])
        expected = image.resize((84, 84), Image.Resampling.LANCZOS).tobytes()
        for border in ("handdrawn", "dashed"):
            with self.subTest(border=border):
                item.update(border=border, frame_options={"stroke_width": 7})
                tile = collage.make_tile(self.normalized()["photos"][0], image)["image"]
                pad = 13
                body = tile.crop((pad, pad, pad + 84, pad + 84))
                self.assertEqual(body.convert("RGB").tobytes(), expected)
                self.assertEqual(body.getchannel("A").getextrema(), (255, 255))
                self.assertEqual(tile.tobytes(), collage.make_tile(item, image)["image"].tobytes())
                alpha = tile.getchannel("A")
                if border == "dashed":
                    self.assertEqual(alpha.crop((10, 4, 100, 9)).getextrema(), (0, 255))
                else:
                    outline_rows = [alpha.crop((0, y, pad, y + 1)).getbbox()
                                    for y in range(20, tile.height - 20)]
                    self.assertGreater(len({box[0] for box in outline_rows if box}), 1)

    def test_stroke_width_materially_increases_outer_ink_without_touching_photo(self):
        item = self.plan["photos"][0]
        image, _ = collage.decoded(item["source"])
        areas = []
        for stroke in (2, 8):
            item.update(border="handdrawn", frame_options={"stroke_width": stroke})
            tile = collage.make_tile(item, image)["image"]
            pad = stroke + 6
            self.assertEqual(tile.getchannel("A").crop(
                (pad, pad, pad + 84, pad + 84)).getextrema(), (255, 255))
            areas.append(sum(tile.getchannel("A").getdata()) - 84 * 84 * 255)
        self.assertGreater(areas[1], areas[0] * 2.5)

    def test_invalid_pen_options_rejected_without_weakening_torn_frame(self):
        item = self.plan["photos"][0]
        for border, options in (
                ("none", {"stroke_width": 7}), ("torn", {"stroke_width": 7}),
                ("handdrawn", {"stroke_width": True}), ("handdrawn", {"stroke_width": 25}),
                ("handdrawn", {"stroke_width": 7, "dash_length": 24}),
                ("dashed", {"stroke_width": 7, "gap_length": -1}),
                ("dashed", {"dash_length": 24})):
            with self.subTest(border=border, options=options):
                item.update(border=border, frame_options=options)
                self.rejects("INVALID_PLAN", self.normalized)
        item.update(border="torn")
        item.pop("frame_options")
        image, _ = collage.decoded(item["source"])
        self.assertEqual(collage.make_tile(item, image)["alpha"].getextrema(), (0, 255))

    def test_solid_ink_is_opaque_and_cannot_cover_background_landmark(self):
        self.plan["marks"] = [{"kind": "ink", "points": [[10, 30], [70, 30], [40, 80]],
                               "color": "#fffbed", "width": 1}]
        image, _, _ = self.compose()
        self.assertEqual(image.getpixel((40, 40)), (255, 251, 237))
        self.plan["marks"][0]["points"] = [[290, 10], [340, 10], [315, 35]]
        self.rejects("OVERLAP_BACKGROUND", self.compose)

    @unittest.skipUnless(FONT.is_file(), "Arial is unavailable")
    def test_text_stroke_uses_real_ink_and_expanded_bounds(self):
        baseline, _, _ = self.compose()
        entry = self.note(stroke_width=2, stroke_color="#203020", embolden=1)
        self.plan["text"] = [entry]
        actual, _, _ = self.compose()
        expected = baseline.copy()
        ImageDraw.Draw(expected).multiline_text(
            tuple(entry["position"]), entry["value"],
            font=ImageFont.truetype(str(FONT), entry["size"]),
            fill=(243, 39, 145), spacing=12, align="left",
            stroke_width=3, stroke_fill=(32, 48, 32))
        ImageDraw.Draw(expected).multiline_text(
            tuple(entry["position"]), entry["value"],
            font=ImageFont.truetype(str(FONT), entry["size"]),
            fill=(243, 39, 145), spacing=12, align="left",
            stroke_width=1, stroke_fill=(243, 39, 145))
        self.assertEqual(actual.tobytes(), expected.tobytes())
        self.plan["text"] = [self.note(position=[0, 38], stroke_width=4)]
        self.rejects("OUT_OF_BOUNDS", self.compose)

    def test_cutout_uses_exact_integer_source_crop_despite_float_roundoff(self):
        item = self.plan["photos"][0]
        item["width"] = 84
        item["crop"] = [0.095, 0.095, 0.995, 0.995]
        path = self.use_cutout()
        with Image.new("L", (240, 240), 255) as mask:
            ImageDraw.Draw(mask).rectangle((0, 0, 55, 239), fill=0)
            mask.save(path)
        _, tiles, _ = self.compose()
        box = (22, 22, 239, 239)
        with Image.open(path) as mask:
            expected = mask.crop(box).resize((84, 84), Image.Resampling.LANCZOS)
        self.assertEqual(tiles[0]["image"].getchannel("A").tobytes(), expected.tobytes())

    def test_every_shape_rejects_protection_inside_its_box_but_outside_mask(self):
        path = self.mask()
        with Image.new("L", (240, 240), 0) as image:
            ImageDraw.Draw(image).rectangle((60, 60, 200, 200), fill=255)
            image.save(path)
        for shape in ({"kind": "circle"}, {"kind": "ellipse"},
                      {"kind": "polygon", "points": [[0.5, 0], [1, 1], [0, 1]]},
                      {"kind": "cutout", "mask": str(path)}):
            with self.subTest(kind=shape["kind"]):
                item = self.plan["photos"][0]
                item["shape"] = shape
                item["protected"] = [[0.01, 0.01, 0.15, 0.15]]
                self.rejects("SHAPE_PROTECTED", self.compose)

    def test_circle_requires_square_crop_ellipse_accepts_rectangular_crop(self):
        item = self.plan["photos"][0]
        item["crop"] = [0, 0.125, 1, 0.875]
        item["shape"] = {"kind": "circle"}
        self.rejects("SHAPE_RATIO", self.compose)
        item["shape"] = {"kind": "ellipse"}
        _, tiles, _ = self.compose()
        self.assertEqual(tiles[0]["size"], (84, 63))

    def test_circle_rejects_nonsquare_source_crop_even_if_thumbnail_rounds_near_square(self):
        item = self.plan["photos"][0]
        item["crop"] = [0, 0, 1, 236 / 240]
        item["shape"] = {"kind": "circle"}
        self.rejects("SHAPE_RATIO", self.compose)

    def test_cutout_checks_interior_holes_not_just_protected_rectangle_corners(self):
        path = self.use_cutout()
        self.assertEqual(len(self.compose()[1]), 4)
        with Image.new("L", (240, 240), 255) as image:
            ImageDraw.Draw(image).rectangle((116, 116, 124, 124), fill=0)
            image.save(path)
        self.rejects("SHAPE_PROTECTED", self.compose)

    def test_cutout_alpha_channel_and_crop_share_the_source_transform(self):
        path = self.mask(mode="RGBA")
        with Image.new("RGBA", (240, 240), (255, 255, 255, 255)) as image:
            ImageDraw.Draw(image).rectangle((0, 0, 55, 239), fill=(255, 255, 255, 0))
            image.save(path)
        self.use_cutout(path)
        self.plan["photos"][0]["crop"] = [0.125, 0.125, 0.875, 0.875]
        _, tiles, inputs = self.compose()
        with Image.open(path) as mask:
            expected = mask.getchannel("A").crop((30, 30, 210, 210)).resize(
                (84, 84), Image.Resampling.LANCZOS)
        self.assertEqual(tiles[0]["image"].getchannel("A").tobytes(), expected.tobytes())
        self.assertEqual(len(inputs["masks"]), 1)
        self.assertEqual(inputs["masks"][0]["source"], str(path.resolve()))

    def test_cutout_rejects_invalid_size_mode_format_and_empty_mask(self):
        cases = [
            ("wrong-size.png", "L", (239, 240), 255),
            ("rgb.png", "RGB", (240, 240), (255, 255, 255)),
            ("empty.png", "L", (240, 240), 0),
            ("mask.jpg", "L", (240, 240), 255),
        ]
        for name, mode, size, value in cases:
            with self.subTest(name=name):
                path = self.sources / name
                with Image.new(mode, size, value) as image:
                    image.save(path)
                self.use_cutout(path)
                self.rejects("INVALID_MASK", self.compose)

    def test_cutout_protection_requires_full_opacity(self):
        path = self.use_cutout()
        for opacity in (0, 128, 254):
            with self.subTest(opacity=opacity):
                with Image.new("L", (240, 240), 255) as image:
                    ImageDraw.Draw(image).rectangle((95, 95, 145, 145), fill=opacity)
                    image.save(path)
                self.rejects("SHAPE_PROTECTED", self.compose)

    @unittest.skipUnless(FONT.is_file(), "Arial is unavailable")
    def test_multiline_pixels_spacing_alignment_and_real_line_extents(self):
        baseline, _, _ = self.compose()
        font = ImageFont.truetype(str(FONT), 18)
        for align in ("left", "center", "right"):
            for spacing in (4, 12):
                with self.subTest(align=align, spacing=spacing):
                    entry = self.note(align=align, spacing=spacing)
                    self.plan["text"] = [entry]
                    actual, _, inputs = self.compose()
                    expected = baseline.copy()
                    options = {"font": font, "spacing": spacing, "align": align}
                    ImageDraw.Draw(expected).multiline_text(
                        tuple(entry["position"]), entry["value"],
                        fill=(243, 39, 145), **options)
                    self.assertEqual(actual.tobytes(), expected.tobytes())
                    ink = Image.new("L", (360, 600), 0)
                    ImageDraw.Draw(ink).multiline_text(
                        tuple(entry["position"]), entry["value"], fill=255, **options)
                    bands = []
                    for y in range(ink.height):
                        box = ink.crop((0, y, ink.width, y + 1)).getbbox()
                        if box:
                            if not bands or y > bands[-1][-1][0] + 1:
                                bands.append([])
                            bands[-1].append((y, box[0], box[2]))
                    self.assertEqual(len(bands), 2)
                    top_left = min(row[1] for row in bands[0])
                    bottom_left = min(row[1] for row in bands[1])
                    self.assertGreater(bands[1][0][0] - bands[0][-1][0], spacing)
                    if align == "left":
                        self.assertLessEqual(abs(top_left - bottom_left), 2)
                    else:
                        self.assertGreater(bottom_left, top_left)
                    self.assertEqual(len(inputs["fonts"]), 1)
                    self.assertEqual(inputs["fonts"][0]["source"], str(FONT.resolve()))

    @unittest.skipUnless(FONT.is_file(), "Arial is unavailable")
    def test_multiline_bounds_check_second_line_and_negative_coordinates(self):
        for position in ([15, 570], [350, 40], [-30, 40], [15, -20]):
            with self.subTest(position=position):
                self.plan["text"] = [self.note(position=position)]
                self.rejects("OUT_OF_BOUNDS", self.compose)

    @unittest.skipUnless(FONT.is_file(), "Arial is unavailable")
    def test_multiline_second_line_cannot_overlap_photo_note_or_element(self):
        self.plan["text"] = [self.note(position=[30, 65], spacing=14)]
        self.rejects("TEXT_OVERLAP", self.compose)
        self.plan["text"] = [self.note(), self.note(value="Note", position=[15, 68])]
        self.rejects("TEXT_OVERLAP", self.compose)
        self.plan["text"] = [self.note()]
        self.plan["elements"] = [{
            "id": "second-line", "points": [[15, 73], [80, 73], [80, 90], [15, 90]],
            "color": "#209040", "layer": "over",
            "shadow": {"offset": [0, 0], "blur": 0, "opacity": 0},
        }]
        self.rejects("TEXT_OVERLAP", self.compose)

    @unittest.skipUnless(FONT.is_file(), "Arial is unavailable")
    def test_multiline_landmark_overlap_and_phone_readability(self):
        self.plan["text"] = [self.note(value="Sky", position=[290, 8])]
        self.rejects("OVERLAP_BACKGROUND", self.compose)
        self.plan["text"] = [self.note(size=9)]
        self.rejects("TEXT_TOO_SMALL", self.normalized)

    def test_background_pixel_change_invalidates_approval_and_keeps_sources(self):
        result = self.preview()
        work = Path(result["work"])
        path = self.sources / "background.png"
        with Image.open(path) as source:
            changed = source.convert("RGB")
        # Only generated test inputs are changed, never external user material.
        changed.putpixel((30, 30), (240, 80, 160))
        changed.save(path)
        changed.close()
        before = path.read_bytes()
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(work, result["approval_token"]))
        self.assert_no_final(work)
        self.assertEqual(path.read_bytes(), before)

    def test_background_metadata_change_invalidates_even_with_identical_pixels(self):
        result = self.preview()
        path = self.sources / "background.png"
        with Image.open(path) as source:
            same_pixels = source.convert("RGB")
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("test_revision", "same pixels, different bytes")
        same_pixels.save(path, pnginfo=metadata)
        same_pixels.close()
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))
        self.assert_no_final(result["work"])

    def test_background_parameters_in_saved_plan_invalidate_approval(self):
        result = self.preview()
        path = Path(result["work"]) / "plan.json"
        plan = collage.load_json(path)
        plan["background"]["brightness"] = 0.8
        path.write_text(json.dumps(plan), encoding="utf-8")
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))
        self.assert_no_final(result["work"])

    def test_mask_change_outside_crop_still_invalidates_approval(self):
        path = self.use_cutout()
        self.plan["photos"][0]["crop"] = [0.125, 0.125, 0.875, 0.875]
        result = self.preview()
        with Image.new("L", (240, 240), 255) as mask:
            mask.putpixel((0, 0), 0)
            mask.save(path)
        _, _, changed_inputs = self.compose()
        old = collage.load_json(Path(result["work"]) / "session.json")
        self.assertNotEqual(changed_inputs["masks"], old["inputs"]["masks"])
        with Image.open(Path(result["work"]) / "candidate.png") as previous:
            self.assertEqual(previous.tobytes(), self.compose()[0].tobytes())
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))
        self.assert_no_final(result["work"])

    def test_mask_visible_change_invalidates_approval(self):
        path = self.use_cutout()
        result = self.preview()
        with Image.new("L", (240, 240), 255) as mask:
            ImageDraw.Draw(mask).rectangle((0, 0, 30, 239), fill=0)
            mask.save(path)
        changed, _, _ = self.compose()
        with Image.open(Path(result["work"]) / "candidate.png") as old:
            self.assertNotEqual(old.tobytes(), changed.tobytes())
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))
        self.assert_no_final(result["work"])

    def test_background_replacement_is_not_an_automatic_revision(self):
        previous = self.preview("original")
        replacement = self.sources / "replacement.png"
        with Image.new("RGB", (720, 1200), (160, 130, 210)) as image:
            image.save(replacement)
        self.plan["background"]["source"] = str(replacement)
        self.rejects("SOURCE_SET_CHANGED",
                     lambda: self.preview("replacement", previous["work"]))
        self.assertFalse((self.base / "replacement").exists())

    def test_cleanup_retains_photo_background_masks_and_final_and_redacts_paths(self):
        path = self.use_cutout()
        originals = {source: source.read_bytes() for source in self.sources.iterdir()}
        result = self.preview()
        work = Path(result["work"])
        self.rejects("ACCEPTANCE_REQUIRED", lambda: collage.cleanup(work, False))
        self.rejects("INVALID_SESSION", lambda: collage.cleanup(work, True))
        final = Path(collage.render(work, result["approval_token"])["final"])
        final_bytes = final.read_bytes()

        # Assets inside the task directory remain user-owned, too.
        copies = (("source-photo.png", self.plan["photos"][0]["source"]),
                  ("source-background.png", self.plan["background"]["source"]),
                  ("source-mask.png", path))
        for name, source in copies:
            (work / name).write_bytes(Path(source).read_bytes())
        modified_preview = b"synthetic user-edited preview"
        (work / "preview.png").write_bytes(modified_preview)
        report = collage.cleanup(work, True)
        self.assertEqual(set(report["deleted"]), {"plan.json", "candidate.png", "phone-preview.png"})
        self.assertEqual({entry["file"] for entry in report["kept"]},
                         {"preview.png", "source-photo.png", "source-background.png",
                          "source-mask.png"})
        self.assertEqual((work / "preview.png").read_bytes(), modified_preview)
        self.assertEqual(final.read_bytes(), final_bytes)
        for name, source in copies:
            self.assertEqual((work / name).read_bytes(), Path(source).read_bytes())
        self.assertEqual(originals, {source: source.read_bytes() for source in originals})
        state = collage.load_json(work / "session.json")
        self.assertEqual(state["status"], "accepted")
        for group in ("photos", "background", "masks", "fonts"):
            self.assertIn(group, state["inputs"])
            for item in state["inputs"][group]:
                self.assertNotIn("source", item)
        self.assertTrue(collage.cleanup(work, True)["ok"])
        self.assertEqual(final.read_bytes(), final_bytes)
        self.assertEqual(originals, {source: source.read_bytes() for source in originals})


if __name__ == "__main__":
    unittest.main()
