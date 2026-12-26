"""Exercise offline recommendations through the public CLI and generation preview."""
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_delivery import SCRIPTS
from recommend import recommend


SCENES = SCRIPTS.parent / "examples/scenes"
SUN = "gpt-image-2.6-sunburst"
NANO = "gemini-nano-banana-3"
DRINK = dict(goal="drink", subject="青梅汽水", visual="冰块落入杯中，细泡上升")


class RecommendationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT", "TEMP", "TMP") if k in os.environ}
        self.env.update(HOME=str(self.root), USERPROFILE=str(self.root))

    def cli(self, script, *args, data=b"", ok=True):
        cmd = [sys.executable, "-B", "-X", "utf8", SCRIPTS / script, *args]
        proc = subprocess.run(cmd, cwd=self.root, env=self.env, input=data, capture_output=True)
        self.assertEqual(proc.returncode, 0 if ok else 2, proc.stderr.decode())
        if not ok:
            self.assertFalse(proc.stdout)
            self.assertNotIn(b"Traceback", proc.stderr)
            return proc.stderr
        result = json.loads(proc.stdout)
        self.assertEqual(result["submitted"], 0)
        return result

    def brief(self, value, *args, ok=True):
        raw = value if isinstance(value, bytes) else json.dumps(value, ensure_ascii=False).encode("utf-8")
        return self.cli("scene_compare.py", "--recommend", *args, data=raw, ok=ok)

    def test_fifteen_goals_rewrite_new_subjects_and_keep_historical_evidence_separate(self):
        briefs = {
            "label": ("product", SUN, "青梅汽水", "透明方瓶正面", dict(copy=["梅遇"])),
            "drink": ("food", NANO, "青梅汽水", "冰块入杯，细泡上升", dict(avoid="瓶子和吸管")),
            "launch": ("poster", NANO, "青梅汽水", "主标题最大", dict(copy=["梅雨也有晴", "青梅汽水", "6月8日上新"])),
            "glass": ("product", NANO, "玻璃镇纸", "放大蓝色纸纹", {}),
            "metal": ("product", SUN, "钢笔", "表现笔尖的刻痕", {}),
            "food": ("food", SUN, "黑芝麻汤圆", "咬口露出流心", {}),
            "event": ("poster", NANO, "书店夜读", "打开书页", dict(copy=["夜读·第2期", "入场 ¥68/人"])),
            "paper": ("poster", SUN, "冬至", "剪纸窗花中央的雪松", dict(copy=["冬至"])),
            "outfit": ("fashion", SUN, "亚麻阔腿裤", "迈步时的垂坠感", {}),
            "accessory": ("fashion", SUN, "靛蓝流苏耳坠", "侧脸露出耳钩", {}),
            "world": ("ad", SUN, "铅笔盒", "小火车开出盒盖", {}),
            "metaphor": ("ad", NANO, "口袋风扇", "风把白绸吹成海", dict(avoid="真实水面")),
            "impact": ("ad", SUN, "运动鞋", "鞋底掀起彩粉", {}),
            "steps": ("atlas", NANO, "寿司店取餐", "竖向指引", dict(frame="portrait", labels=["看屏幕", "核对尾号", "取餐"])),
            "parts": ("atlas", NANO, "露营灯", "左侧整灯右侧局部", dict(labels=["提手", "灯罩", "底座"])),
        }
        goals = json.loads((SCENES / "goals.json").read_text(encoding="utf-8"))
        self.assertEqual(set(briefs), set(goals))
        cases = json.loads((SCENES / "library.json").read_text(encoding="utf-8"))["cases"]
        for goal, (category, model, subject, visual, extra) in briefs.items():
            with self.subTest(goal=goal):
                rec = self.brief(dict(goal=goal, subject=subject, visual=visual, **extra))
                self.assertEqual((rec["status"], rec["category"], rec["model"]), ("recommended", category, model))
                self.assertIs(rec["tested"], False)
                self.assertEqual(rec["case"], goals[goal]["case"])
                item = cases[rec["case"]]
                self.assertEqual(item["category"], category)
                evidence = item["evidence"]
                self.assertEqual(evidence["status"], "tested")
                self.assertEqual(rec["source"]["title"], item["title"])
                self.assertEqual(rec["source"]["date"], evidence["date"])
                observed = evidence["nano" if model == NANO else "sunburst"]["observation"]
                self.assertEqual(rec["source"]["observation"], observed)
                for key in ("direction", "reason", "risk"):
                    self.assertTrue(rec[key].strip())
                self.assertIsInstance(rec["checks"], list)
                self.assertTrue(2 <= len(rec["checks"]) <= 4)
                prompt = rec["prompt"]
                for text in (subject, visual, extra.get("avoid")):
                    if text:
                        self.assertIn(text, prompt)
                for field in ("copy", "labels"):
                    if field in extra:
                        self.assertIn("\n".join(extra[field]), prompt)
                self.assertNotRegex(prompt + "\n".join(rec["checks"]),
                                    r"TIDRA|VELA|RILO|LIMORA|PORTO|可颂|无花果|明前龙井|四月六日|白鹭码头|纸伞|可可|赤陶|沙脊")
        self.assertFalse(list(self.root.iterdir()))

    def test_unverified_or_changed_cases_cannot_back_a_recommendation(self):
        library = json.loads((SCENES / "library.json").read_text(encoding="utf-8"))
        case = library["cases"]["fig"]
        raw = json.dumps(DRINK).encode("utf-8")
        for change in (dict(status="preview"), dict(prompt_sha256="0" * 64)):
            modified = dict(case, evidence=dict(case["evidence"], **change))
            altered = dict(library, cases=dict(library["cases"], fig=modified))
            with self.subTest(change=change), self.assertRaises(ValueError):
                recommend(io.BytesIO(raw), altered, SCENES.parent)

    def test_recommended_parameters_are_usable_by_single_image_offline_preview(self):
        variants = [
            (dict(format="png", frame="landscape"), SUN, "3456x2400", "png", "max", None),
            (dict(recoverable=True, format="jpeg", ratio="16:9"), SUN, "2560x1440", "jpeg", "max", None),
            (dict(model=SUN, quality="high", size="2048x3072", format="webp"), SUN, "2048x3072", "webp", "high", None),
            (dict(model="sunburst", draft=True, frame="square"), SUN, "1024x1024", "png", "low", None),
            (dict(model=NANO, ratio="9:16", size="2K"), NANO, "2K", "jpeg", None, "9:16"),
            (dict(model="nano", draft=True, frame="square"), NANO, "1K", "jpeg", None, "1:1"),
            (dict(goal="food", size="4K", frame="landscape"), NANO, "4K", "jpeg", None, "3:2"),
        ]
        for params, model, size, fmt, quality, ratio in variants:
            with self.subTest(params=params):
                rec = self.brief(dict(DRINK, **params))
                self.assertEqual(rec["status"], "recommended")
                self.assertEqual(rec["model"], model)
                flags = rec["model_args"]
                self.assertNotIn("--preview", flags)
                ext = "jpg" if fmt == "jpeg" else fmt
                (self.root / "试稿.txt").write_text(rec["prompt"], encoding="utf-8")
                (self.root / "one.tsv").write_text(f"试稿.txt\tresult.{ext}\n", encoding="utf-8")
                plan = self.cli("run_image_batch.py", "--manifest", "one.tsv", "--out-dir", "out", *flags, "--preview")
                self.assertTrue(plan["preview"])
                self.assertEqual(plan["operation"], "generate")
                self.assertEqual((plan["temporary_uploads"], plan["new_submissions"]), (0, 1))
                self.assertEqual((plan["model"], plan["size"], plan["output_format"]), (model, size, fmt))
                self.assertEqual((plan["quality"], plan.get("aspect_ratio")), (quality, ratio))
                self.assertEqual(plan["asynchronous"], model == SUN)
                for key in ("model", "size", "quality", "output_format", "aspect_ratio", "asynchronous"):
                    self.assertEqual(plan.get(key), rec[key])

    def test_conflicts_and_missing_facts_ask_without_an_executable_plan(self):
        for params in (
            dict(goal="steps"), dict(goal="parts", labels=[]),
            dict(model="nano", format="png"), dict(model=NANO, recoverable=True),
            dict(model="nano", quality="max"), dict(model="nano", size="2048x2048"),
            dict(model=SUN, size="4K"), dict(size="4K", format="webp"),
            dict(frame="portrait", ratio="16:9"), dict(frame="square", size="2400x3456"),
            dict(size="2400x3456", ratio="2:3"),
        ):
            with self.subTest(params=params):
                rec = self.brief(dict(DRINK, **params))
                self.assertEqual(rec["status"], "clarify")
                self.assertTrue(rec["question"].strip())
                self.assertNotIn("model_args", rec)
        self.assertFalse(list(self.root.iterdir()))

    def test_customer_composition_overrides_studio_and_diagram_defaults(self):
        metal = self.brief(dict(goal="metal", subject="钛合金签字笔", visual="侧面细纹",
                                composition="纯白背景，以两块黑卡勾出笔身边缘", avoid="暗色背景"))
        self.assertIn("纯白背景", metal["prompt"])
        self.assertNotIn("压暗背景", metal["prompt"])
        labels = ["① 入场", "  ② 退场  "]
        steps = self.brief(dict(goal="steps", subject="导视牌", visual="建筑线稿",
                                composition="横版从右至左阅读", labels=labels, check="起点在右"))
        self.assertIn("起点在右", steps["checks"])
        self.assertIn("从右至左", steps["prompt"])
        self.assertNotIn("从左至右", steps["prompt"])
        self.assertNotIn("箭头", steps["prompt"])
        self.assertIn("\n".join(labels), steps["prompt"].strip())
        self.assertIn("恰好2个步骤", steps["prompt"])

    def test_no_type_on_blank_posters_and_exact_ratio_is_not_approximate(self):
        for goal in ("launch", "event", "paper", "label"):
            doc = self.brief(dict(goal=goal, subject="插花", visual="白墙上的花影"))
            self.assertIn("无文字", doc["prompt"])
            self.assertNotRegex(doc["prompt"], "标题|字号|印刷小字|字标")
        b = dict(goal="metal", subject="小铃铛", visual="雾面金色")
        portrait = self.brief(b)
        self.assertTrue(portrait["same_settings"])
        exact = self.brief(dict(b, ratio="2:3"))
        self.assertFalse(exact["same_settings"])
        self.assertEqual(exact["size"], "2048x3072")
        self.assertEqual(self.brief(dict(b, ratio="2:3", draft=True))["size"], "1024x1536")
        self.assertFalse(list(self.root.iterdir()))

    def test_invalid_input_never_echoes_private_values_or_writes_files(self):
        secret = "sk-" + "x" * 36
        url = "https://example.invalid/private-test-image"
        for index, value in enumerate((
            b"\xff", b'{"goal":"drink","goal":"food","subject":"A","visual":"B"}', [], {},
            dict(DRINK, reference="private-test-image.png"), dict(DRINK, model="other"),
            dict(DRINK, subject=secret), dict(DRINK, copy=[url]), dict(DRINK, avoid=url),
            dict(DRINK, goal="parts", labels=[secret]), dict(DRINK, labels=["未授权标签"]),
            dict(DRINK, copy="A"), dict(DRINK, copy=["A\nB"]), dict(DRINK, visual=" "),
            dict(DRINK, recoverable="false"), dict(DRINK, draft=1), dict(DRINK, goal="unknown"),
        )):
            with self.subTest(index=index):
                error = self.brief(value, ok=False)
                self.assertNotIn(secret.encode(), error)
                self.assertNotIn(b"private-test-image", error)
        self.brief(DRINK, "--prepare", "attempt", ok=False)
        self.assertFalse(list(self.root.iterdir()))

    def batch(self, rows, *flags, ok=True):
        data = json.dumps(rows, ensure_ascii=False).encode("utf-8")
        return self.cli("scene_compare.py", "--recommend-batch", *flags, data=data, ok=ok)

    def test_ambiguous_edge_stops_then_revised_transition_retains_anchors_and_settings(self):
        b = dict(goal="impact", subject="一把折扇", visual="横版广告，扇骨清楚", frame="landscape",
                 composition="下缘的蓝绸自然垂落，沿着同一匹绸缎的褶皱逐渐铺展成远山。保留下缘完整的弧线。")
        conflict = self.brief(b, "--preview-dir", "no-jobs")
        self.assertEqual(conflict["status"], "clarify")
        self.assertIn("轮廓", conflict["question"])
        self.assertNotIn("prompt", conflict)
        self.assertNotIn("model_args", conflict)
        self.assertFalse(list(self.root.iterdir()))
        b.pop("composition")
        transition = dict(origin="扇面下缘的绸缎", target="层叠的青山", keep="上缘、扇骨与扇钉")
        result = self.brief(dict(b, transition=transition))
        for phrase in transition.values():
            self.assertIn(phrase, result["prompt"])
        self.assertNotIn("只在主体外侧", result["prompt"])
        self.assertNotIn("精确数量", result["risk"])
        self.assertTrue(result["changes"])
        self.assertEqual((result["size"], result["quality"], result["model"]), ("3456x2400", "max", SUN))
        self.assertEqual(self.brief(dict(b, transition=dict(transition, keep="下缘")))["status"], "clarify")

    def test_white_and_safe_area_override_defaults_not_commercial_copy(self):
        words = ["  Noon 09  ", "『深色背景』"]
        b = dict(goal="metal", subject="银色话筒", visual="纯白无缝背景，四周至少留一成白边。", copy=words)
        result = self.brief(b)
        self.assertNotIn("压暗背景", result["prompt"])
        self.assertIn("RGB(255,255,255)", result["prompt"])
        self.assertIn("80%", result["prompt"])
        self.assertIn("\n".join(words), result["prompt"])
        self.assertIn("纯白", result["risk"])
        for fields in [dict(margin_percent=12), dict(composition="主体占画宽95%"),
                       dict(avoid="纯白背景"), dict(composition="压暗背景")]:
            self.assertEqual(self.brief(dict(b, **fields))["status"], "clarify")
        reply = self.brief(dict(b, visual="不使用纯白背景，浅灰渐变", composition="留白", margin_percent=12))
        self.assertIn("76%", reply["prompt"])
        self.assertNotIn("RGB(", reply["prompt"])
        poster = self.brief(dict(b, goal="launch", visual="杯身无字，标题四周各留一成安全边距", composition="文字区留白"))
        self.assertEqual(poster["status"], "recommended")
        self.assertNotIn("主体宽高", poster["prompt"])

    def test_text_scope_direction_and_label_count(self):
        b = dict(goal="steps", subject="取票指引", visual="从右向左阅读", frame="landscape",
                 labels=["取号", "核对", "领票"], avoid="箭头、额外文字")
        out = self.brief(b)
        self.assertIn("从右至左", out["prompt"])
        self.assertNotIn("从左至右", out["prompt"])
        self.assertNotIn("细箭头连接", out["prompt"])
        self.assertIn("取号\n核对\n领票", out["prompt"])
        for fields in (dict(visual="共4个步骤"), dict(no_text=True), dict(avoid="所有文字"),
                       dict(visual="全图无字"), dict(visual="竖版海报")):
            self.assertEqual(self.brief(dict(b, **fields))["status"], "clarify")
        blank = self.brief(dict(DRINK, visual="杯身必须印上指定字样"))
        self.assertEqual(blank["status"], "clarify")
        self.assertIn("原文", blank["question"])

    def test_timing_uses_matching_history_only_and_never_changes_model(self):
        wide = self.brief(dict(DRINK, frame="landscape"))
        self.assertEqual(wide["model"], NANO)
        self.assertEqual(wide["timing"]["samples"], 2)
        self.assertLessEqual(wide["timing"]["min_seconds"], wide["timing"]["median_seconds"])
        portrait = self.brief(dict(DRINK, quality="max"))
        self.assertEqual(portrait["timing"]["samples"], 11)
        self.assertEqual(portrait["timing"]["median_seconds"], 47.317)
        for fields in [dict(draft=True), dict(size="8K"), dict(ratio="1:1"), dict(format="webp"),
                       dict(quality="high"), dict(model="sunburst", ratio="2:3")]:
            rec = self.brief(dict(DRINK, **fields))
            self.assertIsNone(rec["timing"])
            self.assertFalse(rec["tested"])

    def test_batch_same_as_single_uses_compatible_groups_and_public_preview(self):
        a = dict(DRINK, model="sunburst", frame="landscape")
        rows = [a, DRINK, dict(a, subject="白桃冰茶"), dict(a, quality="high"), dict(DRINK, ratio="16:9")]
        single = [self.brief(b) for b in rows]
        dry = self.batch(rows)
        self.assertFalse(list(self.root.iterdir()))
        self.assertEqual(dry["items"], single)
        out = self.batch(rows, "--preview-dir", "新 图")
        root = self.root / "新 图"
        self.assertEqual(json.loads((root / "review.json").read_text(encoding="utf-8")), out)
        self.assertEqual([g["rows"] for g in out["groups"]], [[1, 3], [2], [4], [5]])
        self.assertEqual([g["concurrency"] for g in out["groups"]], [2, 1, 1, 1])
        self.assertEqual(len(out["previews"]), 4)
        for group, job in zip(out["groups"], out["previews"]):
            args = job["preview_args"]
            self.assertEqual(args[-1], "--preview")
            self.assertEqual(Path(args[0]), SCRIPTS / "run_image_batch.py")
            self.assertEqual(job["rows"], group["rows"])
            self.assertFalse(Path(args[args.index("--out-dir")+1]).exists())
            self.assertEqual(job["plan"], self.cli("run_image_batch.py", *args[1:]))
            self.assertEqual((job["plan"]["temporary_uploads"], job["plan"]["new_submissions"]),
                             (0, len(group["rows"])))
            for pos, ref in enumerate(job["rows"]):
                folder = Path(args[args.index("--manifest")+1]).parent
                self.assertEqual((folder / f"{ref:02}.txt").read_bytes(), single[ref-1]["prompt"].encode())
                self.assertTrue(job["plan"]["items"][pos]["output"].startswith(f"{ref:02}."))
        first, second, third, fourth = [v["estimate"] for v in out["previews"]]
        self.assertEqual((first["total"], first["unit"]), ("0.402", "美元（折前）"))
        self.assertEqual((second["total"], second["unit"]), ("1.25", "余额单位"))
        self.assertEqual((third["source"], fourth["source"]), ("unknown", "unknown"))
        self.assertEqual(self.batch(rows, "--preview-dir", "新 图", ok=False).count(b"Preserve"), 1)

    def test_batch_never_prepares_partial_or_duplicate_work(self):
        rows = [DRINK, dict(DRINK, format="png", model="nano"), DRINK, dict(DRINK, no_text=True, copy=["3"])]
        review = self.batch(rows, "--preview-dir", "no-files")
        self.assertEqual(review["status"], "review")
        self.assertEqual(review["groups"], [])
        self.assertEqual(len(review["items"]), 4)
        self.assertEqual(review["duplicates"], [{"row": 3, "same_as": 1}])
        self.assertEqual([q["row"] for q in review["questions"]], [2, 4])
        self.assertNotIn("previews", review)
        self.assertFalse(list(self.root.iterdir()))

    def test_preview_never_overwrites_or_reuses_plans(self):
        job = self.brief(DRINK, "--preview-dir", "initial")["previews"][0]
        args = job["preview_args"]
        prompt = Path(args[args.index("--manifest")+1]).parent / "01.txt"
        prompt.write_bytes("revised".encode())
        self.brief(DRINK, "--preview-dir", "initial", ok=False)
        self.assertEqual(prompt.read_bytes(), b"revised")
        changed = self.cli("run_image_batch.py", *args[1:])
        self.assertNotEqual(changed["plan_id"], job["plan"]["plan_id"])
        self.brief(DRINK, "--preview-dir", str(SCRIPTS / "unwanted"), ok=False)
        self.cli("scene_compare.py", "--library", "--preview-dir", "unused", ok=False)
        self.assertFalse((self.root / "unused").exists())

    def test_new_inputs_fail_closed_and_remain_private(self):
        secret = "sk-" + "s" * 44
        t = dict(keep="核心", origin="外侧", target="湖水")
        for value in [[], {}, [DRINK] * 33, [dict(DRINK, visual="木" * 6000)],
                      [DRINK, dict(DRINK, transition=dict(t, origin=secret))],
                      [dict(DRINK, transition=dict(t, target="https://example.invalid/test"))],
                      [dict(DRINK, transition={"origin": "x"})],
                      [dict(DRINK, white_background=1)], [dict(DRINK, transition=dict(t, keep="\n边"))],
                      [dict(DRINK, margin_percent=True)], [dict(DRINK, margin_percent=50)]]:
            error = self.batch(value, "--preview-dir", "no-files", ok=False)
            self.assertNotIn(secret.encode(), error)
            self.assertNotIn(b"example.invalid", error)
        self.assertFalse(list(self.root.iterdir()))

    def test_template_changes_cannot_erase_independent_constraints(self):
        b = dict(goal="metal", subject="一把银匙", visual="匙面光泽均匀", white_background=True,
                 transition=dict(keep="匙头", origin="匙柄末端", target="银色水波"))
        out = self.brief(b)
        for word in ("匙头", "匙柄末端", "银色水波", "RGB("):
            self.assertIn(word, out["prompt"])
        self.assertNotIn("压暗背景", out["prompt"])
        steps = dict(goal="steps", subject="取餐", visual="线稿", labels=["下单", "取餐"],
                     white_background=True, avoid="箭头", margin_percent=15)
        result = self.brief(steps)
        self.assertIn("70%", result["prompt"])
        self.assertIn("RGB(", result["prompt"])
        self.assertNotIn("细箭头", result["prompt"])
        self.assertEqual(self.brief(dict(steps, visual="共4步"))["status"], "clarify")
        food = self.brief(dict(goal="food", subject="柚子", visual="四周留25%白边"))
        self.assertIn("50%", food["prompt"])
        self.assertNotIn("三分之二", food["prompt"])

    def test_distinct_regions_and_negation_are_not_conflicts(self):
        r = self.brief(dict(goal="impact", subject="连衣裙", visual="衣料纹理连续",
                            transition=dict(origin="裙摆边缘", target="风中的麦浪", keep="袖口边缘")))
        self.assertEqual(r["status"], "recommended")
        self.assertIn("袖口边缘", r["prompt"])
        gray = self.brief(dict(DRINK, visual="纯白背景不要出现，改用深灰纸"))
        self.assertNotIn("RGB(", gray["prompt"])
        same = self.brief(dict(DRINK, visual="下缘保持完整，下缘化为群山"))
        self.assertEqual(same["status"], "clarify")
        inline = self.brief(dict(DRINK, visual="图上只印「青墨」", no_text=True))
        self.assertEqual(inline["status"], "clarify")
        mixed = self.brief(dict(DRINK, model="nano", format="png", no_text=True, copy=["青墨"]))
        self.assertIn("无字", mixed["question"])
        self.assertIn("JPEG", mixed["question"])
        self.assertNotIn("prompt", mixed)

    def test_entire_model_and_orientation_conflict_reported_in_one_reply(self):
        b = dict(goal="launch", subject="新品", visual="竖版海报", frame="portrait", ratio="16:9",
                 model="nano", size="4K", format="png", recoverable=True)
        result = self.brief(b, "--preview-dir", "none")
        self.assertEqual(result["status"], "clarify")
        for word in ("16:9", "竖版", "4K", "JPEG", "PNG", "原单"):
            self.assertIn(word, result["question"])
        self.assertNotIn("model_args", result)
        self.assertFalse(list(self.root.iterdir()))

    def test_declared_count_is_independent_of_supplied_labels(self):
        b = dict(goal="steps", subject="墙上操作图", visual="四步，一步一格",
                 labels=["甲", "乙", "丙"])
        for row in [b, dict(b, visual="步骤图", label_count=4), dict(b, visual="共4步"),
                    dict(b, goal="parts", visual="四个局部")]:
            result = self.brief(row)
            self.assertEqual(result["status"], "clarify")
            self.assertIn("插入位置", result["question"])
            self.assertNotIn("prompt", result)
        clean = dict(b, visual="第一步靠上，每步一个图标", label_count=3, copy=["四步不是标题"])
        self.assertIn("恰好3个步骤", self.brief(clean)["prompt"])
        self.brief(dict(b, label_count=False), ok=False)
        self.brief(dict(DRINK, label_count=3), ok=False)

    def test_line_count_respects_literal_copy_and_stops_incomplete_layout(self):
        poster = dict(goal="launch", subject="夜间开放", visual="三行文字，居中排版", copy=["夜游", "9月20日"])
        for row in [poster, dict(poster, visual="居中", copy_count=3)]:
            result = self.brief(row, "--preview-dir", "none")
            self.assertEqual(result["status"], "clarify")
            self.assertIn("换行", result["question"])
        clean = self.brief(dict(poster, visual="居中", copy_count=2, copy=["三行文字", "09"]))
        self.assertIn("三行文字\n09", clean["prompt"])
        self.assertNotRegex(clean["risk"], "日期|价格")
        self.brief(dict(poster, copy_count=0), ok=False)
        self.assertFalse(list(self.root.iterdir()))

    def test_macro_framing_has_no_whole_product_requirement(self):
        b = dict(DRINK, visual="微距，焦点落在果粒表面的气泡")
        for row in [b, dict(b, composition="只取水面下的局部。", check="气泡离开果粒的瞬间清楚")]:
            draft = self.brief(row)
            self.assertNotRegex(draft["prompt"] + draft["risk"] + "".join(draft["checks"]), "杯口|完整容器|杯沿")
        self.assertIn("杯沿", self.brief(dict(DRINK, visual="不要微距，拍整杯"))["checks"][0])
