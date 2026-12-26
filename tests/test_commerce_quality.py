"""Framing calculations, including the fallback for standard-library installations."""
import unittest
from unittest.mock import patch

from test_cli_recovery import SCRIPTS, PNG
import commerce_quality as quality
import commerce_details as details


class FramingTests(unittest.TestCase):
    def test_shot_specific_capture_targets_and_repair(self):
        for view, limit in (("flatlay", 70), ("hanging", 78), ("model", 72)):
            margin = quality.target(view)
            prompt = quality.direction(view, margin)
            self.assertIn(f"不超过 {limit}%", prompt)
            self.assertIn(f"至少 {margin}%", prompt)
            repair = quality.direction(view, margin, dict(touching=["top"], short=["bottom"]))
            self.assertIn(f"不超过 {limit-8}%", repair)
            self.assertIn("上、下侧", repair)
            self.assertIn("不超过 20%", quality.direction(view, 40))

    def test_edges_are_independent_of_target(self):
        result = quality.summarize("model", 0, 200, 300, (21, 0, 180, 300))
        self.assertEqual(result["touching"], ["top", "bottom"])
        self.assertEqual(result["short"], [])
        self.assertEqual(result["status"], "warning")
        self.assertEqual(result["height_pct"], 100)

    def test_exact_threshold_and_small_subject(self):
        box = (10, 20, 90, 180)
        self.assertEqual(quality.summarize("flatlay", 10, 100, 200, box)["status"], "estimated")
        self.assertEqual(quality.summarize("flatlay", 29, 100, 100, (29, 29, 71, 71))["short"], [])
        low = quality.summarize("flatlay", 11, 100, 200, box)
        self.assertEqual(low["short"], ["left", "right", "top", "bottom"])
        self.assertEqual(low["width_pct"], 80)
        self.assertEqual(quality.summarize("hanging", 5, 100, 100, (40, 40, 60, 60))["status"], "warning")

    def test_optional_component_unavailable(self):
        with patch.object(quality, "Image", None):
            r = quality.measure(PNG, "flatlay", 10)
            self.assertIsNone(r["margins_pct"])
            self.assertEqual(r["status"], "manual")
            self.assertIn("Pillow", r["detail"])
            scene = quality.measure(PNG, "scene", None, {"layouts": [[45, 70, 45.25]]})
            self.assertEqual(scene["width_pct"], 45.25)
            self.assertIsNone(scene["margins_pct"])
            self.assertEqual(scene["method"], "placement")
            with self.assertRaisesRegex(ValueError, "Pillow"):
                quality.fit_layout(None, "alpha", (3, 4), "flatlay")
        with patch.object(details, "Image", None):
            self.assertIsNone(details.patches("unused", "unused", []))

    def test_defaults_and_invalid_input(self):
        self.assertEqual(quality.target("flatlay"), 10)
        self.assertEqual(quality.target("model"), 5)
        for invalid in (True, -1, 41, 1.5, "12"):
            with self.assertRaises(ValueError):
                quality.target("flatlay", invalid)
        with self.assertRaises(ValueError):
            quality.target("scene", 5)

    def test_unreadable_or_tiny(self):
        for data in (b"not an image", PNG):
            result = quality.measure(data, "hanging", 5)
            self.assertEqual(result["status"], "manual")
            self.assertIsNone(result["margins_pct"])


