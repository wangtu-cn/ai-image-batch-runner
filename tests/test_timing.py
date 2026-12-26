"""Performance regressions with deterministic clocks and no live API calls."""
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_cli_recovery import KEY, PNG, SCRIPTS, exhausted_poll, generate, receipt
import batch_runner
from batch_timing import Timing
from runner_info import diagnose


class TimingTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.output = self.root / "out"
        self.manifest = self.root / "plan.tsv"
        self.manifest.write_text("prompt.txt\timage.png\n")
        (self.root / "prompt.txt").write_text("private fixture prompt")
        self.args = ["--manifest", str(self.manifest), "--out-dir", str(self.output),
                     "--async", "--concurrency", "1"]

    def invoke(self, responses, *flags, expected=0):
        log = io.StringIO()
        with patch.dict(os.environ, {"XINGTU_IMAGE_API_KEY": KEY}, clear=True), \
                patch.object(sys, "argv", ["runner", *self.args, *flags]), \
                patch("urllib.request.urlopen", side_effect=responses) as http, \
                patch("async_jobs.open_poll", http), \
                patch("image_delivery.open_download", side_effect=lambda *a, **k: io.BytesIO(PNG)), \
                patch("time.sleep"), patch("socket.getaddrinfo", side_effect=AssertionError("offline")), \
                redirect_stderr(log), redirect_stdout(io.StringIO()), self.assertRaises(SystemExit) as result:
            generate.main()
        self.assertEqual(result.exception.code, expected, log.getvalue())
        self.assertNotIn(KEY, log.getvalue())
        self.assertNotIn("private fixture", log.getvalue())
        report = json.loads((self.output / "batch-results.json").read_bytes())
        return report["results"], log.getvalue(), [c.args[0] for c in http.call_args_list]

    def test_submission_and_poll_clocks_do_not_overlap(self):
        clock = [100.0]
        phases = iter([("queued", 46.25), ("running", .25), ("succeeded", 1.5)])

        def serve(req, timeout):
            status, duration = next(phases)
            clock[0] += duration
            return receipt(status, 202 if req.data else 200)

        with patch("time.monotonic", side_effect=lambda: clock[0]):
            rows, logs, calls = self.invoke(serve)
        row = rows[0]
        self.assertEqual(row["submit_seconds"], 46.25)
        self.assertEqual(row["poll_seconds"], 1.75)
        self.assertEqual(row["api_seconds"], 48)
        self.assertEqual(row["request_bytes"], len(calls[0].data))
        self.assertEqual([r.get_method() for r in calls], ["POST", "GET", "GET"])
        for phase in ["submitting job", "accepted", "queued", "running", "downloading", "saving", "complete"]:
            self.assertIn(phase, logs)

    def test_crash_after_receipt_keeps_original_time(self):
        child = """
import io,sys,os,urllib.request,json
sys.path.insert(0,sys.argv[1])
sys.argv=sys.argv[1:]
import run_image_batch
def respond(req, timeout):
    assert req.get_method() == 'POST'
    return io.BytesIO(json.dumps({'id':'imgjob_'+'a'*32,'status':'queued'}).encode())
urllib.request.urlopen = respond
import time
time.sleep = lambda seconds: os._exit(79)
run_image_batch.main()
"""
        proc = subprocess.run([sys.executable, "-c", child, str(SCRIPTS), *self.args],
                              env={**os.environ, "XINGTU_IMAGE_API_KEY": KEY},
                              capture_output=True, text=True, timeout=10)
        self.assertEqual(proc.returncode, 79, proc.stderr)
        journal = next((self.output / ".image-batch").glob("*.json"))
        saved = json.loads(journal.read_bytes())
        self.assertIn("submit_seconds", saved["attempts"][0])
        saved["order_started_at"] -= 30
        journal.write_text(json.dumps(saved))
        rows, _, calls = self.invoke([receipt("succeeded")], "--resume")
        self.assertEqual([c.get_method() for c in calls], ["GET"])
        row = rows[0]
        self.assertEqual(row["submit_seconds"], saved["attempts"][0]["submit_seconds"])
        self.assertEqual(row["previous_attempts"], saved["attempts"])
        self.assertGreaterEqual(row["order_elapsed_seconds"], 30)
        self.assertGreater(row["order_elapsed_seconds"], row["elapsed_seconds"])
        rows, _, calls = self.invoke([], "--resume")
        self.assertFalse(calls)
        self.assertEqual(len(rows[0]["previous_attempts"]), 2)

    def test_old_job_does_not_invent_times(self):
        rows, _, calls = self.invoke([receipt("queued", 202), *exhausted_poll()], expected=1)
        self.assertEqual([r.get_method() for r in calls], ["POST", "GET", "GET", "GET"])
        self.assertEqual(rows[0]["poll_retries"], 2)
        journal = next((self.output / ".image-batch").glob("*.json"))
        state = json.loads(journal.read_bytes())
        for key in ("attempts", "order_started_at"):
            state.pop(key)
        journal.write_text(json.dumps(state))
        rows, _, calls = self.invoke([receipt("succeeded")], "--resume")
        self.assertEqual(calls[0].get_method(), "GET")
        for name in ("order_elapsed_seconds", "submit_seconds", "reference_bytes", "request_bytes"):
            self.assertNotIn(name, rows[0])

    def test_timeout_is_not_a_valid_receipt(self):
        rows, _, _ = self.invoke([TimeoutError()], expected=1)
        self.assertIn("submit_attempt_seconds", rows[0])
        self.assertNotIn("submit_seconds", rows[0])
        rows, _, calls = self.invoke([receipt("succeeded")], "--resume")
        self.assertEqual([c.get_method() for c in calls], ["GET"])
        self.assertIn("lookup_seconds", rows[0])
        self.assertIn("submit_attempt_seconds", rows[0]["previous_attempts"][0])
        self.assertNotIn("submit_seconds", rows[0])

    def test_storage_failure_stops_dispatch_and_keeps_prior_order(self):
        self.manifest.write_text("prompt.txt\ta.png\nprompt.txt\tb.png\n")
        store = batch_runner.write_json

        def fail_receipt(path, state):
            if "job_id" in state:
                raise OSError("fault")
            store(path, state)

        with patch("batch_runner.write_json", side_effect=fail_receipt):
            rows, _, calls = self.invoke([receipt("queued", 202)], expected=1)
        self.assertEqual(len(calls), 1)
        self.assertTrue(rows[0]["journal_error"])
        self.assertTrue(rows[1]["not_submitted"])
        rows, _, calls = self.invoke([receipt("succeeded")], "--resume", expected=1)
        self.assertTrue(rows[0]["ok"])
        self.assertTrue(rows[1]["not_submitted"])
        self.assertEqual([c.get_method() for c in calls], ["GET"])

    def test_diagnosis_separates_possible_transfer_from_poll_wait(self):
        data = diagnose([dict(ok=True, submit_seconds=46.25, request_bytes=2297135, poll_seconds=35.603,
                              download_seconds=4.429, api_seconds=81.853, image_bytes=2791162),
                         dict(ok=True, api_seconds=26.9, download_seconds=5.445, image_bytes=1444179),
                         dict(ok=True, reference_upload_bytes=524288, reference_upload_seconds=9, poll_seconds=25),
                         dict(ok=True, download_seconds=10, image_bytes=512000),
                         dict(ok=False, stage="poll", poll_seconds=900),
                         dict(ok=True, skipped=True, elapsed_seconds=0)])
        self.assertEqual(data["dominant_stage_counts"], {"submit_seconds": 1, "api_seconds": 1,
                                                        "poll_seconds": 1, "download_seconds": 1})
        self.assertEqual(data["possible_slow_transfers"], {"submit_seconds": 1, "reference_upload_seconds": 1,
                                                          "download_seconds": 1})
        self.assertEqual(data["timings"]["submit_seconds"]["n"], 1)
        self.assertEqual(data["timings"]["poll_seconds"]["p95"], 35.603)

    def test_install_check_still_works_with_missing_timing_module(self):
        for name in ("runner_info.py", "checksums.json"):
            shutil.copyfile(SCRIPTS / name, self.root / name)
        result = subprocess.run([sys.executable, "-I", str(self.root / "runner_info.py")],
                                capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertIn("batch_timing.py", json.loads(result.stdout)["mismatched"])

    def test_heartbeat_has_item_and_elapsed_time(self):
        logs = io.StringIO()
        with patch("time.monotonic", side_effect=[1, 2, 8, 13]), redirect_stderr(logs):
            progress = Timing(3, {})
            progress.progress("sending edit with image")
            progress.heartbeat()
            progress.heartbeat()
        self.assertEqual(len(logs.getvalue().splitlines()), 2)
        self.assertIn("[3 +12.0s]", logs.getvalue())
