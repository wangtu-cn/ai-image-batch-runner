"""The prompt library only browses text cases and prepares offline previews."""
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
import hashlib
import io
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


class PromptLibraryTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "案例预览 test"

    def cli(self, *args, ok=True):
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        env.update(HOME=str(self.root), USERPROFILE=str(self.root))
        cmd = [sys.executable, "-B", "-X", "utf8", SCRIPTS / "scene_compare.py", *args]
        proc = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True)
        self.assertEqual(proc.returncode, 0 if ok else 2, proc.stderr.decode())
        if ok:
            doc = json.loads(proc.stdout)
            self.assertEqual(doc["submitted"], 0)
            return doc
        self.assertFalse(proc.stdout)
        self.assertNotIn(b"Traceback", proc.stderr)

    def test_read_only_browsing_and_filtering(self):
        doc = self.cli("--library")
        self.assertEqual(set(doc), {"submitted", "categories", "cases"})
        self.assertEqual(set(doc["categories"]), {"ad", "product", "food", "fashion", "poster", "atlas"})
        cases = doc["cases"]
        for category, meta in doc["categories"].items():
            self.assertTrue(meta["title"])
            expected = {slug: item for slug, item in cases.items() if item["category"] == category}
            self.assertTrue(expected)
            self.assertEqual(self.cli("--category", category),
                             dict(submitted=0, categories={category: meta}, cases=expected))
        slug = next(iter(cases))
        item = cases[slug]
        category = item["category"]
        self.assertEqual(self.cli("--case", slug),
                         dict(submitted=0, categories={category: doc["categories"][category]}, cases={slug: item}))
        self.assertFalse(list(self.root.iterdir()))

    def test_new_cases_match_categories_and_orientation(self):
        cases = scenes.browse_library()["cases"]
        expected = {"eclipse": "product", "fig": "food", "nocturne": "poster", "prism": "fashion",
                    "bass": "ad", "umbrella": "atlas", "tide-b": "product", "tea-b": "poster"}
        for slug, category in expected.items():
            with self.subTest(case=slug):
                item = cases[slug]
                self.assertEqual(item["category"], category)
                self.assertEqual(item.get("landscape", False), slug == "umbrella")
                self.assertEqual(item["prompt"], f"scenes/prompts/{slug}.txt")
                self.assertTrue(item["sources"])
                for source in item["sources"]:
                    self.assertTrue(source["label"] and source["idea"])
                    self.assertTrue(source["url"].startswith("https://github.com/"))

    def test_evidence_matches_prompt_and_only_tested_cases_have_results(self):
        hashes = set()
        for slug, item in scenes.browse_library()["cases"].items():
            with self.subTest(case=slug):
                evidence = item["evidence"]
                if evidence["status"] == "preview":
                    self.assertEqual(evidence, {"status": "preview"})
                    continue
                self.assertEqual(evidence["status"], "tested")
                self.assertEqual(date.fromisoformat(evidence["date"]).isoformat(), evidence["date"])
                self.assertEqual(evidence["per_model"], 1)
                self.assertTrue(evidence["takeaway"].strip())
                # Text mode normalizes CRLF to LF and preserves the final newline.
                prompt = (scenes.EXAMPLES / item["prompt"]).read_text(encoding="utf-8")
                self.assertEqual(hashlib.sha256(prompt.encode("utf-8")).hexdigest(), evidence["prompt_sha256"])
                for model in ("sunburst", "nano"):
                    result = evidence[model]
                    self.assertRegex(result["pixels"], r"^[1-9][0-9]* × [1-9][0-9]*$")
                    width, height = map(int, result["pixels"].split(" × "))
                    self.assertNotEqual(width, height)
                    self.assertEqual(width > height, item.get("landscape", False))
                    self.assertGreater(result["elapsed_seconds"], 0)
                    self.assertTrue(result["observation"].strip())
                    self.assertRegex(result["sha256"], r"^[0-9a-f]{64}$")
                    self.assertNotIn(result["sha256"], hashes)
                    hashes.add(result["sha256"])

    def test_six_december_26_text_pairs_retain_measured_deliveries(self):
        cases = scenes.browse_library()["cases"]
        for slug in ("prism", "eclipse", "nocturne", "umbrella", "fig", "bass"):
            with self.subTest(case=slug):
                evidence = cases[slug]["evidence"]
                self.assertEqual((evidence["status"], evidence["date"]), ("tested", "2026-12-26"))
                wide = slug == "umbrella"
                self.assertEqual(evidence["sunburst"]["pixels"], "3456 × 2400" if wide else "2400 × 3456")
                self.assertEqual(evidence["nano"]["pixels"], "4992 × 3328" if wide else "3328 × 4992")

    def test_original_text_samples_match_scene_guide(self):
        catalog = json.loads(scenes.CATALOG.read_text(encoding="utf-8"))
        cases = scenes.browse_library()["cases"]
        for slug, category in {"tide-a": "product", "tea-a": "poster", "coat": "fashion",
                               "harbor": "ad", "cocoa": "atlas"}.items():
            with self.subTest(case=slug):
                scene, item = catalog[category], cases[slug]
                self.assertEqual((item["category"], item["prompt"]), (category, scene["prompt"]))
                sample, evidence = scene["sample"], item["evidence"]
                self.assertEqual((evidence["status"], evidence["date"]), ("tested", sample["date"]))
                self.assertEqual(evidence["takeaway"], sample["advice"])
                for model in ("sunburst", "nano"):
                    self.assertEqual(evidence[model]["pixels"], " × ".join(map(str, sample[model]["pixels"])))
                    for key in ("elapsed_seconds", "observation"):
                        self.assertEqual(evidence[model][key], sample[model][key])

    def test_b_variants_match_december_26_original_deliveries(self):
        samples = {
            "tide-b": {
                "sunburst": (38.48, "3093ac4269f2c1b958d6adff599599b5d995036933ec545ce670603ad7ecacec"),
                "nano": (39.483, "7bb770c1cb2702f2ce34e8d2a5044af5adfbb0796dd3e6b43a02fc8a57a5d8d2"),
            },
            "tea-b": {
                "sunburst": (47.317, "1954e75ddfa5e34fb076648dd7f750660015a43c5125a145ae5117d67fa9c0eb"),
                "nano": (33.682, "7dafe93f274e0b2bcdd080498df77af7aa7634be8502327f21b0998e94205cae"),
            },
        }
        cases = scenes.browse_library()["cases"]
        for slug, expected in samples.items():
            evidence = cases[slug]["evidence"]
            self.assertEqual((evidence["status"], evidence["date"]), ("tested", "2026-12-26"))
            self.assertEqual(evidence["sunburst"]["pixels"], "2400 × 3456")
            self.assertEqual(evidence["nano"]["pixels"], "3328 × 4992")
            for model, row in expected.items():
                self.assertEqual((evidence[model]["elapsed_seconds"], evidence[model]["sha256"]), row)

    def test_every_case_previews_one_generation_per_model_without_uploads(self):
        for slug, item in self.cli("--library")["cases"].items():
            with self.subTest(case=slug):
                self.assertNotIn("reference", item)
                for field in ("title", "adapt", "checks"):
                    self.assertTrue(item[field])
                self.assertIsInstance(item["sources"], list)
                doc = self.cli("--case", slug, "--prepare", self.workspace)
                self.assertEqual(doc["cases"], {slug: item})
                self.assertEqual(doc["new_submissions"], 2)
                sun, nano = doc["variants"]
                wide = item.get("landscape", False)
                self.assertEqual(sun["plan"]["size"], "3456x2400" if wide else "2400x3456")
                self.assertEqual(sun["plan"]["quality"], "max")
                self.assertEqual(nano["plan"]["size"], "4K")
                self.assertEqual(nano["plan"]["aspect_ratio"], "3:2" if wide else "2:3")
                folder = self.workspace / slug
                self.assertEqual({p.name for p in folder.iterdir()}, {"sunburst.tsv", "nano.tsv"})
                for variant, model, ext in ((sun, "sunburst", "png"), (nano, "nano", "jpg")):
                    args, plan = variant["preview_args"], variant["plan"]
                    self.assertEqual(Path(args[0]), SCRIPTS / "run_image_batch.py")
                    self.assertEqual(args[-1], "--preview")
                    self.assertTrue(plan["preview"])
                    self.assertEqual((plan["operation"], plan["temporary_uploads"]), ("generate", 0))
                    self.assertEqual((plan["submitted"], plan["new_submissions"]), (0, 1))
                    self.assertIsNone(plan["cost"]["estimated_total_usd"])
                    row = (folder / (model + ".tsv")).read_text(encoding="utf-8")
                    self.assertEqual(row, f"{scenes.EXAMPLES / item['prompt']}\t{slug}.{ext}\n")

    def test_reject_ambiguous_or_unsupported_requests_before_writing(self):
        slug = next(iter(self.cli("--library")["cases"]))
        for args in ([], ["--library"], ["--category", "ad"], ["--category", "unknown"],
                     ["--case", "unknown-case"], ["--case", "../outside"], ["--case", ""],
                     ["--case", slug, "--case", slug], ["--case", slug, "--library"],
                     ["--case", slug, "--scene", "ad"], ["--case", slug, "--category", "ad"],
                     ["--case", slug, "--submit"], ["--case", slug, "--reference", "photo.jpg"]):
            with self.subTest(args=args):
                self.cli(*args, "--prepare", self.workspace, ok=False)
        self.assertFalse(list(self.root.iterdir()))

    def test_original_guide_does_not_need_the_library(self):
        catalog = json.loads(scenes.CATALOG.read_text(encoding="utf-8"))
        with patch.object(scenes, "LIBRARY", self.root / "missing.json"):
            for args, expected in (([], catalog), (["--scene", "relight"], {"relight": catalog["relight"]})):
                with patch.object(sys, "argv", ["scene_compare.py", *args]), redirect_stdout(io.StringIO()) as out:
                    scenes.main()
                self.assertEqual(json.loads(out.getvalue()), dict(submitted=0, scenes=expected))

    def test_corrupt_index_cannot_escape_the_workspace_or_generate_an_edit(self):
        source = json.loads(scenes.LIBRARY.read_text(encoding="utf-8"))
        case = next(iter(source["cases"].values()))
        path = self.root / "library.json"
        bad = [("bad-case", dict(case, **change)) for change in (
            {"reference": "gallery/previews/01-tide.jpg"}, {"prompt": "../outside.txt"},
            {"prompt": "scenes/../menu.txt"}, {"prompt": "gallery/previews/01-tide.jpg"},
            {"prompt": str(scenes.EXAMPLES / case["prompt"])}, {"category": "other"},
            {"landscape": "false"}, {"evidence": {"status": "approved"}})]
        bad.extend((slug, case) for slug in ("../outside", "ab/c", "a--b", "Bad", "中文", "a\n", "a\\b"))
        with patch.object(scenes, "LIBRARY", path), patch.object(subprocess, "run") as process:
            for slug, item in bad:
                path.write_text(json.dumps(dict(source, cases={slug: item})), encoding="utf-8")
                args = ["scene_compare.py", "--case", slug, "--prepare", str(self.workspace)]
                with self.subTest(slug=slug, item=item), patch.object(sys, "argv", args), \
                        redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
                    scenes.main()
                self.assertEqual(error.exception.code, 2)
            process.assert_not_called()
        self.assertFalse(self.workspace.exists())

    def test_invalid_or_symlinked_prompt_cannot_be_previewed(self):
        source = json.loads(scenes.LIBRARY.read_text(encoding="utf-8"))
        item = dict(next(iter(source["cases"].values())), prompt="scenes/temp.txt")
        path = self.root / "library.json"
        path.write_text(json.dumps(dict(source, cases={"bad-case": item})), encoding="utf-8")
        prompt = self.root / item["prompt"]
        prompt.parent.mkdir()
        with patch.object(scenes, "LIBRARY", path), patch.object(scenes, "EXAMPLES", self.root):
            for content in (b"  ", b"binary\0", b"\xff"):
                prompt.write_bytes(content)
                with self.assertRaises(ValueError):
                    scenes.browse_library(case="bad-case")
            prompt.unlink()
            try:
                prompt.symlink_to(path)
            except OSError:
                self.skipTest("Cannot create symlink on this system")
            with self.assertRaises(ValueError):
                scenes.browse_library(case="bad-case")
