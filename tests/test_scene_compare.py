"""The scene guide can only write manifests and run the offline previews."""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_delivery import SCRIPTS
import scene_compare as scenes


class SceneTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name).resolve() / "计划 test"
        self.catalog = json.loads(scenes.CATALOG.read_text(encoding="utf-8"))

    def test_browse_without_writing_or_running_jobs(self):
        for flags in ([], ["--scene", "poster"]):
            doc = json.loads(subprocess.check_output([sys.executable, "-B", SCRIPTS / "scene_compare.py",
                                                      *flags], cwd=self.folder.parent))
            self.assertEqual(doc["submitted"], 0)
            self.assertEqual(len(doc["scenes"]), 1 if flags else 8)
            self.assertFalse(list(self.folder.parent.iterdir()))

    def test_all_bundled_pairs_use_same_inputs_and_do_not_submit(self):
        self.assertEqual(len(self.catalog), 8)
        self.assertEqual(sum("reference" in c for c in self.catalog.values()), 3)
        for name, scene in self.catalog.items():
            with self.subTest(name=name):
                self.assertEqual(len(scene["checks"]), 4)
                a, b = scenes.prepare(name, scene, self.folder)
                self.assertEqual(a["plan"]["model"], "gpt-image-2.6-sunburst")
                self.assertEqual(b["plan"]["model"], "gemini-nano-banana-3")
                self.assertEqual(a["plan"]["quality"], "max")
                self.assertEqual(a["plan"]["size"], "3456x2400" if name == "atlas" else "2400x3456")
                self.assertEqual(b["plan"]["aspect_ratio"], "3:2" if name == "atlas" else "2:3")
                self.assertEqual(b["plan"]["size"], "4K")
                for variant in (a, b):
                    self.assertEqual(variant["preview_args"][-1], "--preview")
                    plan = variant["plan"]
                    self.assertEqual(plan["operation"], "edit" if "reference" in scene else "generate")
                    self.assertEqual((plan["submitted"], plan["new_submissions"]), (0, 1))
                    self.assertIsNone(plan["cost"]["estimated_total_usd"])
                files = sorted((self.folder / name).iterdir())
                self.assertEqual([f.name for f in files], ["nano.tsv", "sunburst.tsv"])
                rows = [f.read_text(encoding="utf-8").strip().split("\t") for f in files]
                self.assertEqual(rows[0][:-1], rows[1][:-1])
                self.assertEqual([r[-1] for r in rows], [name + ".jpg", name + ".png"])

    def test_no_overwrite_and_no_fallback(self):
        name = "poster"
        scene = self.catalog[name]
        first = scenes.prepare(name, scene, self.folder)
        self.assertEqual(first, scenes.prepare(name, scene, self.folder))
        manifest = self.folder / name / "sunburst.tsv"
        manifest.write_bytes(b"custom")
        with self.assertRaises(ValueError):
            scenes.prepare(name, scene, self.folder)
        self.assertEqual(manifest.read_bytes(), b"custom")
        with self.assertRaises(ValueError):
            scenes.prepare(name, scene, SCRIPTS)

    def test_second_manifest_conflict_preserves_both_destinations(self):
        folder = self.folder / "ad"
        folder.mkdir(parents=True)
        (folder / "nano.tsv").write_bytes(b"private")
        with self.assertRaises(ValueError):
            scenes.prepare("ad", self.catalog["ad"], self.folder)
        self.assertFalse((folder / "sunburst.tsv").exists())
        self.assertEqual((folder / "nano.tsv").read_bytes(), b"private")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "POSIX named pipes")
    def test_reject_non_regular_files_before_reading(self):
        folder = self.folder / "ad"
        folder.mkdir(parents=True)
        os.mkfifo(folder / "sunburst.tsv")
        with patch.object(Path, "read_bytes", side_effect=AssertionError("opened pipe")), self.assertRaises(ValueError):
            scenes.prepare("ad", self.catalog["ad"], self.folder)

    def test_never_follow_a_manifest_link_or_submit_on_errors(self):
        dest = self.folder / "ad"
        dest.mkdir(parents=True)
        private = self.folder / "private"
        private.write_bytes(b"keep")
        try:
            (dest / "sunburst.tsv").symlink_to(private)
        except OSError:
            self.skipTest("Cannot create symlink on this system")
        with patch.object(subprocess, "run") as process, self.assertRaises(ValueError):
            scenes.prepare("ad", self.catalog["ad"], self.folder)
        process.assert_not_called()
        self.assertEqual(private.read_bytes(), b"keep")

    def test_offline_observations_distinguish_specs_and_are_not_prices(self):
        for scene in self.catalog.values():
            sample = scene["sample"]
            self.assertEqual((sample["per_model"], sample["date"]), (1, "2026-12-25"))
            self.assertTrue(sample["advice"])
            self.assertEqual(sample["sunburst"]["quality"], "max")
            self.assertEqual(sample["nano"]["size"], "4K")
            for label in ("sunburst", "nano"):
                row = sample[label]
                self.assertNotIn("cost", row)
                self.assertGreater(row["elapsed_seconds"], 0)
                self.assertTrue(row["observation"])
                width, height = row["pixels"]
                self.assertEqual(width > height, bool(scene.get("landscape")))
