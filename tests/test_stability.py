"""Offline safety checks, including process death after a paid submission starts."""
from __future__ import annotations

import base64
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from threading import Event, Lock
from urllib.error import HTTPError

from test_delivery import PNG, KEY, generate, edit, SCRIPTS
import batch_state
import runner_info


class StabilityTests(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.folder = Path(root.name).resolve()
        self.out = self.folder / "out"
        self.out.mkdir()
        self.target = self.out / "a.png"
        self.manifest = self.folder / "jobs.tsv"
        self.prompt = self.folder / "prompt.txt"
        self.prompt.write_text("fixture", encoding="utf-8")
        self.manifest.write_text("prompt.txt\ta.png\n", encoding="utf-8")
        self.args = ["--manifest", str(self.manifest), "--out-dir", str(self.out)]

    def invoke(self, *flags, code=1, response=None, command=generate):
        with patch.dict(os.environ, {"XINGTU_IMAGE_API_KEY": KEY}, clear=True), \
                patch.object(sys, "argv", [command.__file__, *self.args, *flags]), \
                patch("urllib.request.urlopen", side_effect=response) as http, \
                patch("sys.stdout", io.StringIO()), patch("sys.stderr", io.StringIO()) as stderr, \
                self.assertRaises(SystemExit) as exit_code:
            command.main()
        self.assertEqual(exit_code.exception.code, code, stderr.getvalue())
        return http

    def test_no_submit_on_collisions_invalid_inputs_or_reserved_paths(self):
        for name in ["a.png", "A.PNG", "a.png/report.json", "../r", ".IMAGE-BATCH/x.json"]:
            self.invoke("--results", name).assert_not_called()
        for rows in ["prompt.txt\ta.png\nprompt.txt\tA.png", "prompt.txt\ta.png\nmissing\tb.png",
                     "prompt.txt\t../a.png", "prompt.txt\t.image-batch/a.png"]:
            self.manifest.write_text(rows)
            self.invoke().assert_not_called()
        self.manifest.write_text("prompt.txt\tprompt.txt\ta.png")
        self.invoke(command=edit).assert_not_called()

    def test_bad_file_and_bad_state_cannot_be_skipped(self):
        for data in [b"", PNG[:-10]]:
            self.target.write_bytes(data)
            self.invoke("--skip-existing").assert_not_called()
        path = batch_state.journal_path(self.target)
        path.write_bytes(b"{")
        self.invoke("--force").assert_not_called()
        self.invoke("--resume").assert_not_called()

    def test_planned_record_cannot_contain_a_receipt(self):
        path = self.folder / "bad-state.json"
        for k, v in (("job_id", "imgjob_" + "f" * 32), ("sha256", "d" * 64), ("job_status", "succeeded")):
            state = batch_state.new_state("a" * 64, "async")
            state[k] = v
            batch_state.write_json(path, state)
            with self.assertRaises(RuntimeError):
                batch_state.load_state(path)

    def test_directory_lock(self):
        with batch_state.locked(self.out / batch_state.PRIVATE_DIR):
            self.invoke().assert_not_called()

    def test_in_flight_image_is_kept_after_auth_failure(self):
        self.manifest.write_text("prompt.txt\ta.png\nprompt.txt\tb.png\nprompt.txt\tc.png")
        first = Lock()
        release = Event()

        def send(req, **kw):
            if first.acquire(blocking=False):
                release.wait(timeout=2)
                body = {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}
                return io.BytesIO(json.dumps(body).encode())
            raise HTTPError(req.full_url, 401, "Unauthorized", {}, io.BytesIO())

        # Release the in-flight job once the CLI has observed the first failed item.
        original_print = print

        def notify(*args, **kwargs):
            if "401" in str(args):
                release.set()
            original_print(*args, **kwargs)

        with patch("builtins.print", side_effect=notify):
            http = self.invoke("--concurrency", "2", response=send)
        self.assertTrue(release.is_set())
        self.assertEqual(http.call_count, 2)
        rows = json.loads((self.out / "batch-results.json").read_bytes())["results"]
        self.assertEqual(sum(r["ok"] for r in rows), 1)
        self.assertTrue(rows[2]["not_submitted"])

    def test_sync_timeout_locks_same_output_even_if_parameters_change(self):
        self.assertEqual(self.invoke(response=[TimeoutError()]).call_count, 1)
        for flag in ["--skip-existing", "--force", "--resume", "--submit-pending", "--async"]:
            self.invoke(flag).assert_not_called()
        self.prompt.write_text("changed")
        self.invoke("--force").assert_not_called()

    def test_process_death_persists_order_and_pending_plan(self):
        self.manifest.write_text("prompt.txt\ta.png\nprompt.txt\tb.png")
        # Use the real CLI entry in a child. Terminate before it gets a receipt or writes a summary.
        child = """
import sys, os, urllib.request
sys.path.insert(0, sys.argv[1])
from run_image_batch import main
def interrupted(req, **kw):
    assert req.get_method() == 'POST'
    print(dict(req.header_items())['Idempotency-key'], flush=True)
    os._exit(73)
urllib.request.urlopen = interrupted
sys.argv = sys.argv[1:]
main()
"""
        proc = subprocess.run([sys.executable, "-c", child, str(SCRIPTS), *self.args, "--async",
                               "--concurrency", "1"], env={**os.environ, "XINGTU_IMAGE_API_KEY": KEY},
                              capture_output=True, text=True, timeout=12)
        self.assertEqual(proc.returncode, 73, proc.stderr)
        self.assertFalse((self.out / "batch-results.json").exists())
        http = self.invoke("--async", "--resume", response=[TimeoutError()])
        self.assertEqual(http.call_count, 1)
        req = http.call_args.args[0]
        self.assertEqual(req.get_method(), "GET")
        self.assertEqual(req.get_header("Idempotency-key"), proc.stdout.strip())
        result = json.loads((self.out / "batch-results.json").read_bytes())
        self.assertTrue(result["results"][1]["not_submitted"])
        self.prompt.write_text("changed")
        self.invoke("--async", "--submit-pending").assert_not_called()
        self.prompt.write_text("fixture")
        http = self.invoke("--async", "--submit-pending", response=[TimeoutError()])
        self.assertEqual(http.call_count, 1)
        self.assertEqual(http.call_args.args[0].get_method(), "POST")
        self.assertNotEqual(http.call_args.args[0].get_header("Idempotency-key"), proc.stdout.strip())
        self.invoke("--async", "--submit-pending").assert_not_called()

    def test_sync_speed_and_existing_report(self):
        body = {"data": [{"b64_json": base64.b64encode(PNG).decode()}]}
        response = io.BytesIO(json.dumps(body).encode())
        response.headers = {"Server-Timing": "upstream;dur=24412.1, resize;dur=2484.3"}
        self.invoke(code=0, response=[response])
        report = self.out / "batch-results.json"
        cli = subprocess.run([sys.executable, str(SCRIPTS / "runner_info.py"), "--diagnose", str(report)],
                             text=True, capture_output=True, check=True)
        timing = json.loads(cli.stdout)["timings"]
        self.assertEqual(timing["upstream_ms"]["median"], 24412.1)
        self.assertEqual(timing["resize_ms"]["median"], 2484.3)
        self.assertEqual(timing["save_seconds"]["n"], 1)
        self.assertNotIn("prompt.txt", cli.stdout)
        self.assertEqual(runner_info.diagnose([{"ok": True, "skipped": True, "elapsed_seconds": 0}])["timings"], {})

    def test_installed_script_set(self):
        info = runner_info.installation()
        self.assertTrue(info["ok"], info)
        self.assertEqual(set(json.loads((SCRIPTS / "checksums.json").read_bytes())),
                         {p.name for p in SCRIPTS.glob("*.py")})
        with patch.object(runner_info, "SCRIPTS", self.folder):
            self.assertFalse(runner_info.installation()["ok"])


if __name__ == "__main__":
    unittest.main()