@unittest.skipUnless(hasattr(quality.Image, "Resampling"), "requires optional Pillow >=9.1")
class PixelTests(unittest.TestCase):
    def frame(self, bounds, color, bg="white"):
        image = quality.Image.new("RGB", (300, 400), bg)
        image.paste(color, bounds)
        return quality.estimate(image, "flatlay", 10)

    def test_cropped_repaired_and_model(self):
        self.assertEqual(self.frame((0, 40, 300, 320), "black")["touching"], ["left", "right"])
        self.assertEqual(self.frame((15, 60, 282, 340), "navy")["short"], ["left", "right"])
        self.assertEqual(self.frame((80, 0, 200, 400), "black")["touching"], ["top", "bottom"])
        self.assertEqual(self.frame((30, 40, 270, 360), "white", "black")["status"], "estimated")

    def test_empty_ambiguous_and_transparent(self):
        for box, color in [((0, 0, 300, 400), "white"), ((20, 20, 282, 380), "#eeeeee"),
                           ((0, 0, 100, 350), "black")]:
            self.assertEqual(self.frame(box, color)["status"], "manual")
        self.assertEqual(quality.estimate(quality.Image.new("RGBA", (90, 90)), "model", 5)["status"], "manual")

    def test_pale_edges_with_dark_print(self):
        image = quality.Image.new("RGB", (300, 400), "white")
        image.paste("#eeeeee", (0, 60, 300, 340))
        image.paste("black", (60, 80, 240, 320))
        result = quality.estimate(image, "flatlay", 10)
        self.assertEqual(result["status"], "manual")
        self.assertIsNone(result["margins_pct"])

    def test_single_pixel_noise(self):
        image = quality.Image.new("RGB", (300, 400), "white")
        image.paste("blue", (60, 40, 240, 360))
        image.putpixel((0, 80), (0, 0, 0))
        self.assertEqual(quality.estimate(image, "flatlay", 10)["margins_pct"]["left"], 20)

    def test_local_change_not_a_match_or_an_ocr_verdict(self):
        before = quality.Image.new("RGBA", (64, 64), "white")
        before.paste("black", (32, 16, 48, 32))
        after = before.copy()
        after.paste("white", (32, 16, 48, 32))
        self.assertEqual(details.spot(before, after), {"status":"focus", "cell":[2, 1]})
        self.assertEqual(details.spot(before, before), {"status":"quiet"})
        self.assertEqual(details.spot(after, quality.Image.new("RGBA", after.size, "#eee")), {"status":"quiet"})
        self.assertIsNone(details.spot(None, after))
        before.paste((0, 0, 0, 0), (32, 16, 48, 32))
        self.assertEqual(details.spot(before, after), {"status":"quiet"})
        before.putalpha(0)
        self.assertIsNone(details.spot(before, after))

    def test_repeat_and_mark_changes_are_local_alerts_only(self):
        for kind in ("格纹", "纽扣", "字标", "领口"):
            a = quality.Image.new("RGBA", (64, 64), "ivory")
            b = a.copy()
            if kind == "格纹":
                for im, pitch in ((a, 12), (b, 16)):
                    for x in range(0, 64, pitch):
                        im.paste("navy", (x, 0, x+3, 64))
                        im.paste("navy", (0, x, 64, x+3))
            elif kind == "纽扣":
                for y in (2, 24, 46):
                    a.paste("navy", (28, y, 38, y+10))
                b = a.copy()
                b.paste("ivory", (28, 24, 38, 34))
            elif kind == "字标":
                a.paste("red", (16, 32, 32, 48))
                b.paste("blue", (16, 32, 32, 48))
            else:
                a.paste("navy", (16, 0, 48, 12))
                b.paste("navy", (16, 0, 48, 25))
            self.assertEqual(details.spot(a, b)["status"], "focus", kind)

    def raw(self, bounds, fmt="PNG"):
        im = quality.Image.new("RGB", (300, 400), "#eee8e0")
        im.paste("navy", bounds)
        raw = quality.io.BytesIO()
        im.save(raw, fmt)
        return raw.getvalue()

    def test_correct_entire_frame_preserve_dimensions_and_colors(self):
        for fmt in ("PNG", "JPEG"):
            with self.subTest(fmt=fmt):
                raw = self.raw((9, 60, 291, 340), fmt)
                check = quality.measure(raw, "flatlay", 10)
                self.assertEqual(quality.grade(check), "adjust")
                data, result = quality.reframe(raw, "flatlay", check)
                self.assertEqual(quality.grade(result), "ready")
                self.assertGreaterEqual(min(result["margins_pct"].values()), 10)
                with quality.Image.open(quality.io.BytesIO(data)) as out:
                    self.assertEqual(out.size, (300, 400))
                    self.assertEqual(out.format, "PNG")
                    with quality.Image.open(quality.io.BytesIO(raw)) as src:
                        self.assertEqual(out.getpixel((150, 200)), src.getpixel((150, 200)))
                with self.assertRaises(ValueError):
                    quality.reframe(data, "flatlay", result)

    def test_crop_and_ambiguous_not_correctable(self):
        for box, expected in [((0, 50, 300, 340), "redo"), ((60, 0, 220, 400), "redo"),
                              ((125, 120, 180, 220), "manual"), ((0, 0, 300, 400), "manual")]:
            raw = self.raw(box)
            check = quality.measure(raw, "flatlay", 10)
            self.assertEqual(quality.grade(check), expected)
            with self.assertRaises(ValueError):
                quality.reframe(raw, "flatlay", check)

    def test_fail_closed_when_second_measurement_unavailable(self):
        raw = self.raw((9, 60, 291, 340))
        check = quality.measure(raw, "flatlay", 10)
        with patch.object(quality, "measure", return_value=quality.manual("无法测量", 10)):
            with self.assertRaisesRegex(ValueError, "复测"):
                quality.reframe(raw, "flatlay", check)

    def test_pale_or_narrow_detail_at_edge_requires_inspection(self):
        for color, width, gap in [("#e1e1e1", 25, 10), ("navy", 2, 50)]:
            im = quality.Image.new("RGB", (300, 400), "white")
            im.paste("navy", (gap, 60, 300-gap, 340))
            im.paste(color, (0, 140, gap+5, 140+width))
            buf = quality.io.BytesIO()
            im.save(buf, "PNG")
            self.assertEqual(quality.grade(quality.measure(buf.getvalue(), "flatlay", 10)), "manual")
        small = quality.measure(self.raw((9, 150, 147, 255)), "flatlay", 10)
        self.assertEqual(quality.grade(small), "manual")

    def test_detached_decoration_is_not_the_garment(self):
        im = quality.Image.new("RGB", (300, 400), "white")
        im.paste("navy", (10, 60, 290, 340))
        for x in range(20, 280, 10):
            im.paste("red", (x, 5, x+5, 45))
        result = quality.estimate(im, "flatlay", 10)
        self.assertEqual(quality.grade(result), "manual")
