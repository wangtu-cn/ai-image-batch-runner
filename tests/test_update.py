"""Exercise upgrade and rollback only in temporary standalone installations."""
from __future__ import annotations

import io
import json
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "skills/ai-image-batch-runner/scripts"))
import update


def package(version):
    code = b'raise AssertionError("Downloaded code was executed")\n'
    files = {"SKILL.md": b"example\n", "examples/sample.png": b"image\r\n",
             "scripts/update.py": code, "scripts/run_image_batch.py": code, "scripts/run_image_edit_batch.py": code,
             "scripts/runner_info.py": f'VERSION = "{version}"\n'.encode() + code}
    hashes = {Path(k).name: update.sha(v) for k, v in files.items() if k.endswith(".py")}
    files["scripts/checksums.json"] = json.dumps(hashes).encode()
    files["package.json"] = json.dumps(dict(version=version, files={k: update.sha(v) for k, v in files.items()})).encode()
    return files


def archive(files, extra=None):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for key, data in files.items():
            z.writestr(update.NAME + "/" + key, data)
        if extra:
            z.writestr(extra, b"outside")
    return buf.getvalue()


class UpdateTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.parent = Path(work.name).resolve()
        self.root = self.parent / update.NAME
        for key, data in package("1.2.0").items():
            dest = self.root / key
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        self.external = self.parent / "projects/.image-batch/order.json"
        self.external.parent.mkdir(parents=True)
        self.external.write_bytes(b"unrelated receipt")
        self.history = self.parent / ("." + update.NAME + "-backups")
        self.asset = archive(package("1.2.1"))
        self.zip_sha = update.sha(self.asset)
        self.url = f"https://github.com/{update.REPO}/releases/download/v1.2.1/{update.NAME}-v1.2.1.zip"
        self.metadata = dict(tag_name="v1.2.1", draft=False, prerelease=False, body=f"SHA-256 `{self.zip_sha}`。",
                             assets=[dict(name=f"{update.NAME}-v1.2.1.zip", digest=None, state="uploaded",
                                          browser_download_url=self.url)])

        def serve(url, limit):
            if url == update.LATEST:
                return json.dumps(self.metadata).encode()
            self.assertEqual(url, self.url)
            return self.asset

        fetch = patch.object(update, "fetch", side_effect=serve)
        self.http = fetch.start()
        self.addCleanup(fetch.stop)

    def apply(self):
        return update.run(self.root, "apply", "1.2.1", self.zip_sha, True)

    def test_public_cli_preview_upgrade_and_rollback(self):
        def cli(*argv):
            with patch.object(sys, "argv", ["update.py", *argv]), patch.object(update, "ROOT", self.root), \
                    patch.object(sys, "stdout", io.StringIO()) as stream:
                code = update.main()
            self.assertEqual(code, 0, stream.getvalue())
            result = json.loads(stream.getvalue())
            self.assertTrue(result["ok"])
            return result

        self.assertFalse(cli("rollback")["available"])
        next_version = cli("check")["target"]
        upgrade = cli("apply", "--target", next_version)
        self.assertFalse(upgrade["changed"])
        result = cli("apply", "--target", next_version, "--sha256", upgrade["sha256"], "--yes")
        self.assertEqual(result["installed"], "1.2.1")
        self.http.reset_mock()
        back = cli("rollback")
        self.assertFalse(back["changed"])
        result = cli("rollback", "--target", back["target"], "--sha256", back["sha256"], "--yes")
        self.assertEqual(result["installed"], "1.2.0")
        self.http.assert_not_called()
        self.assertFalse(cli("rollback")["available"])

    def test_separate_portfolio_does_not_change_update_target(self):
        for name in ("Sunburst-Max-8.zip", "SHA256SUMS"):
            self.metadata["assets"].insert(0, dict(name=name, state="uploaded", digest="sha256:" + "1" * 64,
                                                   browser_download_url=self.url.rsplit("/", 1)[0] + "/" + name))
        self.assertEqual(update.run(self.root, "check")["sha256"], self.zip_sha)
        self.metadata["body"] += " " + "1" * 64
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertTrue(all(c.args[0] == update.LATEST for c in self.http.call_args_list))
        self.metadata["body"] = self.zip_sha
        self.assertEqual(self.apply()["installed"], "1.2.1")
        self.assertEqual(self.http.call_args.args[0], self.url)

    def test_preview_and_explicit_confirmation(self):
        for operation in ("check", "apply"):
            preview = update.run(self.root, operation, "v1.2.1")
            self.assertEqual(preview["sha256"], self.zip_sha)
            self.assertTrue(preview["available"])
            self.assertFalse(preview["changed"])
        for version, sha in (("1.2.1", None), ("1.2.1", "bad"), ("1.2.2", self.zip_sha), ("1.2.0", self.zip_sha)):
            with self.assertRaises(update.UpdateError):
                update.run(self.root, "apply", version, sha, True)
        self.assertFalse(self.history.exists())
        self.assertTrue(all(c.args[0] == update.LATEST for c in self.http.call_args_list))
        self.assertFalse(update.run(self.root, "rollback")["available"])

    def test_update_and_offline_rollback_preserve_user_data(self):
        (self.root / "SKILL.md").write_bytes(b"example\r\n")
        cache = self.root / "scripts/__pycache__/x.pyc"
        cache.parent.mkdir()
        cache.write_bytes(b"opaque")
        finder = self.root / "scripts/.DS_Store"
        finder.write_bytes(b"finder")
        result = self.apply()
        self.assertTrue(result["changed"])
        self.assertEqual(update.verify_package(self.root)[0], "1.2.1")
        self.assertEqual(update.verify_package(Path(result["backup"]))[0], "1.2.0")
        self.assertFalse(update.run(self.root, "check")["available"])
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.http.reset_mock()
        back = update.run(self.root, "rollback")
        self.assertEqual(back["target"], "1.2.0")
        for version, checksum in (("1.2.0", "drift"), (None, back["sha256"]), ("1.1.9", back["sha256"])):
            with self.assertRaises(update.UpdateError):
                update.run(self.root, "rollback", version, checksum, True)
        restored = update.run(self.root, "rollback", back["target"], back["sha256"], True)
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")
        self.assertEqual(update.verify_package(Path(restored["backup"]))[0], "1.2.1")
        self.assertEqual(cache.read_bytes(), b"opaque")
        self.assertEqual(finder.read_bytes(), b"finder")
        self.assertEqual(self.external.read_bytes(), b"unrelated receipt")
        self.http.assert_not_called()

    def test_tampered_release_or_target_drift_does_not_replace_local_tree(self):
        self.metadata["body"] = ""
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.metadata["assets"][0]["digest"] = "sha256:" + self.zip_sha
        self.assertEqual(update.run(self.root, "check")["sha256"], self.zip_sha)
        self.metadata["body"] = "0" * 64
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.metadata["body"] = ""
        self.metadata["assets"][0]["digest"] = "sha256:" + "1" * 64
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.metadata["assets"][0].update(digest="sha256:" + self.zip_sha, browser_download_url="https://example.org/x")
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertFalse(self.history.exists())
        self.metadata["assets"][0]["browser_download_url"] = self.url
        self.asset += b"changed after preview"
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")

    def test_bad_archives_do_not_replace_or_write_outside_install(self):
        symlink = zipfile.ZipInfo(update.NAME + "/link")
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        samples = [archive(package("1.2.1"), extra) for extra in (
            "../outside", update.NAME + "/../outside", update.NAME + "/SKILL.MD", symlink,
            update.NAME + "/C:/outside", update.NAME + "/scripts/..\\outside", "another/top.txt")]
        samples.extend([archive(package("1.2.2")), archive(dict(package("1.2.1"), **{"SKILL.md": b"corrupt"}))])
        for index, data in enumerate(samples):
            with self.subTest(index=index):
                self.asset = data
                self.zip_sha = update.sha(data)
                self.metadata["body"] = self.zip_sha
                with self.assertRaises(update.UpdateError):
                    self.apply()
                self.assertEqual(update.verify_package(self.root)[0], "1.2.0")
                self.assertFalse(list(self.parent.rglob("outside")))

    def test_source_directory_local_changes_and_backup_collision(self):
        source = self.parent / ".git"
        source.mkdir()
        with self.assertRaises(update.UpdateError):
            self.apply()
        source.rmdir()
        extra = self.root / "my-work.txt"
        extra.write_bytes(b"custom")
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(extra.read_bytes(), b"custom")
        extra.unlink()
        skill = self.root / "SKILL.md"
        skill.write_bytes(b"local edits")
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(skill.read_bytes(), b"local edits")
        skill.write_bytes(b"example\n")
        backup = self.history / "1.2.1"
        backup.mkdir(parents=True)
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")
        self.assertEqual(list(backup.iterdir()), [])

    def test_swap_failure_restores_original_directory(self):
        rename = Path.rename

        def fail_once(src, dst):
            if dst == self.root and src.name == update.NAME:
                raise OSError("simulated replacement failure")
            return rename(src, dst)

        with patch.object(Path, "rename", fail_once), self.assertRaises(OSError):
            self.apply()
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")
        self.assertEqual(self.external.read_bytes(), b"unrelated receipt")
        self.assertTrue(self.apply()["changed"])

    def test_interruption_after_backup_rename_restores_original(self):
        rename = Path.rename

        def interrupt_after_move(src, dst):
            result = rename(src, dst)
            if src == self.root and dst == self.history / "1.2.1":
                raise KeyboardInterrupt
            return result

        with patch.object(Path, "rename", interrupt_after_move), self.assertRaises(KeyboardInterrupt):
            self.apply()
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")
        self.assertEqual(list(self.history.iterdir()), [])

    def test_post_install_conflict_preserves_user_file_and_restores_original(self):
        rename = Path.rename

        def add_file_after_move(src, dst):
            result = rename(src, dst)
            if dst == self.root and src.name == update.NAME:
                (dst / "my-project.md").write_bytes(b"new work")
            return result

        with patch.object(Path, "rename", add_file_after_move), self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")
        failed, = self.history.iterdir()
        self.assertTrue(failed.name.startswith("failed-"))
        self.assertEqual((failed / "my-project.md").read_bytes(), b"new work")

    def test_wrong_directory_prerelease_and_concurrent_updates_are_blocked(self):
        other = self.parent / "other"
        self.root.rename(other)
        with self.assertRaises(update.UpdateError):
            update.run(other, "apply", "1.2.1", self.zip_sha, True)
        other.rename(self.root)
        for field in ("prerelease", "draft"):
            self.metadata[field] = True
            with self.assertRaises(update.UpdateError):
                self.apply()
            self.metadata[field] = False
        self.assertFalse(self.history.exists())
        lock = self.history / "updating"
        lock.mkdir(parents=True)
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(list(self.history.iterdir()), [lock])
        self.assertEqual(update.verify_package(self.root)[0], "1.2.0")

    def test_link_and_untrusted_redirect(self):
        for url in ("http://github.com/x", "https://github.com.example.org/x", "https://other@github.com/x"):
            with self.assertRaises(update.UpdateError):
                update.trusted(url)
        extra = self.root / "scripts/link"
        try:
            extra.symlink_to(self.external)
        except OSError:
            self.skipTest("Symlink creation unavailable on this OS")
        with self.assertRaises(update.UpdateError):
            self.apply()
        self.assertEqual(self.external.read_bytes(), b"unrelated receipt")


if __name__ == "__main__":
    unittest.main()
