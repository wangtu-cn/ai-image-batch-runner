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
        self.brief.write_bytes((EXAMPLES / "commerce/dress.json").read_bytes())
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
                        "--expect-image", shot["sha256"])

    def methods(self):
        return [c.args[0].get_method() for c in self.api.call_args_list]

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
                               "--expect-image", trial["current"][0]["sha256"], code=1)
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
                 "--expect-image", trial["current"][0]["sha256"], code=1)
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
        record["shots"]["C1"][0]["review"]["decision"] = "approve"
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
