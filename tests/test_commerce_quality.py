"""Framing calculations, including the fallback for standard-library installations."""
import unittest
from unittest.mock import patch

from test_cli_recovery import SCRIPTS, PNG
import commerce_quality as quality


class FramingTests(unittest.TestCase):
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
