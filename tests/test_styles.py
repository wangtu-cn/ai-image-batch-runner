"""Exercise the personal style library with a temporary home and no connection."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_cli_recovery import SCRIPTS
import styles


class StyleTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.folder = self.home / ".config" / "ai-image-batch-runner" / "styles"
        env = patch.dict(os.environ, HOME=str(self.home), USERPROFILE=str(self.home))
        env.start()
        self.addCleanup(env.stop)

    def cli(self, *args, ok=True):
        env = {k: v for k, v in os.environ.items() if k in
               ("PATH", "SYSTEMROOT", "SystemRoot", "HOME", "USERPROFILE", "TEMP", "TMP")}
        proc = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SCRIPTS / "styles.py"), *args],
                              cwd=self.home, env=env, capture_output=True)
        if ok:
            self.assertEqual(proc.returncode, 0, proc.stderr.decode())
            return json.loads(proc.stdout)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, b"")
        return proc.stderr.decode()

    def test_library_survives_cli_invocations_and_keeps_only_style(self):
        self.assertEqual(self.cli("list"), {"styles": []})
        self.assertFalse(self.folder.exists())
        look = "黑底，金色轮廓光，光圈 f/2.8，主体占画面 2/3"
        style = self.cli("save", "--name", "黑金奢华", "--look", look)
        self.assertEqual(style, dict(name="黑金奢华", look=look, model=styles.SUN, size="2048x3072",
                                     quality="high", aspect_ratio=None))
        self.assertEqual(self.cli("show", "--name", "黑金奢华"), style)
        self.assertEqual(self.cli("list"), dict(styles=[style]))
        path, = self.folder.iterdir()
        self.assertEqual(json.loads(path.read_bytes())["style"], style)
        if os.name == "posix":
            self.assertEqual(path.stat().st_mode & 0o077, 0)
        text = styles.prompt(style)
        self.assertNotIn(style["name"], text)
        for part in (look, "原片", "一张独立", "颜色", "结构", "标识", "文案"):
            self.assertIn(part, text)

    def test_spec_defaults_and_incompatible_arguments(self):
        nano = styles.make("暖光", "低角度", styles.NANO)
        self.assertEqual((nano["size"], nano["quality"], nano["aspect_ratio"]), ("1K", None, "1:1"))
        other = self.cli("save", "--name", "暖光", "--look", "低角度", "--model", styles.NANO,
                         "--size", "4K", "--aspect-ratio", "3:2")
        self.assertEqual(other, dict(nano, size="4K", aspect_ratio="3:2"))
        for bad in (dict(model="other"), dict(size=""), dict(size="4K"), dict(quality="auto"),
                    dict(size=42), dict(aspect_ratio="1:1"), dict(model=styles.NANO, quality="high"),
                    dict(model=styles.NANO, size="2048x3072"), dict(model=styles.NANO, aspect_ratio="3:7")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                styles.make("暖光", "低角度", **bad)

    def test_whole_orientation_matches_reference_direction(self):
        sun = styles.make("全貌", "浅灰棚拍", styles.SUN, size="2048x3072", quality="high")
        self.assertEqual(styles.orient_whole(sun, (1600, 900))["size"], "3456x2400")
        self.assertEqual(styles.orient_whole(sun, (900, 1600))["size"], "2400x3456")
        self.assertEqual(styles.orient_whole(sun, (1000, 980))["size"], "2400x2400")
        nano = styles.make("全貌", "浅灰棚拍", styles.NANO, size="4K", aspect_ratio="2:3")
        self.assertEqual(styles.orient_whole(nano, (1600, 900))["aspect_ratio"], "3:2")
        self.assertEqual(styles.orient_whole(nano, (900, 1600))["aspect_ratio"], "2:3")

    def test_whole_orientation_rejects_invalid_dimensions(self):
        with self.assertRaises(ValueError):
            styles.whole_orientation((0, 100))

    def test_normalized_duplicates_never_overwrite(self):
        first = styles.save(styles.make("  Ｗarm　 光 ", "柔光"))
        self.assertEqual(first["name"], "Warm 光")
        self.assertEqual(styles.load("warm 光"), first)
        self.assertEqual(styles.save(styles.make("WARM 光", "柔光")), first)
        for change in (dict(look="硬光"), dict(quality="max"), dict(image="original.png")):
            with self.assertRaises(ValueError):
                styles.save(dict(first, **change))
        self.assertEqual(styles.load("Warm 光"), first)
        self.assertEqual(len(list(self.folder.iterdir())), 1)

    def test_private_and_unsafe_input_rejected_before_writing(self):
        for name in ("", " ", "..", "/tmp", "a\\b", "a\nb", "ａ／ｂ", "a\u200bb", "暗" * 65):
            with self.assertRaises(ValueError):
                styles.make(name, "柔光")
        for look in ("", "https://example.invalid", "~/原图", "C:\\图片", "original.png",
                     "账号=18", "订单 567", "imgjob_" + "a" * 32, "data:image/png;base64,abc"):
            with self.assertRaises(ValueError):
                styles.make("暖光", look)
        private = "Bearer offline-only-example"
        self.assertNotIn(private, self.cli("save", "--name", "暖光", "--look", private, ok=False))
        self.assertNotIn(private, self.cli("save", "--name", "暖光", "--look", "柔光", "--key", private, ok=False))
        with patch.object(styles, "ROOT", self.home), self.assertRaises(ValueError):
            styles.save(styles.make("暖光", "柔光"))
        self.assertFalse(self.folder.exists())

    def test_corruption_is_visible_and_preserved(self):
        style = styles.save(styles.make("暖光", "柔光"))
        path, = self.folder.iterdir()
        data = path.read_text(encoding="utf-8")
        for broken in (data.replace("柔光", "硬光"), "{", "[]"):
            path.write_text(broken, encoding="utf-8")
            with self.assertRaises(ValueError):
                styles.load("暖光")
            with self.assertRaises(ValueError):
                styles.save(style)
            self.assertEqual(path.read_text(encoding="utf-8"), broken)
        self.cli("list", ok=False)

    @unittest.skipUnless(os.name == "posix", "symlink privileges")
    def test_refuse_redirected_storage(self):
        self.folder.parent.mkdir(parents=True)
        self.folder.symlink_to(self.home)
        with self.assertRaises(RuntimeError):
            styles.save(styles.make("暖光", "柔光"))
        self.assertEqual(list(self.home.glob("*.json")), [])


if __name__ == "__main__":
    unittest.main()
