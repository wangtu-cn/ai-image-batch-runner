"""Offline publication tests using two concurrent tasks and the actual save/journal path."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch

from test_delivery import PNG
import batch_progress
import batch_runner as runner
from batch_state import journal_path, load_state
from provider_config import XINGTU_BASE_URL


class ProgressTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.out = self.root / "result"
        self.manifest = self.root / "jobs.tsv"
        self.manifest.write_text("p.txt\tslow.png\np.txt\t子目录/fast #1&.png\n", encoding="utf-8")
        (self.root / "p.txt").write_text("private prompt", encoding="utf-8")
        self.log = io.StringIO()
        for ctx in (patch("urllib.request.urlopen", side_effect=AssertionError("network")),
                    patch("socket.getaddrinfo", side_effect=AssertionError("network")),
                    patch.object(runner, "provider_credentials", return_value=(XINGTU_BASE_URL, "offline-only")),
                    redirect_stderr(self.log), redirect_stdout(self.log)):
            ctx.__enter__()
            self.addCleanup(ctx.__exit__, None, None, None)

    def args(self, *opts):
        return runner.parse_args(False, ["--manifest", str(self.manifest), "--out-dir", str(self.out),
                                         "--progress-page", *opts])

    def report(self):
        report = json.loads((self.out / "batch-results.json").read_bytes())
        page = Path(report["progress_page"]).read_text(encoding="utf-8")
        self.assertNotIn("location.reload", page)
        for raw in ("private prompt", "offline-only", "https://", str(self.root), "imgjob_", "SECRET"):
            self.assertNotIn(raw, page)
        return report, page

    def test_preview_and_changed_plan_do_not_write_page(self):
        with patch.object(runner, "provider_credentials", side_effect=AssertionError("credentials")):
            self.assertEqual(runner.execute(self.args("--preview")), 0)
        plan = json.loads(self.log.getvalue())
        self.assertFalse(self.out.exists())
        (self.root / "p.txt").write_text("new")
        with self.assertRaisesRegex(RuntimeError, "Plan changed"):
            runner.execute(self.args("--expect-plan", plan["plan_id"]))
        self.assertFalse(list(self.out.glob("*.html")))

    def test_out_of_order_first_image_visible_before_second_finishes(self):
        ready = Event()
        snapshots = []
        save = batch_progress.write_atomic

        def publish(path, data, **kwargs):
            save(path, data, **kwargs)
            snapshots.append(path.read_text(encoding="utf-8"))
            if len(snapshots) == 2:
                self.assertEqual(load_state(journal_path(self.out / "子目录/fast #1&.png"))["phase"], "complete")
                self.assertFalse((self.out / "slow.png").exists())
                ready.set()

        def fake(req, timeout, fmt, row, *args, **kwargs):
            if row["output"].endswith("slow.png"):
                self.assertTrue(ready.wait(4))
            return PNG

        with patch("batch_progress.write_atomic", side_effect=publish), patch.object(runner, "request_image", fake):
            self.assertEqual(runner.execute(self.args()), 0)
        result, page = self.report()
        self.assertEqual(len(snapshots), 3)
        self.assertNotIn("<img", snapshots[0])
        self.assertIn("location.reload", snapshots[1])
        self.assertIn("fast%20%231%26.png", snapshots[1])
        self.assertNotIn("slow.png", snapshots[1])
        self.assertLess(page.index("fast%20"), page.index("slow.png"))
        self.assertEqual(page.count("<img"), 2)
        self.assertIn("[progress-page]", self.log.getvalue())
        self.assertEqual(result["first_ready_seconds"], min(r["ready_seconds"] for r in result["results"]))
        self.assertLessEqual(result["first_ready_seconds"], result["wall_seconds"])
        with patch.object(runner, "request_image", side_effect=AssertionError("resubmit")):
            self.assertEqual(runner.execute(self.args("--resume")), 0)
        resumed, html = self.report()
        self.assertNotIn("first_ready_seconds", resumed)
        self.assertIn("本地跳过 2", html)
        self.assertNotEqual(result["progress_page"], resumed["progress_page"])

    def test_unresolved_task_never_displays_unverified_image_or_raw_error(self):
        with patch.object(runner, "request_image", side_effect=[RuntimeError("SECRET"), PNG]):
            self.assertEqual(runner.execute(self.args("--concurrency", "1")), 1)
        report, page = self.report()
        self.assertEqual(report["failures"], 1)
        self.assertEqual(page.count("<img"), 1)
        self.assertIn("待核对原单", page)
        self.assertNotIn("slow.png", page)

    def test_display_error_cannot_drop_an_order_or_fail_a_valid_save(self):
        with patch("batch_progress.write_atomic", side_effect=OSError("SECRET")), \
                patch.object(runner, "request_image", return_value=PNG) as generate:
            self.assertEqual(runner.execute(self.args()), 0)
        self.assertEqual(generate.call_count, 2)
        report = json.loads((self.out / "batch-results.json").read_bytes())
        self.assertTrue(report["progress_page_error"])
        self.assertNotIn("progress_page", report)
        self.assertNotIn("SECRET", self.log.getvalue())
        self.assertTrue(all(Path(r["output"]).read_bytes() == PNG for r in report["results"]))
