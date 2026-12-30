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
import runner_info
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
            batch_runner.run(edit=Path(args[0]).name == "run_image_edit_batch.py")
        self.assertEqual(stopped.exception.code, code)
        if dry and not code:
            v["plan"] = json.loads(buf.getvalue())
        return v["plan"]

    def preserve(self):
        self.brief.update(cutout=[[[5, 0], [860, 100], [910, 950], [5, 950]]],
                          shots=self.brief["shots"][:3])
        for i, shot in enumerate(self.brief["shots"]):
            shot.update(layout=[50, 70, 60], visual=f"海边空石台 {i}")

    def test_preserve_keeps_original_local_and_skips_paid_background(self):
        self.preserve()
        doc, v = self.plan("--preserve", "--quality", "max", "--size", "2400x3456")
        self.assertEqual(doc["operation"], "generate")
        self.assertIn("文生图", doc["series"]["note"])
        self.assertEqual(doc["series"]["total"], "0.603")
        self.assertIn("占宽", doc["framing"])
        self.assertNotIn("TIDRA", Path(doc["studio"]).read_text(encoding="utf-8"))
        self.assertFalse((self.folder / "backgrounds").exists())
        for row in (self.folder / "series.tsv").read_text().splitlines():
            prompt, output = row.split("\t")
            self.assertTrue(output.endswith(".png"))
            self.assertNotIn("TIDRA", (self.folder / prompt).read_text(encoding="utf-8"))
        sent = []
        def submit(req, **kwargs):
            self.assertIn("/generations", req.full_url)
            sent.append(json.loads(req.data))
            return receipt("succeeded")
        with patch("urllib.request.urlopen", side_effect=submit), \
                patch("image_delivery.open_download", side_effect=lambda *a, **k: io.BytesIO(PNG)):
            self.invoke(v["first"])
            self.invoke(v["series"], code=1)
            self.assertEqual(len(sent), 1)
            after = self.invoke(v["series"], dry=True)
            self.assertEqual((after["skipped"], after["new_submissions"]), (1, 2))
            self.invoke(v["series"])
            self.assertEqual(self.invoke(v["series"], dry=True)["new_submissions"], 0)
        self.assertEqual(len(sent), 3)
        for body in sent:
            self.assertFalse("image" in body or "image[]" in body)
            self.assertNotIn("TIDRA", body["prompt"])
            self.assertNotIn(self.source.name, body["prompt"])

    def test_preserve_rejects_unsupported_composite_size_before_planning(self):
        self.preserve()
        self.assertIn("too large", self.plan("--preserve", "--size", "9000x9000", ok=False))
        self.brief["model"] = creative_plan.NANO
        self.assertIn("4K", self.plan("--preserve", "--size", "8K", ok=False))
        self.assertFalse(self.folder.exists())

    def test_local_blend_is_opt_in_and_never_changes_background_prompts(self):
        self.plan("--blend", ok=False)
        self.preserve()
        for box in ([0, 2, 5, 0], [1, 1, 1, 4], [1, 2, 3, 1001], ["1", 2, 3, 4], [False, 2, 3, 4]):
            self.brief["protect"] = [box]
            self.plan("--preserve", "--blend", ok=False)
        self.brief["protect"] = [[50, 150, 500, 700]] * 33
        self.plan("--preserve", "--blend", ok=False)
        self.brief["protect"] = [[120, 150, 450, 700]]
        doc, plans = self.plan("--preserve", "--blend")
        config = plans["placement"]
        self.assertTrue(config["blend"])
        self.assertEqual(config["protect"], self.brief["protect"])
        self.assertIn("已设 1 个原色保护区", Path(doc["proposal"]).read_text(encoding="utf-8"))
        self.assertNotIn("/*FUSION*/", Path(doc["studio"]).read_text(encoding="utf-8"))
        self.folder = self.base / "original"
        del self.brief["protect"]
        _, old = self.plan("--preserve")
        self.assertFalse(old["placement"]["blend"])
        for scope in ("first", "series"):
            self.assertEqual(plans[scope]["plan"]["items"], old[scope]["plan"]["items"])
            self.assertEqual(plans[scope]["estimate"], old[scope]["estimate"])

    def test_garment_routing_never_silently_switches_to_edits(self):
        self.preserve()
        self.brief["product"] = "格纹连衣裙"
        for mode in ("auto", "tabletop", "model", "bogus"):
            self.brief["presentation"] = mode
            self.plan("--preserve", ok=False)
            self.assertFalse(self.folder.exists())
        for mode, keyword in (("flatlay", "俯拍"), ("hanging", "挂拍")):
            self.folder = self.base / mode
            self.brief["presentation"] = mode
            for i, shot in enumerate(self.brief["shots"]):
                shot["visual"] = f"{keyword}浅色空景 {i}"
            self.plan("--preserve", "--blend", ok=False)
            self.assertFalse(self.folder.exists())
            doc, plans = self.plan("--preserve")
            self.assertEqual(doc["operation"], "generate")
            self.assertEqual(plans["placement"]["presentation"], mode)
            text = (self.folder / "prompts/01.txt").read_text(encoding="utf-8")
            self.assertIn(keyword, text)
            self.assertNotIn("放置基线", text)
            self.assertNotIn("格纹", text)
            self.assertNotIn(str(self.source), (self.folder / "series.tsv").read_text(encoding="utf-8"))

    def test_category_and_scene_conflicts(self):
        self.preserve()
        for name in ("格纹裙", "牛仔裤", "西装"):
            self.brief["product"] = name
            self.assertIn("服装", self.plan("--preserve", ok=False))
        self.brief.update(product="A001", category="garment")
        self.assertIn("服装", self.plan("--preserve", ok=False))
        self.brief.update(presentation="flatlay")
        self.assertIn("重写 visual", self.plan("--preserve", ok=False))
        self.assertFalse(self.folder.exists())
        self.brief.update(category="auto", product="dress shoes", presentation="auto")
        doc, _ = self.plan("--preserve")
        self.assertEqual(doc["presentation"], "tabletop")

    def test_animated_webp_rejected_only_for_local_placement(self):
        from image_validation import valid_webp
        self.preserve()
        self.brief.update(cutout="alpha")
        self.source = self.base / "animated.webp"
        body = b"WEBPANMF" + (24).to_bytes(4, "little") + bytes(24)
        data = b"RIFF" + len(body).to_bytes(4, "little") + body
        self.assertTrue(valid_webp(data))
        self.source.write_bytes(data)
        self.assertIn("静态", self.plan("--preserve", ok=False))
        self.assertFalse(self.folder.exists())

    def test_model_is_an_explicit_reference_edit_preview_only(self):
        self.brief.update(product="shirt", presentation="model")
        doc, plans = self.plan()
        self.assertEqual(doc["operation"], "edit")
        self.assertEqual(plans["series"]["plan"]["submitted"], 0)
        self.assertIn("模特展示", (self.folder / "prompts/01.txt").read_text(encoding="utf-8"))
        self.assertIn("确认提交后才会将参考图", Path(doc["proposal"]).read_text(encoding="utf-8"))

    def test_preserve_nano_and_alpha(self):
        self.preserve()
        self.source = self.source.with_suffix(".png")
        self.source.write_bytes(PNG)
        self.brief.update(cutout="alpha", model=creative_plan.NANO)
        self.brief["shots"][1]["layout"][2] = 30
        doc, v = self.plan("--preserve", "--size", "4K", "--aspect-ratio", "2:3")
        self.assertEqual(doc["framing"], "")
        self.assertEqual(doc["series"]["total"], "3.75")
        self.assertEqual(v["placement"]["size"], [2, 3])
        self.assertEqual(v["placement"]["ext"], "jpg")
        self.assertEqual(v["first"]["plan"]["operation"], "generate")
        self.assertNotIn("--async", v["first"]["preview_args"])
        with patch("urllib.request.urlopen", return_value=response(IMAGE)) as post:
            self.invoke(v["first"])
            self.assertNotIn(b"inline", post.call_args.args[0].data.lower())

    def test_never_fall_back_to_reference_upload(self):
        self.plan("--preserve", ok=False)
        self.preserve()
        self.plan(ok=False)
        for layout in ([5, 50, 30], [50, 0, 20], [50, 80, 0], [True, 1, 1], [1, 2], [50, 80, float("nan")]):
            self.brief["shots"][0]["layout"] = layout
            self.plan("--preserve", ok=False)
        self.brief["shots"][0]["layout"] = [50, 50, 50]
        for mask in ("alpha", [], [[[1, 1]]], [[[1, 1], [2, 2], [3, 3]]], [[[1, 1], [2, 4], [1001, 1]]]):
            self.brief["cutout"] = mask
            self.plan("--preserve", ok=False)
        self.assertFalse(self.folder.exists())

    def test_other_installs_never_executes_local_code(self):
        (self.base / ".git").mkdir()
        other = self.base / ".agents/skills/ai-image-batch-runner"
        other.mkdir(parents=True)
        (other / "SKILL.md").write_text("demo")
        (other / "package.json").write_text('{"version":"1.2.0"}')
        with patch.object(Path, "home", return_value=self.base), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(runner_info.other_installs(self.base / "subdir"),
                             [{"directory": str(other), "declared_version": "1.2.0"}])
            (other / "package.json").write_text("bad")
            self.assertIsNone(runner_info.other_installs(self.base)[0]["declared_version"])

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

    def test_brand_is_only_required_in_shots_showing_the_label(self):
        _, previews = self.plan()
        self.assertEqual(previews["series"]["plan"]["count"], 5)
        prompts = [(self.folder / f"prompts/{n:02d}.txt").read_text(encoding="utf-8") for n in range(1, 6)]
        for index, prompt in enumerate(prompts):
            for detail in ("TIDRA", "03"):
                self.assertEqual(detail in prompt, index != 1)
            self.assertNotIn(self.brief["shots"][index]["check"], prompt)
        self.assertIn("金环", prompts[1])
        self.assertNotIn("厚底", prompts[1])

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
