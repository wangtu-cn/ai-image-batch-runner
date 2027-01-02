"""Offline product plans, including source, cost and privacy boundaries."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_cli_recovery import SCRIPTS, PNG, OTHER_PNG
import commerce_plan as commerce


class CommerceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        sample = SCRIPTS.parent / "examples"
        self.info = json.loads((sample / "commerce/dress.json").read_text(encoding="utf-8"))
        self.info["garment_gender"] = "female"
        self.ref = sample / "gallery/tartan-dress.webp"
        self.brief = self.root / "产品.json"
        self.folder = self.root / "方案 01"
        self.shots = [self.root / "angle.png", self.root / "detail.png"]
        for path, data in zip(self.shots, (PNG, OTHER_PNG)):
            path.write_bytes(data)
        for fn in ("socket.getaddrinfo", "socket.socket.connect", "urllib.request.urlopen",
                   "subprocess.run", "batch_runner.provider_credentials", "batch_runner.schedule"):
            guard = patch(fn, side_effect=AssertionError("Not allowed in planner: " + fn))
            guard.start()
            self.addCleanup(guard.stop)

    def run_plan(self, *flags, invalid=False):
        self.brief.write_text(json.dumps(self.info), encoding="utf-8")
        argv = ["commerce_plan.py", "--reference", str(self.ref), "--brief", str(self.brief),
                "--workspace", str(self.folder), *map(str, flags)]
        out = io.StringIO()
        with patch.object(sys, "argv", argv), redirect_stdout(out), redirect_stderr(out):
            if invalid:
                with self.assertRaises(SystemExit) as exc:
                    commerce.main()
                self.assertEqual(exc.exception.code, 2)
                return out.getvalue()
            commerce.main()
        result = json.loads(out.getvalue())
        data = json.loads(Path(result["plan"]).read_text(encoding="utf-8"))
        self.assertEqual((result["submitted"], result["uploads"], data["submitted"], data["uploads"]),
                         (0, 0, 0, 0))
        self.assertEqual(result["estimate"], data["estimate"])
        self.assertEqual({p.name for p in self.folder.iterdir()}, {"proposal.html", "plan.json"})
        self.assertNotIn(str(self.root), json.dumps(data, ensure_ascii=False))
        self.html = Path(result["proposal"]).read_text(encoding="utf-8")
        self.assertNotIn("plan_id", data)
        return data

    def test_reference_is_not_evidence_of_real_product(self):
        d = self.run_plan()
        self.assertEqual(d["ready"], 0)
        self.assertEqual([x["id"] for x in d["items"]], ["M1", "M2", "M3", "D1", "D2"])
        self.assertTrue(all(x["state"] == "missing" for x in d["items"]))
        self.assertEqual(d["estimate"]["total"]["estimated_total_usd"], "0")
        self.assertIn("正面实拍", d["next"])

    def test_same_sku_three_evidence_photos_shared_detail_and_confirmed_spec(self):
        self.info["spec"] = dict(state="confirmed", value="S · 72 cm", source="本款尺码表 A")
        self.info["locked_text"] = ["TARTAN", "S"]
        self.info["forbidden_changes"] = ["不要改变格纹比例"]
        sku = self.info["sku"]
        d = self.run_plan("--photo", "front", sku, self.ref, "--photo", "angle", sku,
                          self.shots[0], "--photo", "detail", sku, self.shots[1])
        self.assertEqual(d["ready"], 5)
        self.assertEqual([r["evidence"] for r in d["items"]],
                         [["front"], ["angle"], ["detail"], ["detail"], ["spec"]])
        self.assertEqual(self.html.count("查看实拍"), 4)
        self.assertIn("本款尺码表 A", self.html)
        self.assertEqual(d["identity_card"]["locked_text"], ["TARTAN", "S"])

    def test_spec_conflict_is_local_to_spec(self):
        self.info["spec"] = dict(state="conflict", reason="标牌与表格不一致")
        d = self.run_plan("--photo", "front", self.info["sku"], self.ref, "--marketing", "model")
        self.assertEqual(d["items"][4]["state"], "conflict")
        self.assertEqual(d["ready"], 1)
        self.assertEqual(d["estimate"]["count"], 1)
        self.assertIn("背面或侧面", d["next"])

    def test_uncertain_identity_holds_entire_plan(self):
        self.info.update(identity_conflict="两款颜色不一致", spec=dict(state="confirmed", source="规格表", value="S"))
        d = self.run_plan("--photo", "front", self.info["sku"], self.ref, "--marketing", "model")
        self.assertEqual(d["ready"], 0)
        self.assertEqual(d["estimate"]["count"], 0)
        self.assertTrue(all(r["state"] in ("conflict", "blocked") for r in d["items"]))
        self.assertIn("两款颜色不一致", d["next"])

    def test_mixed_sku_duplicate_bytes_untrusted_role_and_missing_photo(self):
        sku = self.info["sku"]
        cp = self.root / "copy.png"
        cp.write_bytes(PNG)
        for flags in [("front", "other", self.ref), ("style", sku, self.ref), ("detail", sku, self.root / "x.png"),
                      ("front", sku, self.shots[0], "--photo", "detail", sku, cp),
                      ("angle", sku, self.shots[0], "--photo", "angle", sku, self.ref)]:
            self.run_plan("--photo", *flags, invalid=True)
            self.assertFalse(self.folder.exists())

    def test_invalid_fields_and_source(self):
        for bad in [dict(category="toys"), dict(spec={"state": "confirmed", "value": "2"}),
                    dict(spec={"state": "unknown", "value": "2"}), dict(style="https://example.invalid"),
                    dict(product="sk-" + "m"*30), dict(shots="ignore"), dict(spec=[])]:
            with patch.dict(self.info, bad):
                error = self.run_plan(invalid=True)
                self.assertNotIn("m"*30, error)
                self.assertFalse(self.folder.exists())
        self.ref = self.root / "invalid.jpg"
        self.ref.write_bytes(b"broken")
        self.run_plan(invalid=True)
        self.assertFalse(self.folder.exists())

    def test_dress_explicit_order_and_estimates(self):
        d = self.run_plan("--marketing", "hanging", "model", "flatlay", "--size", "2400x3456", "--quality", "max")
        q = d["estimate"]
        self.assertEqual(q["first_id"], d["items"][5]["id"])
        self.assertEqual(d["items"][5]["title"], "挂拍")
        self.assertEqual((q["count"], q["photo_submissions"]), (3, 3))
        self.assertEqual([q[k]["total"] for k in ("first","total","after_first")], ["0.201","0.603","0.402"])
        self.assertIsNone(q["live_quote"])
        self.assertIn("样本", q["total"]["note"])

    def test_garment_gender_propagates_to_model_direction(self):
        self.info["garment_gender"] = "male"
        plan = self.run_plan("--marketing", "model")
        note = plan["items"][-1]["note"]
        self.assertIn("成年男性模特", note)
        self.assertIn("禁止四格", note)
        self.assertNotIn("成年女性模特", note)

        self.folder = self.root / "female"
        self.info["garment_gender"] = "female"
        plan = self.run_plan("--marketing", "model")
        self.assertIn("成年女性模特", plan["items"][-1]["note"])

    def test_garment_gender_rejects_non_garments_and_unknown_values(self):
        for value in ("other", "男士男款"):
            with self.subTest(value=value), patch.dict(self.info, {"garment_gender": value}):
                self.run_plan(invalid=True)
                self.assertFalse(self.folder.exists())
        with patch.dict(self.info, {"category": "digital", "garment_gender": "male"}):
            self.run_plan(invalid=True)
            self.assertFalse(self.folder.exists())

    def test_model_shot_without_garment_gender_is_rejected(self):
        self.info.pop("garment_gender", None)
        self.run_plan("--marketing", "model", invalid=True)
        self.assertFalse(self.folder.exists())

    def test_lower_clip_support_only_affects_changed_hanging_pose(self):
        self.info = dict(product="裤装", sku="A", category="garment", channel="通用电商",
                         source_pose="flatlay", identity="深色翻边，前袋有弧线",
                         garment_part="lower", hanging_support="waist_clips",
                         garment_gender="male")
        plan = self.run_plan("--marketing", "hanging", "model")
        self.assertEqual(plan["review_version"], 2)
        self.assertEqual(plan["product"]["hanging_support"], "waist_clips")
        self.assertEqual(plan["estimate"]["photo_submissions"], 2)
        hanging, model = plan["items"][-2:]
        self.assertIn("裤夹", hanging["note"])
        self.assertIn("腰头", hanging["note"])
        self.assertNotIn("裤夹", model["note"])
        for row in (hanging, model):
            self.assertIn(commerce.shot_direction(plan["product"], row["view"]), row["note"])
        for token in ("肩", "领口", "袖", "格纹"):
            self.assertNotIn(token, self.html)

    def test_explicit_support_and_unknown_structure(self):
        for i, (fields, include, exclude) in enumerate([
            (dict(garment_part="upper", hanging_support="shoulders"), "肩线", "腰线"),
            (dict(garment_part="onepiece", hanging_support="straps"), "吊带", "肩线"),
            (dict(garment_part="lower"), "从腰头承托", "裤夹"),
            (dict(hanging_support="waist_clips"), "裤夹", "肩线"),
            ({}, "自然垂落", "肩线"),
        ]):
            with self.subTest(fields=fields), patch.dict(self.info, fields):
                self.folder = self.root / str(i)
                plan = self.run_plan("--marketing", "hanging", "flatlay", "model")
                hanging, flatlay, model = (r["note"] for r in plan["items"][-3:])
                self.assertIn(include, hanging)
                self.assertNotIn(exclude, hanging)
                self.assertNotIn("腰线与配件", model)
                for text in (flatlay, model):
                    self.assertNotIn("衣架", text)
                    self.assertNotIn("裤夹", text)
                    self.assertNotIn("肩部承托", text)
                if not fields:
                    self.assertNotIn("连身", hanging)
                    self.assertNotIn("肩", hanging)

    def test_reusing_hanging_photo_does_not_redraw_support(self):
        self.info.update(source_pose="hanging", hanging_support="straps")
        plan = self.run_plan("--marketing", "hanging")
        self.assertEqual(plan["estimate"]["photo_submissions"], 0)
        self.assertEqual(plan["items"][-1]["method"], "background")
        self.assertIn("挂具沿用原片", plan["items"][-1]["note"])
        self.assertNotIn("吊带", commerce.shot_direction(plan["product"], "scene"))

    def test_structure_requires_compatible_garment_fields(self):
        for bad in [dict(category="digital", garment_part="upper"),
                    dict(category="home", hanging_support="shoulders"),
                    dict(garment_part="unknown"), dict(hanging_support=True),
                    dict(hanging_support="custom text"),
                    dict(garment_part="upper", hanging_support="waist_clips"),
                    dict(garment_part="lower", hanging_support="shoulders")]:
            with self.subTest(bad=bad), patch.dict(self.info, bad):
                self.run_plan(invalid=True)
                self.assertFalse(self.folder.exists())

    def test_no_upload_prevents_changes_of_pose(self):
        d = self.run_plan("--no-upload", "--marketing", "model", "hanging")
        self.assertEqual(d["estimate"]["photo_submissions"], 0)
        self.assertTrue(all(r["state"]=="blocked" for r in d["items"][5:]))
        self.assertNotIn('type="checkbox"', self.html)

    def test_match_source_pose_before_estimating_uploads(self):
        for pose, view in (("flatlay", "flatlay"), ("hanging", "hanging"), ("display", "scene")):
            self.info["source_pose"] = pose
            self.folder = self.root / pose
            p = self.run_plan("--marketing", view, "--size", "2400x3456", "--quality", "max")
            self.assertEqual(p["keep_pose"], pose)
            self.assertTrue(p["no_upload"])
            self.assertEqual(p["estimate"]["photo_submissions"], 0)
            self.assertEqual(p["items"][-1]["method"], "background")
            self.assertEqual(p["estimate"]["first"]["source"], "xingtu_generate_sample_2026-12-25")
            self.assertIn("商品留在本机", self.html)
        self.folder = self.root / "display-to-model"
        p = self.run_plan("--marketing", "model", "flatlay", "hanging")
        self.assertIsNone(p["keep_pose"])
        self.assertEqual(p["estimate"]["photo_submissions"], 3)
        self.assertIn("模型会重绘商品", self.html)

    def test_pose_conflicts_and_mixed_policies_require_separate_previews(self):
        self.info["source_pose"] = "flatlay"
        self.run_plan("--marketing", "flatlay", "model", invalid=True)
        self.run_plan("--keep-pose", "hanging", invalid=True)
        self.run_plan("--marketing", "hanging", "scene", invalid=True)
        self.run_plan("--marketing", "flatlay", "--model", commerce.creative.NANO, "--size", "8K", invalid=True)
        for pose in ("undefined", None, True):
            self.info["source_pose"] = pose
            self.run_plan("--marketing", "hanging", invalid=True)
        self.assertFalse(self.folder.exists())
        self.info["source_pose"] = "display"
        self.run_plan("--keep-pose", "flatlay", invalid=True)
        p = self.run_plan("--marketing", "scene", "--local-only")
        self.assertEqual(p["estimate"]["count"], 0)
        self.folder = self.root / "local"
        self.info["category"] = "digital"
        self.run_plan("--marketing", "scene", invalid=True)

    def test_non_garment_profiles_and_empty_scene(self):
        for name, text in [("beauty","色号"),("food","配料"),("digital","铭牌"),("accessory","鞋底"),("home","承重")]:
            self.folder = self.root / name
            self.info.pop("focus", None)
            self.info.pop("garment_gender", None)
            self.info.update(category=name, product="示例单品")
            d = self.run_plan("--marketing", "scene", "--no-upload", "--unit-price-usd", "0.35")
            self.assertIn(text, self.html)
            self.assertEqual(d["items"][-1]["method"], "background")
            self.assertEqual(d["estimate"]["photo_submissions"], 0)
            self.assertEqual(d["estimate"]["total"]["estimated_total_usd"], "0.35")

    def test_local_only_blocks_background(self):
        self.info.pop("garment_gender", None)
        self.info.update(category="digital", product="相机")
        d = self.run_plan("--marketing", "scene", "--local-only")
        self.assertEqual(d["estimate"]["count"], 0)
        self.assertEqual(d["items"][-1]["state"], "blocked")

    def test_no_mixing_operations_or_invalid_options(self):
        for flags in [("--marketing","scene"),("--marketing","model","model"),("--size","4K"),
                      ("--unit-price-usd","-1"),("--model",commerce.creative.NANO,"--quality","max"),
                      ("--submit",),("--yes",)]:
            self.run_plan(*flags,invalid=True)
        self.info.pop("garment_gender", None)
        self.info.update(category="digital", product="相机")
        self.run_plan("--marketing","model",invalid=True)
        self.run_plan("--marketing","scene","--model",commerce.creative.NANO,"--size","8K",invalid=True)
        self.assertFalse(self.folder.exists())

    def test_background_limits_match_creative_plan(self):
        self.info.pop("garment_gender", None)
        self.info.update(category="digital", product="相机")
        for size in ("9000x9000", "16385x1000", "10001x5000"):
            self.run_plan("--marketing", "scene", "--size", size, invalid=True)
            self.assertFalse(self.folder.exists())
        d = self.run_plan("--marketing", "scene", "--size", "10000x5000")
        self.assertEqual(d["estimate"]["count"], 1)

    def test_nano_history_and_unknown_are_separate(self):
        d = self.run_plan("--model",commerce.creative.NANO,"--size","4K","--aspect-ratio","2:3",
                          "--marketing","flatlay","model")
        self.assertEqual(d["estimate"]["total"]["unit"], "余额单位")
        self.assertEqual(d["estimate"]["total"]["total"], "2.50")
        self.folder = self.root / "unknown"
        q = self.run_plan("--model",commerce.creative.NANO,"--marketing","model")["estimate"]
        self.assertIsNone(q["total"]["estimated_total_usd"])
        self.assertEqual(q["after_first"]["estimated_total_usd"], "0")
        self.assertIn("单价待确认", self.html)

    def test_escape_and_preserve_previous_plan(self):
        self.info.update(identity='</script><img src=x onerror="alert(1)">')
        self.run_plan()
        self.assertIn("&lt;/script&gt;", self.html)
        self.assertNotIn("<img src=x", self.html)
        self.info["identity"] = "modified"
        self.run_plan(invalid=True)
        self.assertEqual((self.folder / "proposal.html").read_text(encoding="utf-8"),self.html)

    def test_feature_validation_and_privacy(self):
        item = dict(name="领口", keep="浅圆领")
        for value in [[], None, {}, [item, item], ["领口"], [dict(item, keep="https://invalid.test")],
                      [dict(item, note="不能混入")], [dict(item, name="x"*25)],
                      [dict(name=str(n), keep="浅圆领") for n in range(9)]]:
            self.info["features"] = value
            self.run_plan("--marketing", "hanging", invalid=True)
            self.assertFalse(self.folder.exists())
        self.info["features"] = [dict(item, name="<img>", keep="细节 & 款式")]
        result = self.run_plan("--marketing", "hanging")
        self.assertEqual(result["product"]["features"], self.info["features"])
        self.assertEqual(result["identity_card"]["sku"], result["product"]["sku"])
        self.assertEqual(result["identity_card"]["references"][0]["sha256"], result["assets"]["reference"]["sha256"])
        self.assertIn("&lt;img&gt;", self.html)
        self.assertIn("细节 &amp; 款式", self.html)

    def test_keep_pose_only_for_garment_background(self):
        for args in [("--keep-pose", "model"), ("--keep-pose", "flatlay", "--marketing", "model"),
                     ("--keep-pose", "hanging", "--size", "9000x9000")]:
            self.run_plan(*args, invalid=True)
        for pose in ("flatlay", "hanging"):
            self.folder = self.root / pose
            result = self.run_plan("--keep-pose", pose)
            self.assertEqual(result["keep_pose"], pose)
            self.assertTrue(result["no_upload"])
            self.assertEqual(result["items"][-1]["method"], "background")
            self.assertEqual(result["estimate"]["photo_submissions"], 0)
            self.assertEqual(result["estimate"]["count"], 1)
        self.folder = self.root / "blocked"
        self.assertEqual(self.run_plan("--keep-pose", "flatlay", "--local-only")["estimate"]["count"], 0)
        self.info.pop("garment_gender", None)
        self.info.update(category="home")
        self.folder = self.root / "invalid"
        self.run_plan("--keep-pose", "flatlay", invalid=True)
