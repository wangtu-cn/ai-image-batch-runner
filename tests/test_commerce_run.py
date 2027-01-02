"""Drive the real commerce CLI and journals with fake orders only."""
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
import uuid
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from test_cli_recovery import KEY, OTHER_PNG, PNG, SCRIPTS, receipt, order
from test_gemini import IMAGE, response
from batch_state import digest, journal_path, locked
import batch_runner
import commerce_plan
import commerce_run

EXAMPLES = SCRIPTS.parent / "examples"


class CommerceRunTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.work = self.root / "商家 1"
        self.brief = self.root / "brief.json"
        brief = json.loads((EXAMPLES / "commerce/dress.json").read_text(encoding="utf-8"))
        brief["garment_gender"] = "female"
        self.brief.write_text(json.dumps(brief), encoding="utf-8")
        self.ref = self.root / "原片.webp"
        self.ref.write_bytes((EXAMPLES / "gallery/tartan-dress.webp").read_bytes())
        env = {key: os.environ[key] for key in ("PATH", "SystemRoot", "TEMP", "TMP") if key in os.environ}
        env.update(HOME=str(self.root), USERPROFILE=str(self.root),
                   XINGTU_IMAGE_API_KEY=KEY, XINGTU_GEMINI_IMAGE_API_KEY=KEY)
        def start(mock):
            self.addCleanup(mock.stop)
            return mock.start()
        start(patch.dict(os.environ, env, clear=True))
        for target in ("socket.getaddrinfo", "socket.socket.connect"):
            start(patch(target, side_effect=AssertionError("network disabled")))
        start(patch("time.sleep"))
        self.api = start(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected request")))
        self.download = start(patch("image_delivery.open_download", side_effect=AssertionError("unexpected download")))

    def cli(self, *args, code=0, plan=False):
        out, err = io.StringIO(), io.StringIO()
        argv = ["cmd", "--workspace", str(self.work), "--reference", str(self.ref), *map(str, args)]
        with redirect_stdout(out), redirect_stderr(err), patch.object(sys, "argv", argv):
            if plan:
                commerce_plan.main()
                return
            if code == 2:
                with self.assertRaises(SystemExit) as caught:
                    commerce_run.main()
                self.assertEqual(caught.exception.code, 2)
                return
            actual = commerce_run.main()
        self.assertEqual(actual, code, err.getvalue())
        self.assertNotIn(KEY, out.getvalue() + err.getvalue())
        return json.loads(out.getvalue())

    def plan(self, *args):
        self.cli("--brief", self.brief, "--marketing", "flatlay", "hanging", "model", *args, plan=True)

    def submit(self, report, *images, code=0, edit=True):
        if images:
            self.api.side_effect = [receipt("succeeded") for _ in images]
            self.download.side_effect = [io.BytesIO(img) for img in images]
        flags = ["--allow-upload"] if edit else []
        return self.cli("run", "--confirm-submit", "--expect-plan", report["next"]["plan_id"], *flags, code=code)

    def review(self, report, index=0, decision="approve"):
        shot = report["current"][index]
        return self.cli("review", shot["id"], decision, "--note", "腰结和两条飘带已核对",
                        "--expect-image", shot["sha256"], "--checks", *(["match"]*len(shot["checks"])))

    def methods(self):
        return [c.args[0].get_method() for c in self.api.call_args_list]

    def test_missing_features_uses_generic_checks_and_fails_closed(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1", "C2"), PNG)
        args = ("review", "C1", "approve", "--expect-image", digest(PNG), "--note", "核对商品")
        self.assertEqual(trial["check_names"], ["主体外形", "色彩与图案", "部件与位置", "边缘与完整性"])
        for checks in ([], ["na"]*4, ["diff", "unknown", "unknown", "unknown"], ["match"]*3+["unknown"]):
            self.cli(*args, *(["--checks"]+checks if checks else []), code=2)
        self.assertEqual(self.cli("preview")["next"]["submissions"], 0)
        self.cli(*args, "--checks", "diff", "unknown", "unknown", "unknown", "--sample-only")
        self.assertTrue(self.cli("pack", "--selected-only")["delivery"]["files"][0].endswith("-sample.png"))
        state = self.work / "execution/record.json"
        record = json.loads(state.read_bytes())
        del record["shots"]["C1"][0]["review"]["sample_only"]
        state.write_text(json.dumps(record))
        self.cli("pack", "--selected-only", code=2)
        self.assertEqual(self.methods(), ["POST"])

    def test_old_decisions_keep_order_but_known_mismatch_pauses(self):
        self.plan()
        path = self.work / "plan.json"
        original = json.loads(path.read_bytes())
        del original["review_version"]
        path.write_text(json.dumps(original))
        trial = self.submit(self.cli("prepare", "--select", "C1", "C2"), PNG)
        self.assertEqual(trial["check_names"], list(commerce_run.quality.FEATURES))
        self.review(trial)
        state = self.work / "execution/record.json"
        record = json.loads(state.read_bytes())
        old = record["shots"]["C1"][0]["review"]
        del old["checks"], old["review_version"]
        state.write_text(json.dumps(record))
        self.assertEqual(self.cli("preview")["next"]["selected"], ["C2"])
        old["checks"] = ["diff", "unknown", "na", "match"]
        state.write_text(json.dumps(record))
        blocked = self.cli("preview")
        self.assertTrue(blocked["current"][0]["legacy_recheck"])
        self.assertEqual(blocked["next"]["submissions"], 0)
        self.assertIsNone(self.cli("pack", "--selected-only", code=1)["delivery"])
        self.cli("review", "C1", "approve", "--note", "只作示意", "--expect-image", digest(PNG),
                 "--checks", *old["checks"], "--sample-only")
        self.assertEqual(json.loads(state.read_bytes())["shots"]["C1"][0]["before_legacy_recheck"], old)
        self.assertEqual(self.methods(), ["POST"])

    def test_structured_lower_hanging_prompt(self):
        self.brief.write_text(json.dumps(dict(product="下装", sku="商品A", identity="侧边袋", category="garment",
                                              channel="商品图", garment_part="lower", hanging_support="waist_clips",
                                              garment_gender="male")))
        self.plan()
        shots = self.cli("prepare", "--select", "C2", "C1", "C3")["current"]
        self.assertIn("裤夹", shots[0]["prompt"])
        for shot in shots:
            self.assertNotRegex(shot["prompt"], "肩部|肩线|领口|下摆")
        self.assertNotIn("裤夹", shots[1]["prompt"]+shots[2]["prompt"])
        self.api.assert_not_called()

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_cross_category_layout_and_prompt_isolation(self):
        # No merchant-approved photo or specification was supplied.
        samples = [("beauty", "滴管精华瓶", "印刷标签"), ("food", "混合茶礼盒", "纸盒排列"),
                   ("accessory", "手提包", "镂空提手"), ("digital", "机械键盘", "按键位置"),
                   ("home", "转椅", "椅背开孔")]
        img = commerce_run.quality.Image.new("RGBA", (900, 1000))
        img.paste((40, 40, 40, 255), (100, 100, 800, 750))
        img.paste((20, 20, 20, 10), (100, 750, 800, 950))
        self.ref = self.root / "sample.png"
        img.save(self.ref)
        comp = self.root / "layout.json"
        comp.write_text(json.dumps(dict(cutout="alpha", layout="auto", protect=[],
                                        background="光线柔和的浅色空景")))
        for cat, name, feature in samples:
            with self.subTest(category=cat):
                self.work = self.root / cat
                self.brief.write_text(json.dumps(dict(product=name, category=cat, identity=feature,
                    features=[dict(name="特征", keep=feature)], sku="LOCAL-SKU", channel="商城")))
                self.cli("--brief", self.brief, "--marketing", "scene", "--no-upload",
                         "--quality", "max", "--size", "2400x3456", plan=True)
                plan = json.loads((self.work/"plan.json").read_bytes())
                self.assertEqual(plan["ready"], 0)
                self.assertEqual(plan["uploads"], 0)
                result = self.cli("prepare", "--select", "C1", "--composition", comp)
                shot = result["current"][0]
                self.assertEqual(shot["state"], "layout")
                self.assertEqual(result["next"]["photo_uploads"], 0)
                self.assertIsNone(result["next"]["plan_id"])
                self.assertEqual(result["check_names"], ["特征"])
                for item in (name, feature, "LOCAL-SKU", "格纹", "肩部", "下摆"):
                    self.assertNotIn(item, shot["prompt"])
                self.assertIn("1.50 倍", "".join(result["layout_advice"]))
                self.assertIn("实体底边", "".join(result["layout_advice"]))
                self.assertEqual(self.cli("preview")["layout_advice"], result["layout_advice"])
        self.api.assert_not_called()

    def test_local_contact_candidate_requires_new_approval(self):
        self.brief.write_text(json.dumps(dict(product="手提包", category="accessory", sku="A001",
                                              identity="正面锁扣", channel="商城")))
        self.cli("--brief", self.brief, "--marketing", "scene", "--no-upload", plan=True)
        comp = self.root / "layout.json"
        comp.write_text(json.dumps(dict(cutout="alpha", layout=[50,80,55], protect=[], background="海边空桌")))
        first = self.cli("prepare", "--select", "C1", "--composition", comp)
        folder = Path(first["current"][0]["workspace"])
        proof = dict(reference=digest(self.ref.read_bytes()), preview=digest((folder/"previews.json").read_bytes()))
        (folder/"layout-check.json").write_text(json.dumps(proof))
        shot = self.submit(self.cli("preview"), PNG, edit=False)["current"][0]
        bg = json.loads(journal_path(Path(shot["background"])).read_bytes())
        proof.update(order=bg["order"], background=digest(PNG), image=digest(OTHER_PNG))
        (folder/"product-01.png").write_bytes(OTHER_PNG)
        (folder/"product-01.json").write_text(json.dumps(proof))
        pending = self.cli("preview")
        self.assertIn("尚未检查落点", pending["current"][0]["contact_note"])
        self.assertIn("尚未检查落点", (self.work/"execution/review.html").read_text())
        args = ["contact", "C1", "--expect-image"]
        self.cli(*args, "wrong", code=2)
        from subprocess import CompletedProcess
        # Mock only the local browser. Pixel preservation is exercised by studio.cjs.
        candidate = (EXAMPLES / "gallery/orange.png").read_bytes()
        def analyze(command, **kwargs):
            self.assertEqual(command[-2:], ["--contact", "1"])
            (folder/"contact-01.png").write_bytes(candidate)
            return CompletedProcess(command, 0, json.dumps(dict(edge=78, contact=74, baseline=80,
                                    uncertain=False, proposed=90, sha256=digest(candidate))).encode())
        with patch("commerce_run.subprocess.run", side_effect=analyze) as local:
            first = self.cli(*args, digest(OTHER_PNG))
            self.assertEqual(self.cli(*args, digest(OTHER_PNG))["current"], first["current"])
            self.assertEqual(local.call_count, 1)
        self.assertEqual(first["next"]["submissions"], 0)
        self.assertEqual(first["current"][0]["state"], "review")
        choice = ("review", "C1", "approve", "--note", "核对落点", "--checks", *["match"]*4, "--expect-image")
        self.cli(*choice, digest(OTHER_PNG), code=2)
        self.cli(*choice, digest(OTHER_PNG), "--corrected", code=2)
        done = self.cli(*choice, digest(candidate), "--corrected")
        self.assertEqual(done["delivery"]["files"], ["01-C1-scene-v1-contact.png"])
        with zipfile.ZipFile(done["delivery"]["path"]) as z:
            self.assertEqual(z.read(z.namelist()[0]), candidate)
        self.assertEqual((folder/"product-01.png").read_bytes(), OTHER_PNG)
        (folder/"contact-01.png").write_bytes(OTHER_PNG)
        self.cli("pack", code=2)
        self.assertEqual(self.methods(), ["POST"])

    def test_trial_before_remaining_and_no_replay(self):
        self.plan("--size", "2400x3456", "--quality", "max")
        with patch("batch_runner.provider_credentials", side_effect=AssertionError("read key")):
            first = self.cli("prepare", "--select", "C2", "C1", "C3")
            self.assertEqual(first, self.cli("preview"))
        self.assertEqual(first["next"]["selected"], ["C2"])
        self.assertEqual(first["next"]["estimate"]["total"], "0.201")
        self.cli("prepare", "--select", "C2", code=2)
        self.cli("run", "--expect-plan", first["next"]["plan_id"], "--allow-upload", code=2)
        self.submit(first, edit=False, code=2)
        self.api.assert_not_called()
        trial = self.submit(first, PNG)
        self.assertEqual(trial["next"]["phase"], "hold")
        self.assertEqual(trial["next"]["submissions"], 0)
        self.submit(first, code=2)
        self.cli("review", "C2", "approve", "--note", "看过", "--expect-image", "stale", code=2)
        rest = self.review(trial)
        self.assertEqual(rest["next"]["selected"], ["C1", "C3"])
        self.assertEqual(rest["next"]["photo_uploads"], 2)
        self.assertEqual(rest["next"]["estimate"]["total"], "0.402")
        self.submit(first, code=2)
        gallery = self.submit(rest, OTHER_PNG, OTHER_PNG)
        self.assertEqual([s["state"] for s in gallery["current"]], ["approve", "review", "review"])
        self.submit(rest, code=2)
        self.review(gallery, 1)
        last = gallery["current"][2]
        self.cli("review", "C3", "approve", "--note", "重复", "--expect-image", last["sha256"], code=2)
        self.assertEqual(self.methods(), ["POST"] * 3)
        self.assertEqual(len({order(c.args[0]) for c in self.api.call_args_list}), 3)

    def test_reject_repair_and_keep_history(self):
        self.plan()
        original = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        rejected = self.review(original, decision="reject")
        self.assertEqual(rejected["next"]["phase"], "hold")
        repair = ["repair", "C1", "--expect-image", original["current"][0]["sha256"], "--instruction"]
        self.cli(*repair, "https://example.com", code=2)
        fix = self.cli(*repair, "保留两条垂下的腰带")
        self.assertEqual(fix["next"]["phase"], "repair")
        self.assertIn("保留两条垂下的腰带", fix["current"][0]["prompt"])
        self.assertEqual(fix["next"]["submissions"], 1)
        self.cli(*repair, "再来一次", code=2)
        result = self.review(self.submit(fix, OTHER_PNG))
        self.assertEqual(result["next"]["phase"], "done")
        self.assertEqual(result["current"][0]["revision"], 2)
        self.assertEqual(Path(original["current"][0]["image"]).read_bytes(), PNG)
        self.assertIn("已退回", Path(result["review"]).read_text(encoding="utf-8"))
        self.assertEqual(self.methods(), ["POST", "POST"])

    def test_interrupted_remaining_then_lookup(self):
        self.plan()
        ready = self.review(self.submit(self.cli("prepare", "--select", "C1", "C2", "C3"), PNG))
        self.api.side_effect = [TimeoutError()]
        stop = self.submit(ready, code=1)
        self.assertEqual([s["state"] for s in stop["current"]], ["approve", "recover", "new"])
        self.submit(ready, code=2)
        self.api.side_effect = [receipt("succeeded")]
        self.download.side_effect = [io.BytesIO(OTHER_PNG)]
        recovered = self.cli("recover", "C2")
        self.assertEqual(recovered["next"]["phase"], "hold")
        self.assertEqual(self.review(recovered, 1)["next"]["selected"], ["C3"])
        self.assertEqual(self.methods(), ["POST", "POST", "GET"])

    def test_missing_history_cannot_hide_repeated_rejection(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        self.review(trial, decision="reject")
        original = trial["current"][0]
        fix = self.cli("repair", "C1", "--expect-image", original["sha256"], "--instruction", "保留腰带")
        self.submit(fix, PNG)
        cmd = ["review", "C1", "approve", "--expect-image", original["sha256"], "--note", "待核对"]
        self.cli(*cmd, code=2)
        Path(original["image"]).unlink()
        self.cli(*cmd, code=2)
        self.assertEqual(self.methods(), ["POST", "POST"])

    def test_second_shot_repair_excludes_approved_trial(self):
        self.plan("--unit-price-usd", "0.37")
        trial = self.submit(self.cli("prepare", "--select", "C3", "C2"), PNG)
        remaining = self.review(trial)
        original = self.submit(remaining, OTHER_PNG)
        self.review(original, 1, "reject")
        fix = self.cli("repair", "C2", "--expect-image", original["current"][1]["sha256"],
                       "--instruction", "保留肩宽和腰带")
        self.assertEqual(fix["next"]["selected"], ["C2"])
        self.assertEqual(fix["next"]["estimate"]["estimated_total_usd"], "0.37")
        result = self.submit(fix, (EXAMPLES / "gallery/orange.png").read_bytes())
        complete = self.review(result, 1)
        self.assertEqual(complete["next"]["phase"], "done")
        with zipfile.ZipFile(complete["delivery"]["path"]) as archive:
            self.assertEqual(archive.namelist(), ["01-C3-model-v1.png", "02-C2-hanging-v2.png"])
            self.assertEqual(archive.read(archive.namelist()[0]), PNG)
            self.assertEqual(archive.read(archive.namelist()[1]), (EXAMPLES / "gallery/orange.png").read_bytes())
        self.assertEqual(result["current"][0], remaining["current"][0])
        self.assertEqual(self.methods(), ["POST"] * 3)

    @unittest.skipIf(os.name == "nt", "Windows symlinks require extra privileges")
    def test_nested_symlink_rejected(self):
        self.plan()
        first = self.cli("prepare", "--select", "C1")
        folder = Path(first["current"][0]["workspace"])
        (folder / "images").symlink_to(self.root, target_is_directory=True)
        self.submit(first, code=2)
        self.api.assert_not_called()

    def test_nano_success(self):
        self.plan("--model", "gemini-nano-banana-3", "--size", "4K", "--aspect-ratio", "2:3")
        self.api.side_effect = [response(IMAGE)]
        first = self.cli("prepare", "--select", "C3")
        self.assertEqual(first["next"]["estimate"]["total"], "1.25")
        result = self.review(self.submit(first))
        self.assertEqual(result["next"]["phase"], "done")
        self.assertEqual(result["delivery"]["files"], ["01-C3-model-v1.jpg"])
        self.assertEqual(self.methods(), ["POST"])

    def test_nano_unknown_no_resubmit(self):
        self.plan("--model", "gemini-nano-banana-3")
        self.api.side_effect = [TimeoutError()]
        first = self.cli("prepare", "--select", "C1")
        self.assertEqual(self.submit(first, code=1)["current"][0]["state"], "recover")
        self.cli("recover", "C1", code=2)
        self.submit(first, code=2)
        self.assertEqual(self.methods(), ["POST"])

    def test_selection_scope_and_inputs(self):
        self.plan()
        for ids in (["M1"], ["C4"], ["C1", "C1"]):
            self.cli("prepare", "--select", *ids, code=2)
        with locked(self.work / ".commerce"):
            self.cli("prepare", "--select", "C1", code=2)
        first = self.cli("prepare", "--select", "C1")
        folder = Path(first["current"][0]["workspace"])
        for path in (folder / "first.tsv", folder / "prompts/01.txt", self.ref, self.work / "plan.json"):
            before = path.read_bytes()
            if path.name == "plan.json":
                path.write_bytes(json.dumps(dict(json.loads(before), no_upload=True)).encode())
            else:
                path.write_bytes(before + b" ")
            self.submit(first, code=2)
            path.write_bytes(before)
        self.api.assert_not_called()

    def test_local_only(self):
        self.plan("--local-only")
        self.cli("prepare", "--select", "C1", code=2)
        self.api.assert_not_called()

    def test_no_upload(self):
        self.plan("--no-upload")
        self.cli("prepare", "--select", "C1", code=2)
        self.api.assert_not_called()

    def test_lost_receipt_or_changed_output(self):
        self.plan()
        first = self.cli("prepare", "--select", "C1")
        result = self.submit(first, PNG)
        image = Path(result["current"][0]["image"])
        image.write_bytes(OTHER_PNG)
        self.cli("preview", code=2)
        image.unlink()
        journal_path(image).unlink()
        self.cli("preview", code=2)
        self.submit(first, code=2)
        self.assertEqual(self.methods(), ["POST"])

    def test_other_order_and_rolled_back_receipt(self):
        self.plan()
        first = self.cli("prepare", "--select", "C1")
        result = self.submit(first, PNG)
        image = Path(result["current"][0]["image"])
        path = journal_path(image)
        original = json.loads(path.read_bytes())
        path.write_text(json.dumps(dict(original, order=str(uuid.uuid4()))))
        self.cli("preview", code=2)
        image.unlink()
        minimal = {k: original[k] for k in ("version", "signature", "order", "mode", "started_at")}
        path.write_text(json.dumps(dict(minimal, phase="planned")))
        self.cli("preview", code=2)
        self.submit(first, code=2)
        self.assertEqual(self.methods(), ["POST"])

    def test_old_cli_cannot_submit_nested_manifest(self):
        self.plan()
        ready = self.cli("prepare", "--select", "C1", "C2")
        folder = Path(ready["current"][1]["workspace"])
        for manifest in ("first.tsv", "series.tsv"):
            args = batch_runner.parse_args(True, ["--manifest", str(folder / manifest),
                                                   "--out-dir", str(self.root / "outside")])
            with self.assertRaisesRegex(RuntimeError, "commerce_run"):
                batch_runner.execute(args)
        self.api.assert_not_called()

    def test_mid_batch_lost_trial_stops_before_last_post(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1", "C2", "C3"), PNG)
        rest = self.review(trial)
        def drop_trial(*args, **kwargs):
            Path(trial["current"][0]["image"]).unlink()
            return receipt("succeeded")
        self.api.side_effect = drop_trial
        self.download.side_effect = [io.BytesIO(OTHER_PNG)]
        self.submit(rest, code=2)
        self.assertEqual(self.methods(), ["POST", "POST"])
        self.assertEqual([s["state"] for s in self.cli("preview")["current"]], ["recover", "review", "new"])

    def test_interrupted_drafts(self):
        self.plan()
        with patch("creative_plan.prepare", side_effect=ValueError("invalid layout")):
            self.cli("prepare", "--select", "C1", code=2)
        first = self.cli("prepare", "--select", "C1")
        rejected = self.review(self.submit(first, PNG), decision="reject")
        args = ["repair", "C1", "--expect-image", rejected["current"][0]["sha256"], "--instruction", "保留腰带"]
        with patch("creative_plan.prepare", side_effect=OSError("interrupted")):
            self.cli(*args, code=2)
        self.assertEqual(self.cli(*args)["next"]["phase"], "repair")
        self.assertEqual(self.methods(), ["POST"])

    def test_custom_framing_and_repair(self):
        self.plan()
        for target in ("-1", "41", "1.5"):
            self.cli("prepare", "--select", "C1", "--min-margin", target, code=2)
        first = self.cli("prepare", "--select", "C1", "--min-margin", "12")
        self.assertIn("12%", first["current"][0]["prompt"])
        trial = self.submit(first, PNG)
        self.assertEqual(trial["current"][0]["framing"]["target_pct"], 12)
        self.assertIn("请人工核对构图", Path(trial["review"]).read_text(encoding="utf-8"))
        self.review(trial, decision="reject")
        repair = self.cli("repair", "C1", "--expect-image", trial["current"][0]["sha256"],
                          "--instruction", "扩大两侧留白", "--min-margin", "14")
        self.assertIn("14%", repair["current"][0]["prompt"])
        self.assertEqual(self.methods(), ["POST"])

    def test_partial_requires_explicit_choice(self):
        self.plan()
        first = self.cli("prepare", "--select", "C2", "C1")
        self.assertIsNone(self.cli("pack", "--selected-only", code=1)["delivery"])
        rest = self.review(self.submit(first, PNG))
        self.assertIsNone(rest["delivery"])
        self.assertIsNone(self.cli("pack", code=1)["delivery"])
        self.assertFalse(list(self.work.rglob("*.zip")))
        part = self.cli("pack", "--selected-only")
        self.assertIsNone(part["next"]["plan_id"])
        after = self.cli("preview")
        self.assertEqual(after["next"], rest["next"])
        self.assertEqual(after["delivery"], part["delivery"])
        self.assertEqual(part["delivery"]["omitted"], ["C1"])
        self.assertEqual(part["delivery"]["files"], ["01-C2-hanging-v1.png"])
        self.assertEqual(self.methods(), ["POST"])

    def test_automatic_export_no_clobber_and_local_rebuild(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        with patch("batch_runner.provider_credentials", side_effect=AssertionError("read key")):
            done = self.review(trial)
            pkg = done["delivery"]
            path = Path(pkg["path"])
            self.assertEqual(digest(path.read_bytes()), pkg["sha256"])
            self.assertEqual(self.cli("preview")["delivery"], pkg)
            self.assertEqual(self.cli("pack")["delivery"], pkg)
            self.assertIn(path.name, Path(done["review"]).read_text(encoding="utf-8"))
            path.write_bytes(b"other file")
            broken = self.cli("pack", code=1)
            self.assertIsNone(broken["delivery"])
            self.assertTrue(broken["delivery_error"])
            self.assertEqual(path.read_bytes(), b"other file")
            path.unlink()
            self.assertIsNone(self.cli("preview")["delivery"])
            self.assertFalse(path.exists())
            self.assertEqual(self.cli("pack")["delivery"], pkg)
        self.assertEqual(self.methods(), ["POST"])

    def test_failed_delivery_preserves_approval(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C3"), PNG)
        with patch("commerce_delivery.write_atomic", side_effect=OSError("disk full")):
            failure = self.cli("review", "C3", "approve", "--note", "只作穿搭示意",
                               "--expect-image", trial["current"][0]["sha256"], "--checks", *["match"]*4, code=1)
        self.assertEqual(failure["current"][0]["state"], "approve")
        self.assertTrue(failure["delivery_error"])
        self.assertEqual(failure["next"]["submissions"], 0)
        self.assertIsNotNone(self.cli("pack")["delivery"])
        self.assertEqual(self.methods(), ["POST"])

    @unittest.skipIf(os.name == "nt", "Windows symlinks require extra privileges")
    def test_delivery_symlink_cannot_write_outside(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        (self.work / "execution/delivery").symlink_to(self.root, target_is_directory=True)
        self.cli("review", "C1", "approve", "--note", "选用",
                 "--expect-image", trial["current"][0]["sha256"], "--checks", *["match"]*4, code=1)
        self.assertFalse(list(self.root.glob("*.zip")))
        self.assertEqual(self.methods(), ["POST"])

    def test_original_echo_never_delivered(self):
        self.ref = self.root / "original.png"
        self.ref.write_bytes(PNG)
        self.plan()
        result = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        self.cli("review", "C1", "approve", "--expect-image", digest(PNG), "--note", "原样回传", code=2)
        self.assertEqual(self.review(result, decision="reject")["current"][0]["state"], "reject")
        # A pre-upgrade approval of identical bytes still cannot be exported.
        path = self.work / "execution/record.json"
        record = json.loads(path.read_bytes())
        record["shots"]["C1"][0]["review"].update(decision="approve", checks=["match"]*4)
        path.write_text(json.dumps(record))
        self.assertIsNone(self.cli("pack", code=1)["delivery"])
        self.assertFalse(list(self.work.rglob("*.zip")))

    def test_partial_does_not_need_unsubmitted_input_path(self):
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1", "C2"), PNG)
        self.review(trial)
        self.ref = self.ref.rename(self.root / "moved.webp")
        result = self.cli("pack", "--selected-only")
        self.assertEqual(result["delivery"]["files"], ["01-C1-flatlay-v1.png"])
        self.assertIsNone(result["next"]["plan_id"])
        self.assertEqual(self.methods(), ["POST"])

    def test_background_only(self):
        self.ref = EXAMPLES / "gallery/harbor.jpg"
        self.brief.write_text(json.dumps(dict(product="胶片相机", category="digital", sku="示例",
                                              identity="35mm", channel="商城")), encoding="utf-8")
        self.cli("--brief", self.brief, "--marketing", "scene", "--no-upload", plan=True)
        comp = self.root / "layout.json"
        comp.write_text(json.dumps(dict(cutout=[[[5, 0], [860, 100], [910, 950], [5, 950]]],
                                        layout=[50, 75, 55], protect=[], background="海边木桌")), encoding="utf-8")
        self.cli("prepare", "--select", "C1", code=2)
        first = self.cli("prepare", "--select", "C1", "--composition", comp)
        self.assertEqual(first["current"][0]["state"], "layout")
        self.assertIsNone(first["next"]["plan_id"])
        folder = Path(first["current"][0]["workspace"])
        proof = dict(reference=digest(self.ref.read_bytes()), preview=digest((folder / "previews.json").read_bytes()))
        (folder / "layout-check.json").write_text(json.dumps(proof))
        first = self.cli("preview")
        self.assertEqual(first["next"]["photo_uploads"], 0)
        self.submit(first, code=2)
        result = self.submit(first, PNG, edit=False)
        shot = result["current"][0]
        self.assertEqual(shot["state"], "compose")
        (folder / "product-01.png").write_bytes(PNG)
        self.cli("preview", code=2)
        (folder / "product-01.png").write_bytes(OTHER_PNG)
        self.cli("preview", code=2)
        bg = json.loads(journal_path(Path(shot["background"])).read_bytes())
        proof.update(order=bg["order"], background=digest(PNG), image=digest(OTHER_PNG))
        (folder / "product-01.json").write_text(json.dumps(proof))
        done = self.review(self.cli("preview"))
        self.assertEqual(done["next"]["phase"], "done")
        self.assertEqual(done["current"][0]["framing"]["width_pct"], 55)
        with zipfile.ZipFile(done["delivery"]["path"]) as z:
            self.assertEqual(z.namelist(), ["01-C1-scene-v1.png"])
            self.assertEqual(z.read("01-C1-scene-v1.png"), OTHER_PNG)
        self.assertNotIn("image", shot)
        self.assertNotIn("35mm", shot["prompt"])
        self.assertIn("generations", self.api.call_args.args[0].full_url)
        self.assertNotIn(self.ref.read_bytes(), self.api.call_args.args[0].data)
        self.assertEqual(self.methods(), ["POST"])

    def tight(self, *selection):
        im = commerce_run.quality.Image.new("RGB", (300, 400), "white")
        im.paste("navy", (10, 30, 290, 370))
        out = io.BytesIO()
        im.save(out, "PNG")
        self.plan()
        return self.submit(self.cli("prepare", "--select", *selection), out.getvalue())

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_reframe_keeps_trial_gate_and_binds_choice(self):
        trial = self.tight("C1", "C2")
        s = trial["current"][0]
        self.assertEqual(s["grade"], "adjust")
        self.cli("reframe", "C1", "--expect-image", "stale", code=2)
        args = ("reframe", "C1", "--expect-image", s["sha256"])
        with patch("batch_runner.provider_credentials", side_effect=AssertionError("read key")):
            proposal = self.cli(*args)
            self.assertEqual(proposal, self.cli(*args))
        self.assertEqual(proposal["next"]["phase"], "hold")
        self.assertFalse(proposal["delivery"])
        c = proposal["current"][0]["candidate"]
        self.assertEqual(c["grade"], "ready")
        self.assertEqual(proposal["current"][0]["sha256"], s["sha256"])
        choose = ("review", "C1", "approve", "--corrected", "--note", "格纹有差异")
        self.cli(*choose, "--expect-image", c["sha256"], code=2)
        checks = ("--checks", "match", "diff", "na", "unknown")
        self.cli(*choose, *checks, "--expect-image", s["sha256"], code=2)
        self.cli(*choose, *checks, "--expect-image", c["sha256"], code=2)
        approved = self.cli(*choose, *checks, "--expect-image", c["sha256"], "--sample-only")
        self.assertEqual(approved["next"]["selected"], ["C2"])
        self.assertEqual(approved["current"][0]["original"]["sha256"], s["sha256"])
        self.assertEqual(approved["delivery_warnings"]["C1"], ["仅作示意", "色彩与图案 有差异", "边缘与完整性 待核实"])
        out = self.cli("pack", "--selected-only")
        with zipfile.ZipFile(out["delivery"]["path"]) as z:
            self.assertEqual(z.namelist(), ["01-C1-flatlay-v1-reframed-sample.png"])
            self.assertEqual(z.read(z.namelist()[0]), Path(c["image"]).read_bytes())
        self.assertEqual(digest(Path(s["image"]).read_bytes()), s["sha256"])
        Path(c["image"]).write_bytes(PNG)
        self.cli("pack", "--selected-only", code=2)
        self.cli("preview", code=2)
        self.assertEqual(self.methods(), ["POST"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_reframe_after_approval_preserves_previous_delivery(self):
        approved = self.review(self.tight("C1"))
        s = approved["current"][0]
        old = approved["delivery"]
        proposal = self.cli("reframe", "C1", "--expect-image", s["sha256"])
        self.assertEqual(proposal["delivery"], old)
        self.assertEqual(self.cli("pack")["delivery"], old)
        c = proposal["current"][0]["candidate"]
        self.cli("review", "C1", "approve", "--note", "未明确切换", "--expect-image", c["sha256"], code=2)
        done = self.cli("review", "C1", "approve", "--note", "采用校正版", "--expect-image", c["sha256"],
                        "--corrected", "--checks", "match", "match", "na", "match")
        self.assertEqual(done["delivery_warnings"], {})
        self.assertNotEqual(done["delivery"]["path"], old["path"])
        self.assertEqual(digest(Path(old["path"]).read_bytes()), old["sha256"])
        self.assertEqual(self.cli("pack")["delivery"], done["delivery"])
        record = json.loads((self.work/"execution/record.json").read_bytes())
        version = record["shots"]["C1"][0]
        self.assertEqual(version["original_review"]["sha256"], s["sha256"])
        self.assertEqual(version["review"]["sha256"], c["sha256"])
        self.assertEqual(self.methods(), ["POST"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_reframe_file_collision_and_original_selection(self):
        trial = self.tight("C1")
        shot = trial["current"][0]
        dest = Path(shot["workspace"])/"reframed.png"
        dest.write_bytes(PNG)
        self.cli("reframe", "C1", "--expect-image", shot["sha256"], code=2)
        self.assertEqual(dest.read_bytes(), PNG)
        dest.unlink()
        proposal = self.cli("reframe", "C1", "--expect-image", shot["sha256"])
        done = self.review(proposal)
        self.assertIn("C1", done["delivery_warnings"])
        with zipfile.ZipFile(done["delivery"]["path"]) as z:
            self.assertEqual(z.namelist(), ["01-C1-flatlay-v1.png"])
            self.assertEqual(z.read(z.namelist()[0]), Path(shot["image"]).read_bytes())

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_rejected_candidate_cannot_return_as_later_order(self):
        trial = self.tight("C1")
        sha = trial["current"][0]["sha256"]
        proposal = self.cli("reframe", "C1", "--expect-image", sha)
        file = Path(proposal["current"][0]["candidate"]["image"])
        raw = file.read_bytes()
        self.review(proposal, decision="reject")
        file.unlink()
        fix = self.cli("repair", "C1", "--expect-image", sha, "--instruction", "保留裙摆")
        self.submit(fix, raw)
        self.cli("review", "C1", "approve", "--note", "重复校正版", "--expect-image", digest(raw), code=2)
        self.assertEqual(self.methods(), ["POST", "POST"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_previous_findings_and_tampered_original_review(self):
        s = self.tight("C1")["current"][0]
        self.cli("review", "C1", "approve", "--note", "格纹不同", "--expect-image", s["sha256"],
                 "--checks", "match", "diff", "match", "match", "--sample-only")
        proposal = self.cli("reframe", "C1", "--expect-image", s["sha256"])
        sha = proposal["current"][0]["candidate"]["sha256"]
        done = self.cli("review", "C1", "approve", "--note", "采用校正版", "--expect-image", sha,
                        "--corrected", "--checks", "match", "match", "match", "match")
        self.assertIn("格纹不同", Path(done["review"]).read_text(encoding="utf-8"))
        self.assertIn("色彩与图案 原稿有差异，请复核", done["delivery_warnings"]["C1"])
        self.assertTrue(done["current"][0]["sample_only"])
        path = self.work/"execution/record.json"
        record = json.loads(path.read_bytes())
        record["shots"]["C1"][0]["original_review"]["sha256"] = "0"*64
        path.write_text(json.dumps(record))
        self.cli("pack", code=2)

    def with_features(self):
        info = json.loads(self.brief.read_bytes())
        info["features"] = [dict(name="前领", keep="仅有浅圆弧"), dict(name="结带", keep="右侧双尖尾")]
        self.brief.write_text(json.dumps(info))

    def test_per_sku_constraints_and_targeted_repair(self):
        self.with_features()
        self.plan()
        report = self.cli("prepare", "--select", "C1", "C2", "C3")
        self.assertNotIn("袖口", report["current"][0]["prompt"])
        for shot in report["current"]:
            self.assertIn("右侧双尖尾", shot["prompt"])
            self.assertIn("仅有浅圆弧", shot["prompt"])
        trial = self.submit(report, PNG)
        sha = trial["current"][0]["sha256"]
        self.cli("review", "C1", "reject", "--expect-image", sha, "--note", "商家私有意见",
                 "--checks", "diff", "match")
        next_order = self.cli("repair", "C1", "--expect-image", sha, "--instruction", "请参照原领口")
        prompt = next_order["current"][0]["prompt"]
        self.assertIn("纠正上次偏差 · 前领 · 仅有浅圆弧", prompt)
        self.assertIn("保持已确认特征 · 结带 · 右侧双尖尾", prompt)
        self.assertNotIn("商家私有意见", prompt)
        self.assertEqual(next_order["next"]["selected"], ["C1"])
        self.assertEqual(self.methods(), ["POST"])

        result = self.submit(next_order, OTHER_PNG)
        self.cli("review", "C1", "approve", "--note", "两处相符",
                 "--expect-image", result["current"][0]["sha256"], "--checks", "match", "match")
        self.assertEqual(self.cli("preview")["next"]["selected"], ["C2", "C3"])

    def test_cross_image_consistency_action_is_bound_to_current_shots(self):
        self.with_features()
        self.plan()
        draft = self.cli("prepare", "--select", "C1", "C2")
        done = self.submit(draft, PNG)
        self.review(done, 0)
        remaining = self.cli("preview")
        done = self.submit(remaining, OTHER_PNG)
        target = next(shot for shot in done["current"] if shot["id"] == "C2")
        self.cli("review", "C2", "approve", "--note", "第二张已核对",
                 "--expect-image", target["sha256"], "--checks", "match", "match")
        dimensions = ["match"] * 7
        self.cli("consistency", "--score", "5", "--dimensions", *dimensions,
                 "--features", "match", "match", "--decision", "approve", "--note", "低分不能选用", code=2)
        result = self.cli("consistency", "--score", "7", "--dimensions", *dimensions,
                          "--features", "match", "match", "--decision", "approve", "--note", "逐张及跨图均已核对")
        self.assertEqual(result["consistency"]["decision"], "approve")
        self.assertEqual(result["consistency"]["shots"][0]["sha256"], digest(PNG))
        self.assertIn("当前 7 分", (self.work / "execution/review.html").read_text(encoding="utf-8"))

    def test_approval_requires_complete_checks_or_explicit_sample(self):
        self.with_features()
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        approve = ("review", "C1", "approve", "--note", "仅作示意", "--expect-image", trial["current"][0]["sha256"])
        for checks in [(), ("match",), ("diff", "match"), ("match", "unknown"), ("na", "match")]:
            self.cli(*approve, *(("--checks", *checks) if checks else ()), code=2)
        self.cli(*approve, "--sample-only", "--checks", "na", "match", code=2)
        self.assertEqual(self.cli("preview")["next"]["phase"], "hold")
        result = self.cli(*approve, "--sample-only", "--checks", "diff", "unknown")
        self.assertIn("仅作示意", result["delivery_warnings"]["C1"])
        self.assertEqual(result["delivery"]["files"], ["01-C1-flatlay-v1-sample.png"])
        record = self.work / "execution/record.json"
        data = json.loads(record.read_bytes())
        del data["shots"]["C1"][0]["review"]["sample_only"]
        record.write_text(json.dumps(data))
        self.cli("pack", code=2)
        self.assertEqual(self.methods(), ["POST"])

    def test_regions_are_local_digest_bound_and_excluded_from_zip(self):
        self.with_features()
        self.plan()
        trial = self.submit(self.cli("prepare", "--select", "C1"), PNG)
        shot = trial["current"][0]
        box = [10, 30, 950, 760]
        row = dict(id="C1", sha256=shot["sha256"], boxes=[box, None])
        regions = dict(reference_sha256=trial["reference_sha256"], reference=[box, box], images=[row])
        path = self.root / "regions.json"
        record = self.work / "execution/record.json"
        old = record.read_bytes()
        for invalid in [dict(regions, reference_sha256="other"), dict(regions, images=[dict(row, id="C2")]),
                        dict(regions, images=[row, row]), dict(regions, images=[dict(row, sha256="other")]),
                        dict(regions, reference=[box]), dict(regions, reference=[[0,0,1001,45], box]),
                        dict(regions, reference=[[0,4,5,1], box]), dict(regions, reference=[[True,0,5,5], box])]:
            path.write_text(json.dumps(invalid))
            self.cli("preview", "--regions", path, code=2)
        self.assertFalse(list(self.work.rglob("areas-*.json")))
        path.write_text(json.dumps(regions))
        updated = self.cli("preview", "--regions", path)
        self.assertEqual(updated, trial)
        self.assertEqual(record.read_bytes(), old)
        html = Path(updated["review"]).read_text(encoding="utf-8")
        self.assertIn("[10, 30, 950, 760]", html)
        self.assertIn("右侧双尖尾", html)
        area, = self.work.rglob("areas-*.json")
        area.write_text("{}")
        self.cli("preview")
        self.assertIn("标注损坏", Path(updated["review"]).read_text(encoding="utf-8"))
        done = self.cli("review", "C1", "approve", "--expect-image", shot["sha256"], "--note", "已核对",
                        "--checks", "match", "match")
        with zipfile.ZipFile(done["delivery"]["path"]) as z:
            self.assertEqual(z.namelist(), ["01-C1-flatlay-v1.png"])
            self.assertEqual(z.read(z.namelist()[0]), PNG)
        self.assertEqual(self.methods(), ["POST"])

    def test_existing_garment_pose_is_background_only(self):
        self.with_features()
        self.cli("--brief", self.brief, "--keep-pose", "hanging", plan=True)
        comp = self.root / "composition.json"
        comp.write_text(json.dumps(dict(cutout="alpha", layout=[50, 86, 55], protect=[], background="浅米色竖直墙面")))
        draft = self.cli("prepare", "--composition", comp, "--select", "C1")
        s = draft["current"][0]
        self.assertEqual(s["state"], "layout")
        self.assertNotIn("右侧双尖尾", s["prompt"])
        folder = Path(s["workspace"])
        previews = (folder / "previews.json").read_bytes()
        self.assertEqual(json.loads(previews)["placement"]["presentation"], "hanging")
        proof = dict(reference=digest(self.ref.read_bytes()), preview=digest(previews))
        (folder / "layout-check.json").write_text(json.dumps(proof))
        trial = self.cli("preview")
        self.assertEqual(trial["next"]["photo_uploads"], 0)
        self.submit(trial, code=2)
        self.api.assert_not_called()
        result = self.submit(trial, PNG, edit=False)
        self.assertIn("generations", self.api.call_args.args[0].full_url)
        self.assertNotIn(self.ref.read_bytes(), self.api.call_args.args[0].data)
        self.assertEqual(result["current"][0]["state"], "compose")
        bg = json.loads(journal_path(Path(result["current"][0]["background"])).read_bytes())
        proof.update(order=bg["order"], background=digest(PNG), image=digest(OTHER_PNG))
        (folder / "product-01.png").write_bytes(OTHER_PNG)
        (folder / "product-01.json").write_text(json.dumps(proof))
        self.cli("review", "C1", "approve", "--expect-image", digest(OTHER_PNG), "--note", "核对合成",
                 "--checks", "match", "match")
        self.assertEqual(self.methods(), ["POST"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_original_display_silhouette_auto_fit_and_upload_boundary(self):
        self.with_features()
        self.brief.write_text(json.dumps(dict(json.loads(self.brief.read_bytes()), source_pose="display")))
        self.cli("--brief", self.brief, "--marketing", "scene", "--size", "2400x3456", plan=True)
        spec = self.root / "composition.json"
        cfg = dict(cutout="alpha", layout="auto", protect=[[350,300,650,400]], background="正面暖白无缝棚")
        spec.write_text(json.dumps(cfg))
        first = self.cli("prepare", "--composition", spec, "--select", "C1")
        shot = first["current"][0]
        self.assertEqual(shot["state"], "layout")
        self.assertEqual(first["next"]["photo_uploads"], 0)
        self.assertNotIn("右侧双尖尾", shot["prompt"])
        folder = Path(shot["workspace"])
        placement = json.loads((folder/"previews.json").read_bytes())["placement"]
        self.assertTrue(placement["check_protection"])
        self.assertEqual(placement["presentation"], "display")
        x, bottom, width = placement["layouts"][0]
        # The geometry ceiling still applies; the lower ceiling now protects sharpness.
        with commerce_run.quality.Image.open(self.ref) as im:
            l, _, r, _ = im.getchannel("A").getbbox()
        self.assertEqual((x, width), (50, round(150*(r-l)/2400, 3)))
        self.assertLessEqual(width, 80)
        self.assertIn("1.50 倍", "".join(first["layout_advice"]))
        self.assertLessEqual(bottom, 90)
        self.assertNotIn(str(self.ref), (folder/"first.tsv").read_text())
        self.assertEqual(self.cli("preview")["next"], first["next"])
        self.api.assert_not_called()

    def test_same_pose_cannot_be_replaced_with_uploading_plan(self):
        self.plan()
        f = self.work / "plan.json"
        doc = json.loads(f.read_bytes())
        doc["product"]["source_pose"] = "flatlay"
        f.write_text(json.dumps(doc))
        self.cli("prepare", "--select", "C1", code=2)
        self.assertFalse((self.work/"execution").exists())
        self.api.assert_not_called()

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_auto_fit_uses_silhouette_and_output_aspect_ratio(self):
        points = [[[400,50], [600,50], [600,950], [400,950]]]
        x, y, width = commerce_run.quality.fit_layout(self.ref, points, (2,3), "flatlay")
        self.assertEqual((x,y), (50,88))
        self.assertAlmostEqual(width*3, 76, delta=0.01)
        self.ref.write_bytes(PNG)
        with self.assertRaises(ValueError):
            commerce_run.quality.fit_layout(self.ref, "alpha", (2,3), "flatlay")

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_order_bound_crop_evidence_survives_missing_component(self):
        shot, args = self.cropped_model()
        path = self.work/"execution/record.json"
        record = json.loads(path.read_bytes())
        crop = record["shots"]["C3"][0]["crop_evidence"]
        self.assertEqual(crop["sha256"], shot["sha256"])
        with patch.object(commerce_run.quality, "Image", None):
            self.assertTrue(self.cli("preview")["current"][0]["prior_crop"])
            self.cli("review", "C3", "approve", *args, code=2)
        crop["order"] = str(uuid.uuid4())
        path.write_text(json.dumps(record))
        self.cli("preview", code=2)
        self.assertEqual(self.methods(), ["POST"])

    def cropped_model(self, manual=False):
        self.with_features()
        self.plan()
        img = commerce_run.quality.Image.new("RGB", (300,400), "white")
        img.paste("black", (90,0,210,398))
        buf = io.BytesIO()
        img.save(buf, "PNG")
        start = self.cli("prepare", "--select", "C3")
        prompt = start["current"][0]["prompt"]
        self.assertLess(prompt.index("全身远景"), prompt.index("以所附商品图"))
        with patch.object(commerce_run.quality, "Image", None if manual else commerce_run.quality.Image):
            shot = self.submit(start, buf.getvalue())["current"][0]
        args = ("--expect-image", shot["sha256"], "--note", "发顶截断", "--checks", "match", "match")
        if manual:
            self.assertEqual(shot["grade"], "manual")
            return shot, args
        self.assertEqual(shot["grade"], "redo")
        self.cli("review", "C3", "approve", *args, code=2)
        self.cli("reframe", "C3", "--expect-image", shot["sha256"], code=2)
        self.assertIsNone(self.cli("preview")["delivery"])
        return shot, args

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_cut_head_keeps_restriction_when_selected_as_sample(self):
        shot, args = self.cropped_model()
        # A pending pre-upgrade draft must get the guard on its first new decision.
        path = self.work/"execution/record.json"
        prior = json.loads(path.read_bytes())
        del prior["shots"]["C3"][0]["check_crop"]
        path.write_text(json.dumps(prior))
        selected = self.cli("review", "C3", "approve", *args, "--sample-only")
        self.assertEqual(selected["delivery"]["files"], ["01-C3-model-v1-sample.png"])
        record = json.loads(path.read_bytes())
        self.assertTrue(record["shots"]["C3"][0]["check_crop"])
        del record["shots"]["C3"][0]["review"]["sample_only"]
        path.write_text(json.dumps(record))
        self.cli("pack", code=2)
        del record["shots"]["C3"][0]["review"]["framing"]["touching"]
        path.write_text(json.dumps(record))
        self.cli("pack", code=2)
        self.assertEqual(self.methods(), ["POST"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_crop_found_on_another_machine_pauses_ordinary_export(self):
        shot, args = self.cropped_model(manual=True)
        with patch.object(commerce_run.quality, "Image", None):
            initial = self.cli("review", "C3", "approve", *args)
        self.assertTrue(initial["delivery"])
        blocked = self.cli("pack", code=1)
        self.assertIsNone(blocked["delivery"])
        self.assertTrue(blocked["current"][0]["crop_recheck"])
        self.assertEqual(blocked["current"][0]["state"], "review")
        self.assertEqual(blocked["next"]["phase"], "hold")
        with patch.object(commerce_run.quality, "Image", None):
            self.assertTrue(self.cli("preview")["current"][0]["crop_recheck"])
            self.cli("review", "C3", "approve", *args, code=2)
            new = self.cli("review", "C3", "approve", *args, "--sample-only")
        self.assertEqual(new["delivery"]["files"], ["01-C3-model-v1-sample.png"])
        stored = json.loads((self.work/"execution/record.json").read_bytes())
        self.assertEqual(stored["shots"]["C3"][0]["before_crop_recheck"]["framing"]["status"], "manual")
        self.assertEqual(self.methods(), ["POST"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_cut_head_requires_explicit_sample_or_repair(self):
        shot, args = self.cropped_model()
        with patch.object(commerce_run.quality, "Image", None):
            self.cli("review", "C3", "approve", *args, code=2)
            self.cli("review", "C3", "reject", *args)
        fix = self.cli("repair", "C3", "--expect-image", shot["sha256"], "--instruction", "请露出完整发顶")
        self.assertIn("不超过 64%", fix["current"][0]["prompt"])
        self.assertIn("上、下侧", fix["current"][0]["prompt"])
        self.assertNotIn("发顶截断", fix["current"][0]["prompt"])
        self.assertEqual(fix["next"]["phase"], "repair")
        self.assertEqual(self.methods(), ["POST"])

    def test_keep_pose_unverified_no_custom_features(self):
        self.cli("--brief", self.brief, "--keep-pose", "flatlay", plan=True)
        comp = self.root / "layout.json"
        settings = dict(cutout="alpha", layout=[50, 72, 55], protect=[], background="示例款 · 黑白格 的布面")
        comp.write_text(json.dumps(settings))
        args = ("prepare", "--select", "C1", "--composition", comp)
        self.cli(*args, code=2)
        settings["background"] = "浅灰布面"
        comp.write_text(json.dumps(settings))
        draft = self.cli(*args)
        folder = Path(draft["current"][0]["workspace"])
        proof = dict(reference=digest(self.ref.read_bytes()), preview=digest((folder / "previews.json").read_bytes()))
        (folder / "layout-check.json").write_text(json.dumps(proof))
        done = self.submit(self.cli("preview"), PNG, edit=False)
        bg = json.loads(journal_path(Path(done["current"][0]["background"])).read_bytes())
        proof.update(order=bg["order"], background=digest(PNG), image=digest(OTHER_PNG))
        (folder / "product-01.png").write_bytes(OTHER_PNG)
        (folder / "product-01.json").write_text(json.dumps(proof))
        args = ("C1", "approve", "--expect-image", digest(OTHER_PNG), "--note", "仅用于预览")
        self.cli("review", *args, code=2)
        self.cli("review", "--checks", "diff", "unknown", "match", "na", *args, code=2)
        self.cli("review", "--checks", "na", "na", "na", "na", *args, code=2)
        result = self.cli("review", "--checks", "diff", "unknown", "match", "na", *args, "--sample-only")
        self.assertEqual(result["delivery"]["files"], ["01-C1-scene-v1-sample.png"])
        self.assertIn("仅作示意", result["delivery_warnings"]["C1"])

    @unittest.skipUnless(hasattr(commerce_run.quality.Image, "Resampling"), "optional Pillow")
    def test_sample_restriction_survives_local_correction(self):
        self.with_features()
        trial = self.tight("C1")
        shot = trial["current"][0]
        self.cli("review", "C1", "approve", "--expect-image", shot["sha256"], "--note", "领口不同",
                 "--checks", "diff", "match", "--sample-only")
        proposal = self.cli("reframe", "C1", "--expect-image", shot["sha256"])
        candidate = proposal["current"][0]["candidate"]
        done = self.cli("review", "C1", "approve", "--corrected", "--expect-image", candidate["sha256"],
                        "--checks", "match", "match", "--note", "核对边距")
        self.assertTrue(done["current"][0]["sample_only"])
        self.assertIn("前领 原稿有差异，请复核", done["delivery_warnings"]["C1"])
        self.assertEqual(done["delivery"]["files"], ["01-C1-flatlay-v1-reframed-sample.png"])
