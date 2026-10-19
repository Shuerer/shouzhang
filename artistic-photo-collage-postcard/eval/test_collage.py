"""Synthetic-only regression suite; no real customer photos or remote calls."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from PIL import Image, ImageDraw, PngImagePlugin


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import collage
import package_skill
import selfcheck


def fixture(folder):
    folder = Path(folder)
    photos = folder / "photos"
    photos.mkdir()
    items = []
    colors = ["#b84949", "#25866f", "#7472a4", "#b68c24", "#3d829a",
              "#a14d86", "#587d32", "#ce6d3f", "#5776ae"]
    for index, value in enumerate(colors):
        image = Image.new("RGB", (600, 400), value)
        draw = ImageDraw.Draw(image)
        draw.rectangle((180, 100, 420, 300), fill="#f4f4f4")
        draw.ellipse((240, 120, 360, 240), fill=value)
        draw.text((285, 260), str(index + 1), fill="black")
        metadata = PngImagePlugin.PngInfo()
        metadata.add_text("private_location", "test-only-not-a-real-location")
        source = photos / ("%02d.png" % index)
        image.save(source, pnginfo=metadata)
        items.append({
            "id": str(index + 1), "source": str(source),
            "subject": "synthetic center symbol " + str(index + 1),
            "protected": [[0.3, 0.25, 0.7, 0.75]], "coverable": [],
            "crop": [0, 0, 1, 1], "width": 220,
            "center": [160 + (index % 3) * 290, 240 + (index // 3) * 400],
            "angle": 0, "border": "thin",
        })
    plan = {"canvas": {"width": 900, "height": 1350, "paper": "#e5ecea",
                       "texture": 2, "seed": 7},
            "photos": items, "marks": [], "text": []}
    return plan


class CollageTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="collage-regression-")
        self.base = Path(self.temp.name)
        self.plan = fixture(self.base)
        self.plan_path = self.base / "proposal.json"

    def tearDown(self):
        self.temp.cleanup()

    def save(self):
        self.plan_path.write_text(json.dumps(self.plan), encoding="utf-8")
        return self.plan_path

    def preview(self, name="run", previous=None):
        return collage.preview(self.save(), self.base / name, previous)

    def rejects(self, code, callback):
        with self.assertRaises(collage.CollageError) as raised:
            callback()
        self.assertEqual(raised.exception.code, code)
        self.assertFalse((self.base / "run" / "final.png").exists())

    def test_full_flow_pixels_privacy_and_sources(self):
        before = {p: collage.file_hash(p) for p in (self.base / "photos").iterdir()}
        result = self.preview()
        work = Path(result["work"])
        candidate = (work / "candidate.png").read_bytes()
        final = collage.render(work, result["approval_token"])
        self.assertEqual(Path(final["final"]).read_bytes(), candidate)
        with Image.open(final["final"]) as image:
            self.assertEqual(image.size, (900, 1350))
            self.assertNotIn("exif", image.info)
            self.assertNotIn("private_location", image.info)
            self.assertNotIn("comment", image.info)
        normalized = collage.normalize_plan(work / "plan.json")
        _, tiles, _ = collage.compose(normalized)
        first, _ = collage.decoded(normalized["photos"][0]["source"])
        expected = first.resize((220, 147), Image.Resampling.LANCZOS)
        with Image.open(final["final"]) as image:
            tile = tiles[0]
            pad = max(2, round(220 * 0.025))
            actual = image.crop((tile["x"] + pad, tile["y"] + pad,
                                 tile["x"] + pad + 220, tile["y"] + pad + 147))
            self.assertEqual(actual.tobytes(), expected.tobytes())
        self.assertEqual(before, {p: collage.file_hash(p) for p in before})

    def test_inspect_counts_and_unsupported_not_silent(self):
        report = collage.inspect(self.base / "photos")
        self.assertTrue(report["ok"])
        (self.base / "photos" / "bad.heic").write_bytes(b"not an image")
        report = collage.inspect(self.base / "photos")
        self.assertFalse(report["ok"])
        self.assertEqual(report["count"], 9)
        self.assertEqual(len(report["issues"]), 1)

    def test_less_than_five(self):
        self.plan["photos"] = self.plan["photos"][:4]
        self.rejects("INPUT_COUNT", self.preview)

    def test_duplicate_pixels_under_another_filename(self):
        duplicate = self.base / "photos" / "copy.png"
        duplicate.write_bytes(Path(self.plan["photos"][0]["source"]).read_bytes())
        self.plan["photos"][1]["source"] = str(duplicate)
        self.rejects("DUPLICATE_PHOTO", self.preview)

    def test_upscale_rejected(self):
        self.plan["photos"][0]["width"] = 601
        self.rejects("LOW_RESOLUTION", self.preview)

    def test_protected_crop_rejected(self):
        self.plan["photos"][0]["crop"] = [0.5, 0, 1, 1]
        self.rejects("CROP_PROTECTED", self.preview)

    def test_protected_overlap_rejected(self):
        self.plan["photos"][1]["center"] = self.plan["photos"][0]["center"][:]
        self.rejects("OVERLAP_PROTECTED", self.preview)

    def test_background_overlap_requires_explicit_coverable(self):
        self.plan["photos"][1]["center"] = [350, 240]
        self.rejects("OVERLAP_UNCONFIRMED", self.preview)
        self.plan["photos"][0]["coverable"] = [[0.8, 0, 1, 1]]
        self.assertTrue(self.preview()["ok"])

    def test_border_and_rotation_must_fit_canvas(self):
        self.plan["photos"][0]["center"] = [100, 100]
        self.plan["photos"][0]["angle"] = 12
        self.rejects("OUT_OF_BOUNDS", self.preview)

    def test_marks_do_not_draw_on_photos(self):
        self.plan["canvas"]["texture"] = 0
        clean, _, _ = collage.compose(collage.normalize_plan(self.save()))
        self.plan["marks"] = [{"points": [[0, 240], [899, 240]], "color": "#ff0000", "width": 3}]
        marked, tiles, _ = collage.compose(collage.normalize_plan(self.save()))
        tile = tiles[0]
        box = (tile["x"], tile["y"], tile["x"] + tile["image"].width,
               tile["y"] + tile["image"].height)
        self.assertEqual(clean.crop(box).tobytes(), marked.crop(box).tobytes())
        self.assertNotEqual(clean.getpixel((0, 240)), marked.getpixel((0, 240)))

    def test_modified_plan_invalidates_approval(self):
        result = self.preview()
        plan = Path(result["work"]) / "plan.json"
        plan.write_bytes(plan.read_bytes() + b"\n")
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))

    def test_source_change_invalidates_approval(self):
        result = self.preview()
        image = Image.new("RGB", (600, 400), "#000000")
        image.save(self.plan["photos"][0]["source"])
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))

    def test_wrong_token_and_changed_preview_rejected(self):
        result = self.preview()
        self.rejects("STALE_APPROVAL", lambda: collage.render(result["work"], "wrong"))
        (Path(result["work"]) / "preview.png").write_bytes(b"modified")
        self.rejects("STALE_APPROVAL",
                     lambda: collage.render(result["work"], result["approval_token"]))

    def test_retries_bounded_to_two(self):
        first = self.preview("run0")
        second = self.preview("run1", first["work"])
        third = self.preview("run2", second["work"])
        self.assertEqual(third["revision"], 2)
        self.rejects("REVISION_LIMIT", lambda: self.preview("run3", third["work"]))

    def test_existing_work_never_overwritten(self):
        result = self.preview()
        before = {p.name: collage.file_hash(p) for p in Path(result["work"]).iterdir()}
        self.rejects("OUTPUT_EXISTS", self.preview)
        self.assertEqual(before, {p.name: collage.file_hash(p) for p in Path(result["work"]).iterdir()})

    def test_cleanup_needs_acceptance_and_keeps_modified_unknown_sources(self):
        result = self.preview()
        work = Path(result["work"])
        self.rejects("ACCEPTANCE_REQUIRED", lambda: collage.cleanup(work, False))
        self.rejects("INVALID_SESSION", lambda: collage.cleanup(work, True))
        collage.render(work, result["approval_token"])
        (work / "notes.txt").write_text("user-owned", encoding="utf-8")
        (work / "preview.png").write_bytes(b"user-edited")
        before = {p: collage.file_hash(p) for p in (self.base / "photos").iterdir()}
        report = collage.cleanup(work, True)
        self.assertTrue((work / "notes.txt").exists())
        self.assertTrue((work / "preview.png").exists())
        self.assertTrue((work / "final.png").exists())
        self.assertFalse((work / "candidate.png").exists())
        self.assertFalse((work / "plan.json").exists())
        self.assertEqual(before, {p: collage.file_hash(p) for p in before})
        self.assertEqual(len(report["kept"]), 2)
        self.assertTrue(collage.cleanup(work, True)["ok"])

    def test_corrupt_jpeg_and_nonfinite_plan(self):
        path = Path(self.plan["photos"][0]["source"])
        path.write_bytes(b"bad")
        with self.assertRaises(OSError):
            self.preview()
        self.plan_path.write_text('{"width": NaN}', encoding="utf-8")
        self.rejects("INVALID_JSON", lambda: collage.normalize_plan(self.plan_path))

    def test_exif_orientation_applied(self):
        image = Image.new("RGB", (600, 400), "#326789")
        exif = Image.Exif()
        exif[274] = 6
        exif[270] = "test-private-description"
        path = self.base / "oriented.jpg"
        image.save(path, exif=exif)
        decoded, _ = collage.decoded(path)
        self.assertEqual(decoded.size, (400, 600))
        self.assertEqual(decoded.info, {})

    def test_cli_failure_is_json_nonzero(self):
        self.plan["photos"] = self.plan["photos"][:4]
        result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "collage.py"),
                                 "preview", "--plan", str(self.save()),
                                 "--work", str(self.base / "cli-run")],
                                capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(json.loads(result.stdout)["code"], "INPUT_COUNT")

    def test_selfcheck_readonly_and_draft_packaging(self):
        before = {p.relative_to(ROOT).as_posix(): collage.file_hash(p)
                  for p in ROOT.rglob("*") if p.is_file()}
        report = selfcheck.check(ROOT)
        self.assertTrue(report["ok"], report)
        after = {p.relative_to(ROOT).as_posix(): collage.file_hash(p)
                 for p in ROOT.rglob("*") if p.is_file()}
        self.assertEqual(before, after)
        with self.assertRaises(ValueError):
            package_skill.build(ROOT, self.base / "submission.zip")
        output = self.base / "draft.zip"
        package_skill.build(ROOT, output, draft=True)
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            self.assertTrue(all(n.startswith(ROOT.name + "/") for n in names))
            self.assertTrue(all("__pycache__" not in n and ".." not in n for n in names))
            self.assertIn(ROOT.name + "/MANIFEST.json", names)
            self.assertIsNone(archive.testzip())

    def test_cache_does_not_bypass_manifest_validation(self):
        copy_root = self.base / ROOT.name
        shutil.copytree(ROOT, copy_root)
        cache = copy_root / "__pycache__"
        cache.mkdir()
        (cache / "ignored.pyc").write_bytes(b"cache")
        manifest_path = copy_root / "MANIFEST.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["version_tag"] = "v999.0.0"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(ValueError):
            package_skill.build(copy_root, self.base / "invalid.zip", draft=True)

    def test_rotated_mixed_borders_and_portrait(self):
        for index, entry in enumerate(self.plan["photos"]):
            entry["angle"] = [-3, 2, 0][index % 3]
            entry["border"] = ["none", "thin", "instant"][index % 3]
        source = Path(self.plan["photos"][1]["source"])
        with Image.open(source) as image:
            image.transpose(Image.Transpose.ROTATE_90).save(source)
        result = self.preview()
        self.assertTrue(result["ok"])
        rendered = collage.render(result["work"], result["approval_token"])
        self.assertTrue(Path(rendered["final"]).is_file())

    def test_more_than_nine_and_animated_png(self):
        extra = Image.new("RGB", (100, 150), "#235678")
        extra.save(self.base / "photos" / "extra.jpg")
        report = collage.inspect(self.base / "photos")
        self.assertTrue(report["ok"])
        self.assertEqual(report["count"], 10)
        self.assertEqual(report["next"], "select_background_and_five_to_ten")
        first = Image.new("RGB", (100, 100), "#333333")
        last = Image.new("RGB", (100, 100), "#cccccc")
        animated = self.base / "photos" / "animated.png"
        first.save(animated, save_all=True, append_images=[last], duration=100)
        self.rejects("UNSUPPORTED_FORMAT", lambda: collage.decoded(animated))

    def test_torn_border_preserves_entire_photo_and_has_transparent_worn_rim(self):
        item = self.plan["photos"][0]
        item["border"] = "torn"
        image, _ = collage.decoded(item["source"])
        tile = collage.make_tile(item, image)
        pad = max(2, round(item["width"] * 0.045))
        actual = tile["image"].crop((pad, pad, pad + tile["size"][0],
                                    pad + tile["size"][1]))
        expected = image.resize(tile["size"], Image.Resampling.LANCZOS)
        self.assertEqual(actual.convert("RGB").tobytes(), expected.tobytes())
        self.assertEqual(actual.getchannel("A").getextrema(), (255, 255))
        self.assertEqual(tile["alpha"].getextrema(), (0, 255))
        again = collage.make_tile(item, image)
        self.assertEqual(tile["image"].tobytes(), again["image"].tobytes())

    def test_journal_pencil_and_color_blocks_stay_behind_photos(self):
        self.plan["canvas"]["finish"] = "journal"
        self.plan["canvas"]["texture"] = 4
        for entry in self.plan["photos"]:
            entry["border"] = "torn"
        clean, tiles, _ = collage.compose(collage.normalize_plan(self.save()))
        self.plan["marks"] = [
            {"points": [[0, 240], [899, 240]], "color": "#dd2020", "width": 10, "kind": "pencil"},
            {"points": [[0, 240], [899, 240], [899, 280], [0, 280]],
             "color": "#2070dd", "width": 1, "kind": "block"},
        ]
        marked, _, _ = collage.compose(collage.normalize_plan(self.save()))
        self.assertNotEqual(clean.tobytes(), marked.tobytes())
        for tile in tiles:
            pad = max(2, round(tile["size"][0] * 0.045))
            box = (tile["x"] + pad, tile["y"] + pad,
                   tile["x"] + pad + tile["size"][0], tile["y"] + pad + tile["size"][1])
            self.assertEqual(clean.crop(box).tobytes(), marked.crop(box).tobytes())
        repeat, _, _ = collage.compose(collage.normalize_plan(self.save()))
        self.assertEqual(marked.tobytes(), repeat.tobytes())

    def test_torn_options_defaults_and_varying_edges_preserve_photo(self):
        item = self.plan["photos"][0]
        item["border"] = "torn"
        image, _ = collage.decoded(item["source"])
        legacy = collage.make_tile(item, image)
        item["torn_options"] = {"width_ratio": 0.045, "depth_ratio": 0.58}
        explicit = collage.make_tile(item, image)
        self.assertEqual(legacy["image"].tobytes(), explicit["image"].tobytes())
        expected = image.resize(legacy["size"], Image.Resampling.LANCZOS)
        for width_ratio in (0.015, 0.08):
            for depth_ratio in (0.2, 0.8):
                with self.subTest(width=width_ratio, depth=depth_ratio):
                    item["torn_options"] = {
                        "width_ratio": width_ratio, "depth_ratio": depth_ratio}
                    normalized = collage.normalize_plan(self.save())
                    tile = collage.make_tile(normalized["photos"][0], image)
                    pad = max(2, round(item["width"] * width_ratio))
                    self.assertEqual(tile["image"].size,
                                     (expected.width + pad * 2, expected.height + pad * 2))
                    photo = tile["image"].crop(
                        (pad, pad, pad + expected.width, pad + expected.height))
                    self.assertEqual(photo.convert("RGB").tobytes(), expected.tobytes())
                    self.assertEqual(photo.getchannel("A").getextrema(), (255, 255))
                    self.assertEqual(tile["alpha"].getextrema(), (0, 255))
                    self.assertEqual(tile["image"].tobytes(),
                                     collage.make_tile(normalized["photos"][0], image)["image"].tobytes())
        item["torn_options"] = {"width_ratio": 0.08, "depth_ratio": 0.2}
        shallow = collage.make_tile(item, image)
        item["torn_options"]["depth_ratio"] = 0.8
        deep = collage.make_tile(item, image)
        self.assertNotEqual(shallow["alpha"].tobytes(), deep["alpha"].tobytes())

    def test_invalid_torn_options_rejected(self):
        item = self.plan["photos"][0]
        item["border"] = "torn"
        for options in (None, [], {}, {"unknown": 1}, {"width_ratio": True},
                        {"width_ratio": 0.014}, {"width_ratio": 0.081},
                        {"depth_ratio": 0.19}, {"depth_ratio": 0.81},
                        {"depth_ratio": "0.5"}):
            with self.subTest(options=options):
                item["torn_options"] = options
                self.rejects("INVALID_PLAN", lambda: collage.normalize_plan(self.save()))
        for border in ("none", "thin", "instant"):
            with self.subTest(border=border):
                item["border"] = border
                item["torn_options"] = {"width_ratio": 0.04}
                self.rejects("INVALID_PLAN", lambda: collage.normalize_plan(self.save()))

    def test_partial_torn_options_flow_and_geometry_checks(self):
        for index, item in enumerate(self.plan["photos"]):
            item["border"] = "torn"
            item["angle"] = [-3, 0, 2][index % 3]
            item["torn_options"] = ({"width_ratio": 0.03} if index % 2
                                    else {"depth_ratio": 0.75})
        result = self.preview("valid-edges")
        final = collage.render(result["work"], result["approval_token"])
        self.assertEqual(Path(final["final"]).read_bytes(),
                         (Path(result["work"]) / "candidate.png").read_bytes())
        self.plan["photos"][0]["angle"] = 0
        self.plan["photos"][0]["center"] = [118, 240]
        self.plan["photos"][0]["torn_options"] = {"width_ratio": 0.08}
        self.rejects("OUT_OF_BOUNDS", lambda: collage.compose(
            collage.normalize_plan(self.save())))
        self.plan["photos"][0]["center"] = [160, 240]
        self.plan["photos"][1]["center"] = [160, 240]
        self.rejects("OVERLAP_PROTECTED", lambda: collage.compose(
            collage.normalize_plan(self.save())))

    def test_unknown_paper_and_mark_modes_fail(self):
        self.plan["canvas"]["finish"] = "unknown"
        self.rejects("INVALID_PLAN", self.preview)
        self.plan["canvas"]["finish"] = "journal"
        self.plan["marks"] = [
            {"points": [[10, 10], [30, 30]], "color": "#303030", "width": 2, "kind": "unknown"}
        ]
        self.rejects("INVALID_PLAN", self.preview)

    def decoration(self, layer="over"):
        return {"id": "leaf-1", "points": [[42, 155], [83, 155], [83, 195], [42, 195]],
                "color": "#6b713c", "layer": layer,
                "shadow": {"offset": [36, 36], "blur": 20, "opacity": 60}}

    def test_kraft_age_and_seed_never_change_photo_pixels(self):
        clean, tiles, _ = collage.compose(collage.normalize_plan(self.save()))
        self.plan["canvas"].update(finish="kraft", paper="#a68051", texture=4)
        aged, _, _ = collage.compose(collage.normalize_plan(self.save()))
        repeat, _, _ = collage.compose(collage.normalize_plan(self.save()))
        self.assertEqual(aged.tobytes(), repeat.tobytes())
        for tile in tiles:
            pad = max(2, round(tile["size"][0] * 0.025))
            box = (tile["x"] + pad, tile["y"] + pad,
                   tile["x"] + pad + tile["size"][0], tile["y"] + pad + tile["size"][1])
            self.assertEqual(clean.crop(box).tobytes(), aged.crop(box).tobytes())
        backing = collage.handcraft.kraft_paper((240, 360), (166, 128, 81), 4, 7)
        self.assertLess(sum(backing.getpixel((0, 180))), sum(backing.getpixel((120, 180))))
        self.assertNotEqual(backing.tobytes(),
                            collage.handcraft.kraft_paper((240, 360), (166, 128, 81), 4, 8).tobytes())

    def test_under_elements_and_shadows_do_not_cover_photos(self):
        clean, tiles, _ = collage.compose(collage.normalize_plan(self.save()))
        self.plan["elements"] = [self.decoration("under")]
        changed, _, _ = collage.compose(collage.normalize_plan(self.save()))
        self.assertNotEqual(clean.tobytes(), changed.tobytes())
        tile = tiles[0]
        box = (tile["x"], tile["y"], tile["x"] + tile["image"].width,
               tile["y"] + tile["image"].height)
        self.assertEqual(clean.crop(box).tobytes(), changed.crop(box).tobytes())

    def test_over_element_requires_coverable_and_preserves_protected_pixels(self):
        self.plan["elements"] = [self.decoration()]
        self.rejects("OVERLAP_UNCONFIRMED", lambda: collage.compose(
            collage.normalize_plan(self.save())))
        self.plan["photos"][0]["coverable"] = [[0, 0, 0.18, 0.22]]
        marked, tiles, _ = collage.compose(collage.normalize_plan(self.save()))
        self.plan["elements"] = []
        clean, _, _ = collage.compose(collage.normalize_plan(self.save()))
        tile = tiles[0]
        actual = marked.crop((tile["x"], tile["y"], tile["x"] + tile["image"].width,
                              tile["y"] + tile["image"].height))
        expected = clean.crop((tile["x"], tile["y"], tile["x"] + tile["image"].width,
                               tile["y"] + tile["image"].height))
        diff = collage.ImageChops.difference(actual, expected).convert("L")
        self.assertIsNotNone(diff.getbbox())
        self.assertIsNone(collage.ImageChops.multiply(diff, tile["unsafe"]).getbbox())
        self.assertIsNone(collage.ImageChops.multiply(diff, tile["protected"]).getbbox())
        self.plan["elements"] = [self.decoration()]
        self.plan["elements"][0]["points"] = [[115, 201], [200, 201], [200, 275], [115, 275]]
        self.plan["photos"][0]["coverable"] = [[0, 0, 1, 1]]
        self.rejects("OVERLAP_PROTECTED", lambda: collage.compose(
            collage.normalize_plan(self.save())))

    def test_over_element_border_only_and_render_reproducibility(self):
        element = self.decoration()
        element["points"] = [[44, 160], [48, 160], [48, 169], [44, 169]]
        self.plan["elements"] = [element]
        self.plan["canvas"].update(finish="kraft", paper="#a68051")
        result = self.preview("layered")
        final = collage.render(result["work"], result["approval_token"])
        self.assertEqual(Path(final["final"]).read_bytes(),
                         (Path(result["work"]) / "candidate.png").read_bytes())

    def test_elements_validate_geometry_layer_shadow_and_count(self):
        cases = [
            {"layer": "unknown"}, {"points": [[0, 0], [1, 1], [2, 2]]},
            {"shadow": {"offset": [-1, 1], "blur": 1, "opacity": 20}},
            {"shadow": {"offset": [1, 1], "blur": 31, "opacity": 20}},
            {"shadow": {"offset": [1, 1], "blur": 2, "opacity": 101}},
            {"shadow": {"offset": [1, 1], "blur": 2, "opacity": True}},
        ]
        for changes in cases:
            with self.subTest(changes=changes):
                self.plan["elements"] = [dict(self.decoration(), **changes)]
                self.rejects("INVALID_PLAN", lambda: collage.normalize_plan(self.save()))
        self.plan["elements"] = [self.decoration()] * 17
        self.rejects("INVALID_PLAN", lambda: collage.normalize_plan(self.save()))
        self.plan["elements"] = [self.decoration(), self.decoration()]
        self.rejects("INVALID_PLAN", lambda: collage.normalize_plan(self.save()))
        self.plan["elements"] = [self.decoration()]
        self.plan["elements"][0]["points"][0] = [-1, 1]
        self.rejects("OUT_OF_BOUNDS", lambda: collage.normalize_plan(self.save()))

    def test_explicit_new_design_records_parent_and_restarts_correction_budget(self):
        first = self.preview("change0")
        second = self.preview("change1", first["work"])
        third = self.preview("change2", second["work"])
        changed = collage.preview(self.save(), self.base / "user-request",
                                  third["work"], "User explicitly requests torn borders")
        self.assertEqual(changed["revision"], 0)
        state = collage.load_json(Path(changed["work"]) / "session.json")
        self.assertEqual(state["previous_work"], third["work"])
        self.assertIn("torn borders", state["user_change_request"])
        self.rejects("INVALID_SESSION", lambda: collage.preview(
            self.save(), self.base / "no-parent", change_request="missing prior"))


if __name__ == "__main__":
    unittest.main()
