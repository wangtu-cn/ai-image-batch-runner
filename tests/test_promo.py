"""The film catalog and its offline paths must agree with the real runner."""
from __future__ import annotations

from contextlib import ExitStack, redirect_stdout, redirect_stderr
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_cli_recovery import PNG
import create
import image_login
import promo
import welcome


class FilmTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.root = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.product = self.root / "我的商品.png"
        self.product.write_bytes(PNG)
        self.image = ["--image", str(self.product)]
        stack.enter_context(patch.object(Path, "home", return_value=self.root))
        for name in ("socket.getaddrinfo", "image_login.connect", "image_vault.access", "urllib.request.urlopen"):
            stack.enter_context(patch(name, side_effect=AssertionError(name)))

    def preview(self, *argv):
        buf = io.StringIO()
        destination = self.root / "不应写入"
        with redirect_stdout(buf):
            self.assertEqual(create.run(["--preview", "--out-dir", str(destination), *argv]), 0)
        data = json.loads(buf.getvalue())
        self.assertTrue(data["preview"])
        self.assertEqual(data["submitted"], 0)
        self.assertFalse(destination.exists())
        return data

    def test_catalog_and_every_original_request(self):
        info = welcome.welcome()
        self.assertTrue(info["ok"])
        self.assertEqual(len(info["works"]), 11)
        self.assertEqual(Path(info["promo"]), promo.ROOT / "index.html")
        js = (promo.ROOT / "shots.js").read_text(encoding="utf-8")
        self.assertEqual(json.loads(js.removeprefix("window.promoShots = ").rstrip(";\n")),
                         [s.card() for s in promo.SHOTS])
        self.assertEqual(len(promo.SHOTS), 12)
        for i, shot in enumerate(promo.SHOTS, 1):
            with self.subTest(shot=shot.title):
                self.assertEqual(shot.id, f"{i:02d}")
                self.assertTrue((promo.ROOT / shot.thumbnail).is_file())
                size = "2160x3840" if i in (3, 6, 8, 11) else "2400x3456"
                for name in (shot.id, shot.title, shot.category, f"宣传片第 {i} 镜《{shot.title}》同款", *shot.aliases):
                    self.assertIs(promo.lookup(name), shot, name)
                args = create.parse(["--preview", "--promo", shot.title])
                self.assertEqual(args.prompt, [shot.original()])
                report = self.preview("--promo", shot.id)
                self.assertEqual((report["count"], report["temporary_uploads"], report["operation"]), (1, 0, "generate"))
                self.assertEqual((report["model"], report["size"], report["quality"]), (image_login.SUN, size, "max"))

    def test_exact_names_are_not_gallery_ids_or_quantities(self):
        for name, expected in ((" 第 ０３ 镜 ", "03"), ("第三张", "03"), ("第六镜", "06"),
                               ("飞船", "09"), ("宣传片《潮汐 03》同款", "10"), ("十二", "12")):
            self.assertEqual(promo.lookup(name).id, expected)
        for name in ("", "00", "13", "香水", "03-orbit", "3 张", "三张", "宣传片 3 张", "1 2",
                     "1\n2", "第 1 2 镜", "第03镜《春山有信》", "03、06", "03和06", "第2镜配第3镜"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                create.run(["--generate", "--out-dir", str(self.root / "unsafe"), "--promo", name])
        self.assertFalse((self.root / "unsafe").exists())

    def test_offline_lookup_never_silently_selects_the_last_shot(self):
        cmd = [sys.executable, "-B", welcome.__file__, "--json", "--promo", "第 03 镜《潮线追光》"]
        result = json.loads(subprocess.check_output(cmd))
        self.assertEqual(result["id"], "03")
        self.assertIn("仅查看", result["message"])
        self.assertTrue(Path(result["preview"]).is_file())
        conflict = subprocess.run(cmd + ["--promo", "06"], stdout=subprocess.PIPE)
        self.assertNotEqual(conflict.returncode, 0)
        self.assertFalse(json.loads(conflict.stdout)["ok"])

    def test_offline_edit_examples_need_no_image_or_credentials(self):
        empty = self.root / "空目录"
        empty.mkdir()
        env = {"HOME": str(empty), "USERPROFILE": str(empty), "PYTHONUTF8": "1"}
        for name, category, scenes, files in (
            ("香水四格", "四宫格", 4, ["05-campaign.jpg"]),
            ("服装三拍", "独立成片", 3, ["09-flatlay.jpg", "10-hanging.jpg", "11-model.jpg"]),
        ):
            with self.subTest(name=name):
                cmd = [sys.executable, "-B", welcome.__file__, "--promo", name]
                data = json.loads(subprocess.check_output(cmd + ["--json"], cwd=empty, env=env))
                text = subprocess.check_output(cmd, cwd=empty, env=env, encoding="utf-8").strip()
                self.assertEqual(data, welcome.promo_details(name))
                self.assertEqual(data, welcome.promo_details(f"宣传片《{name}》同款"))
                self.assertTrue(data["ok"])
                self.assertEqual((data["title"], data["category"]), (name, category))
                self.assertEqual((data["count"], data["scene_count"]), (len(files), scenes))
                self.assertEqual(len(data["scenes"]), scenes)
                self.assertTrue(data["requires_image"])
                self.assertEqual((data["operation"], data["model"], data["size"], data["quality"]),
                                 ("edit", image_login.SUN, "2400x3456", "max"))
                self.assertEqual(data["preview"], data["previews"][0])
                self.assertEqual(data["previews"], [str(welcome.EXAMPLES / "gallery" / "previews" / f) for f in files])
                self.assertTrue(all(Path(p).is_file() for p in data["previews"]))
                self.assertEqual(text, data["message"])
                for part in (f"{len(files)} 张{category}", f"{scenes} 个场景", "自备", "原图",
                             "Sunburst max", "2400x3456", "未上传、未提交", *data["scenes"], *data["previews"]):
                    self.assertIn(part, text)
                with self.assertRaisesRegex(ValueError, "商品原图"):
                    create.parse(["--preview", "--promo", name])
                with self.assertRaisesRegex(ValueError, "内置示例"):
                    create.parse(["--preview", "--promo", name, "--image", data["preview"]])
                extra = ["--garment-gender", "male"] if name == "服装三拍" else []
                plan = self.preview("--promo", name, *self.image, *extra)
                for key in ("count", "model", "quality", "size", "operation"):
                    self.assertEqual(data[key], plan[key])
        self.assertFalse(list(empty.iterdir()))

    def test_edit_lookup_rejects_ambiguity_and_missing_samples(self):
        single = welcome.promo_details("香水单瓶")
        self.assertEqual((single["id"], single["operation"], single["count"]), ("10", "generate", 1))
        self.assertFalse(single["requires_image"])
        self.assertEqual(Path(single["preview"]).name, "01-tide.jpg")
        for name in ("香水", "第 10 镜《香水四格》", "第 07 镜《服装三拍》", "服装三拍和香水四格"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                welcome.promo_details(name)
        with patch.object(welcome, "EXAMPLES", self.root), self.assertRaisesRegex(ValueError, "预览图"):
            welcome.promo_details("服装三拍")

    def test_new_subject_keeps_technique_only(self):
        for shot in promo.SHOTS:
            for custom in (["--brief", "新款咖啡豆，保留文字「清晨」"], self.image, self.image + ["--brief", "新款项链"]):
                with self.subTest(shot=shot.id, options=custom):
                    text, = create.parse(["--preview", "--promo", shot.id, *custom]).prompt
                    self.assertIn(shot.method, text)
                    self.assertEqual("参考图" in text, "--image" in custom)
                    if "--brief" in custom:
                        self.assertIn(custom[-1], text)
                    for sample in ("LIMORA", "VELA", "TIDRA", "祖母绿", "春山有信", "明前龙井", "四月六日"):
                        self.assertNotIn(sample, text)

    def test_model_and_size_changes_and_ordinary_defaults(self):
        report = self.preview("--promo", "珠宝", "--size", "1024x1536", "--quality", "high")
        self.assertEqual((report["size"], report["quality"]), ("1024x1536", "high"))
        text, = create.parse(["--preview", "--promo", "12", "--size", "1536x1024"]).prompt
        self.assertIn("3:2", text)
        self.assertIn("横幅", text)
        self.assertIn("竖排", text)
        self.assertNotIn("竖版", text)
        nano = ["--model", image_login.NANO]
        report = self.preview("--promo", "03", *nano)
        self.assertEqual((report["size"], report["quality"], report["aspect_ratio"]), ("1K", None, "9:16"))
        report = self.preview("--promo", "05", *nano, "--size", "4K", "--aspect-ratio", "16:9")
        self.assertEqual((report["size"], report["aspect_ratio"]), ("4K", "16:9"))
        report = self.preview("--prompt", "汽车广告")
        self.assertEqual((report["size"], report["quality"]), ("1024x1536", "low"))
        report = self.preview("--apparel", *self.image, "--garment-gender", "male")
        self.assertEqual((report["count"], report["size"], report["quality"]), (4, "2048x3072", "high"))

    def test_edit_outputs_and_upload_limits(self):
        for name, count in (("香水四格", 1), ("服装三拍", 3), ("香水单瓶", 1)):
            argv = ["--promo", name, *self.image]
            if name == "服装三拍":
                argv += ["--garment-gender", "male"]
            data = self.preview(*argv, "--max-uploads", "1")
            self.assertEqual((data["operation"], data["count"], data["new_submissions"]), ("edit", count, count))
            with self.assertRaisesRegex(RuntimeError, "超出限定次数"):
                self.preview(*argv, "--max-uploads", "0")
        grid, = create.parse(["--preview", "--promo", "香水四格", *self.image]).prompt
        self.assertIn("一张两行两列", grid)
        self.assertNotIn("TIDRA", grid)
        with self.assertRaisesRegex(RuntimeError, "3 次"):
            self.preview("--promo", "服装三拍", *self.image, "--garment-gender", "male",
                         "--model", image_login.NANO, "--max-uploads", "1")

    def test_reject_invalid_modes_before_connecting(self):
        dest = self.root / "unsafe"
        generate = ["--generate", "--out-dir", str(dest)]
        internal = promo.ROOT / "previews/03.webp"
        for flags in (["--promo", "香水四格"], ["--promo", "服装三拍"], ["--promo", "02", "--brief", "   "],
                      ["--promo", "01", "--image", str(internal)], ["--promo", "01", "--promo", "02"],
                      ["--promo", "01", "--prompt", "other"], ["--promo", "03", "--apparel", *self.image],
                      ["--promo", "03", "--model", image_login.NANO, "--quality", "max"]):
            with self.subTest(flags=flags), redirect_stderr(io.StringIO()), self.assertRaises((ValueError, SystemExit)):
                create.run(generate + flags)
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            create.run(["--resume", "--out-dir", str(dest), "--promo", "02"])
        self.assertFalse(dest.exists())
