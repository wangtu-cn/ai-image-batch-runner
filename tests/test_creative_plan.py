"""Exercise the product brief and its handoff to the real batch runner, offline."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_cli_recovery import SCRIPTS, KEY, PNG, receipt
from test_gemini import JPEG, IMAGE, response
import batch_runner
import creative_plan
from provider_config import XINGTU_KEY, GEMINI_KEY


class CreativePlanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.folder = self.base / "我的方案 01"
        self.source = self.base / "商品 photo.jpg"
        self.source.write_bytes(JPEG)
        self.path = self.base / "brief.json"
        self.brief = json.loads((SCRIPTS.parent / "examples/creative/brief.json").read_text(encoding="utf-8"))

    def plan(self, *flags, ok=True):
        self.path.write_text(json.dumps(self.brief), encoding="utf-8")
        cmd = [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "creative_plan.py"),
               "--brief", str(self.path), "--reference", str(self.source), "--workspace", str(self.folder), *flags]
        env = {k: v for k, v in os.environ.items() if k in ("PATH", "SYSTEMROOT", "SystemRoot", "TEMP", "TMP")}
        env.update(HOME=str(self.base), USERPROFILE=str(self.base))
        proc = subprocess.run(cmd, cwd=self.base, env=env, capture_output=True)
        if not ok:
            self.assertNotEqual(proc.returncode, 0)
            return proc.stderr.decode()
        self.assertEqual(proc.returncode, 0, proc.stderr.decode())
        doc = json.loads(proc.stdout)
        self.assertEqual(doc["submitted"], 0)
        self.assertFalse((self.folder / "images").exists())
        return doc, json.loads(Path(doc["previews"]).read_text(encoding="utf-8"))

    def invoke(self, v, *, dry=False, code=0):
        args = v["preview_args"]
        if not dry:
            args = args[:args.index("--preview")] + ["--expect-plan", v["plan"]["plan_id"]]
        buf = io.StringIO()
        env = {XINGTU_KEY: KEY, GEMINI_KEY: KEY, "HOME": str(self.base), "USERPROFILE": str(self.base)}
        with patch.object(sys, "argv", args), patch.dict(os.environ, env), \
                redirect_stdout(buf), redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            batch_runner.run(edit=True)
        self.assertEqual(stopped.exception.code, code)
        if dry and not code:
            v["plan"] = json.loads(buf.getvalue())
        return v["plan"]

    def test_private_offline_proposal_and_preview_amounts(self):
        self.brief["goal"] = 'A & B <script>alert(1)</script>'
        doc, v = self.plan("--quality", "max", "--size", "2400x3456")
        self.assertEqual((doc["first"]["total"], doc["series"]["total"]), ("0.201", "1.005"))
        self.assertIn("41.1", doc["timing"])
        self.assertEqual(v["first"]["plan"]["new_submissions"], 1)
        self.assertEqual(v["series"]["plan"]["new_submissions"], 5)
        page = Path(doc["proposal"]).read_text(encoding="utf-8")
        self.assertNotIn("<script>", page)
        self.assertIn("&lt;script&gt;", page)
        self.assertEqual(page.count("<article>"), 5)
        self.assertIn(self.source.as_uri(), page)
        self.assertEqual((self.folder / "first.tsv").read_bytes(),
                         (self.folder / "series.tsv").read_bytes().splitlines(keepends=True)[0])
        for p in (self.folder / "prompts").glob("*.txt"):
            prompt = p.read_text(encoding="utf-8")
            self.assertIn(self.brief["identity"], prompt)
            self.assertIn(self.brief["style"], prompt)
            self.assertNotIn(self.brief["goal"], prompt)
            self.assertNotIn(self.brief["unknowns"], prompt)
        self.assertEqual(self.source.read_bytes(), JPEG)

    def test_async_first_then_only_remaining(self):
        doc, v = self.plan()
        with patch("urllib.request.urlopen", side_effect=lambda *a, **k: receipt("succeeded")), \
                patch("image_delivery.open_download", side_effect=lambda *a, **k: io.BytesIO(PNG)) as download:
            self.invoke(v["first"])
            self.invoke(v["series"], code=1)  # original five-row approval is now stale
            self.assertEqual(download.call_count, 1)
            plan = self.invoke(v["series"], dry=True)
            self.assertEqual((plan["skipped"], plan["new_submissions"]), (1, 4))
            self.assertEqual(plan["cost"]["estimated_total_usd"], "0.804")
            self.invoke(v["series"])
            self.assertEqual(download.call_count, 5)
        self.assertEqual(len(list((self.folder / "images").glob("*.png"))), 5)
        for scope in ("first", "series"):
            self.assertTrue((self.folder / "images" / (scope + "-results.json")).is_file())

    def test_nano_first_and_unresolved_protection(self):
        self.brief.update(model=creative_plan.NANO, reason="按要求用 4K")
        doc, v = self.plan("--size", "4K", "--aspect-ratio", "2:3")
        self.assertEqual(doc["series"]["unit"], "余额单位")
        self.assertEqual(doc["series"]["total"], "6.25")
        self.assertNotIn("--async", v["first"]["preview_args"])
        with patch("urllib.request.urlopen", side_effect=TimeoutError) as post:
            self.invoke(v["first"], code=1)
            self.invoke(v["series"], dry=True, code=1)
            self.invoke(v["series"], code=1)
            post.assert_called_once()

    def test_nano_one_shot_user_price(self):
        self.brief.update(model=creative_plan.NANO, reason="单张试稿", shots=self.brief["shots"][:1])
        doc, v = self.plan("--unit-price-usd", "0.33")
        self.assertEqual(doc["first"]["estimated_total_usd"], "0.33")
        self.assertEqual(doc["first"], doc["series"])
        with patch("urllib.request.urlopen", return_value=response(IMAGE)) as post:
            self.invoke(v["first"])
            self.assertEqual(self.invoke(v["series"], dry=True)["new_submissions"], 0)
            post.assert_called_once()

    def test_unknown_spec_no_quote_or_time(self):
        doc, _ = self.plan("--size", "1536x2048", "--quality", "high")
        self.assertIsNone(doc["series"]["estimated_total_usd"])
        self.assertIn("没有同规格", doc["timing"])

    def test_changed_reference_is_not_submitted_or_overwritten(self):
        _, v = self.plan()
        self.source.write_bytes((SCRIPTS.parent / "examples/gallery/previews/03-orbit.jpg").read_bytes())
        with patch("urllib.request.urlopen") as post:
            self.invoke(v["first"], code=1)
            post.assert_not_called()
        before = (self.folder / "first.tsv").read_bytes()
        self.assertIn("Existing workspace", self.plan(ok=False))
        self.assertEqual(before, (self.folder / "first.tsv").read_bytes())

    def test_fail_before_output_for_invalid_brief_or_image(self):
        secret = "sk-" + "x" * 36
        self.brief["style"] = secret
        self.assertNotIn(secret, self.plan(ok=False))
        self.brief["style"] = "morning"
        self.brief["shots"].append(self.brief["shots"][0])
        self.plan(ok=False)
        self.brief["shots"].pop()
        self.plan("--aspect-ratio", "2:3", ok=False)
        self.plan("--unit-price-usd", "-1", ok=False)
        self.source.write_bytes(b"invalid")
        self.plan(ok=False)
        self.assertFalse(self.folder.exists())
