"""Cross-invocation billing and recovery checks with all network I/O mocked."""
from __future__ import annotations

import base64
from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
import uuid

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/ai-image-batch-runner/scripts"
sys.path.insert(0, str(SCRIPTS))
import run_image_batch as generate
import run_image_edit_batch as edit

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
OTHER_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGP4/x8AAwAB//wl3FEAAAAASUVORK5CYII="
)
BASE = "https://www.xingtudeep.cloud/v1/images/"
JOB = "imgjob_" + "a" * 32
KEY = "offline-only-mock-key"
PRIVATE = "simulated-sensitive-value"
LINK = "https://files.example.com/image.png?token=" + PRIVATE


def receipt(status, code=200, job=JOB):
    body = dict(id=job, status=status, charge_state="charged_or_possible",
                request_id="igw_" + "b" * 32, status_url=LINK)
    if status == "succeeded":
        body.update(data=[{"url": LINK}], server_timing={"upstream_ms": 25000, "process_ms": 1200})
    elif status in ("failed", "unknown", "expired"):
        body["error"] = {"message": PRIVATE}
    response = io.BytesIO(json.dumps(body).encode())
    response.status = code
    return response


def error(code):
    return HTTPError(LINK, code, PRIVATE, {}, io.BytesIO(PRIVATE.encode()))


def order(req):
    return dict((k.lower(), v) for k, v in req.header_items()).get("idempotency-key")


def exhausted_poll():
    # One original GET and two bounded retries must all fail before manual recovery.
    return [TimeoutError(PRIVATE) for _ in range(3)]


class RecoveryTests(unittest.TestCase):
    def setup_case(self, command, count=1):
        workspace = tempfile.TemporaryDirectory()
        self.addCleanup(workspace.cleanup)
        root = Path(workspace.name)
        self.command = command
        self.output = root / "outputs"
        self.target = self.output / "0.png"
        self.report = self.output / "batch-results.json"
        self.kind = "edits" if command is edit else "generations"
        self.manifest = root / "jobs.tsv"
        (root / "prompt.txt").write_text(PRIVATE, encoding="utf-8")
        (root / "ref.png").write_bytes(PNG)
        prefix = "prompt.txt\tref.png\t" if command is edit else "prompt.txt\t"
        self.manifest.write_text("".join(f"{prefix}{i}.png\n" for i in range(count)), encoding="utf-8")

    def invoke(self, api, *flags, downloads=(), success=False):
        args = [self.command.__file__, "--manifest", str(self.manifest), "--out-dir", str(self.output),
                "--env-file", str(self.output.parent / "missing.env"), "--concurrency", "1", "--async", *flags]
        log = io.StringIO()
        with patch.dict(os.environ, {"XINGTU_IMAGE_API_KEY": KEY}, clear=True), patch.object(sys, "argv", args), \
                patch("urllib.request.urlopen", side_effect=api) as http, \
                patch("async_jobs.open_poll", http), \
                patch("image_delivery.open_download", side_effect=downloads) as download, \
                patch("time.sleep"), patch("socket.getaddrinfo", side_effect=AssertionError("network disabled")), \
                redirect_stdout(log), redirect_stderr(log), self.assertRaises(SystemExit) as exit_code:
            self.command.main()
        self.assertEqual(exit_code.exception.code, 0 if success else 1, log.getvalue())
        calls = [c.args[0] for c in http.call_args_list]
        self.assertEqual(len(calls), len(api), log.getvalue())
        self.assertEqual(download.call_count, len(downloads), log.getvalue())
        for req in calls:
            self.assertEqual(req.get_header("Authorization"), "Bearer " + KEY)
            if req.get_method() == "GET":
                self.assertIsNone(req.data)
        observed = log.getvalue().encode()
        for file in self.output.rglob("*"):
            if file.is_file():
                observed += file.read_bytes()
        for value in (KEY, PRIVATE, "files.example.com"):
            self.assertNotIn(value.encode(), observed)
        return calls

    def test_poll_then_resume_completed_output_offline(self):
        for command in (generate, edit):
            with self.subTest(command=command.__name__):
                self.setup_case(command)
                calls = self.invoke([receipt("queued", 202), receipt("running"), receipt("succeeded")],
                                    downloads=[io.BytesIO(PNG)], success=True)
                self.assertEqual([(r.get_method(), r.full_url) for r in calls],
                                 [("POST", BASE + self.kind + "/async")] + [("GET", BASE + "jobs/" + JOB)] * 2)
                self.assertEqual(str(uuid.UUID(order(calls[0]))), order(calls[0]))
                self.assertEqual(self.target.read_bytes(), PNG)
                row = json.loads(self.report.read_text(encoding="utf-8"))["results"][0]
                self.assertEqual((row["job_id"], row["upstream_ms"], row["process_ms"]), (JOB, 25000, 1200))
                self.invoke([], "--resume", success=True)

    def test_unknown_submission_recovers_by_original_order_even_after_404(self):
        for command in (generate, edit):
            with self.subTest(command=command.__name__):
                self.setup_case(command)
                post, = self.invoke([TimeoutError(PRIVATE)])
                self.assertEqual(post.get_method(), "POST")
                self.assertIsNotNone(order(post))
                for mode in ("--force", "--skip-existing"):
                    self.invoke([], mode)
                lookup, = self.invoke([error(404)], "--resume")
                self.assertEqual((lookup.get_method(), lookup.full_url, order(lookup)),
                                 ("GET", BASE + "jobs/lookup", order(post)))
                self.assertFalse(self.target.exists())
                self.invoke([], "--force")
                lookup, poll = self.invoke([receipt("running"), receipt("succeeded")], "--resume",
                                           downloads=[io.BytesIO(PNG)], success=True)
                self.assertEqual((lookup.get_method(), lookup.full_url, order(lookup)),
                                 ("GET", BASE + "jobs/lookup", order(post)))
                self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "jobs/" + JOB))
                self.assertEqual(self.target.read_bytes(), PNG)

    def test_download_failure_resumes_via_existing_job_without_reposting(self):
        for command in (generate, edit):
            with self.subTest(command=command.__name__):
                self.setup_case(command)
                self.invoke([receipt("succeeded", 202)], downloads=[TimeoutError(PRIVATE) for _ in range(4)])
                self.assertFalse(self.target.exists())
                self.invoke([], "--skip-existing")
                self.invoke([], "--force")
                poll, = self.invoke([receipt("succeeded")], "--resume", downloads=[io.BytesIO(PNG)], success=True)
                self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "jobs/" + JOB))
                self.assertEqual(self.target.read_bytes(), PNG)

    def test_interrupted_poll_fails_closed_for_terminal_or_mismatched_jobs(self):
        for job in (receipt("expired"), receipt("failed"), receipt("unknown"),
                    receipt("succeeded", job="imgjob_" + "c" * 32)):
            with self.subTest(job=job.getvalue()):
                self.setup_case(generate)
                calls = self.invoke([receipt("queued", 202), *exhausted_poll()])
                self.assertEqual([r.get_method() for r in calls], ["POST", "GET", "GET", "GET"])
                self.assertEqual(json.loads(self.report.read_bytes())["results"][0]["poll_retries"], 2)
                poll, = self.invoke([job], "--resume")
                self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "jobs/" + JOB))
                self.invoke([], "--skip-existing")
                self.invoke([], "--force")
                self.assertFalse(self.target.exists())

    def test_interrupted_force_replaces_only_an_unchanged_prior_image(self):
        for command in (generate, edit):
            with self.subTest(command=command.__name__):
                self.setup_case(command)
                self.invoke([receipt("succeeded", 202)], downloads=[io.BytesIO(PNG)], success=True)
                calls = self.invoke([receipt("queued", 202), *exhausted_poll()], "--force")
                self.assertEqual([r.get_method() for r in calls], ["POST", "GET", "GET", "GET"])
                self.assertEqual(self.target.read_bytes(), PNG)
                self.target.write_bytes(OTHER_PNG)
                self.invoke([], "--resume")
                self.assertEqual(self.target.read_bytes(), OTHER_PNG)
                self.target.write_bytes(PNG)
                poll, = self.invoke([receipt("succeeded")], "--resume", downloads=[io.BytesIO(OTHER_PNG)], success=True)
                self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "jobs/" + JOB))
                self.assertEqual(self.target.read_bytes(), OTHER_PNG)

    def test_resume_isolates_damaged_output_and_unstarted_rows(self):
        for command in (generate, edit):
            with self.subTest(command=command.__name__):
                self.setup_case(command, count=4)
                calls = self.invoke([receipt("succeeded", 202), receipt("running", 202), *exhausted_poll(),
                                     error(401)], downloads=[io.BytesIO(PNG)])
                self.assertEqual([r.get_method() for r in calls], ["POST", "POST", "GET", "GET", "GET", "POST"])
                self.target.write_bytes(b"")
                poll, lookup = self.invoke([receipt("succeeded"), error(404)], "--resume",
                                           downloads=[io.BytesIO(PNG)])
                self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "jobs/" + JOB))
                self.assertEqual((lookup.get_method(), lookup.full_url), ("GET", BASE + "jobs/lookup"))
                self.assertEqual(self.target.read_bytes(), b"")
                self.assertEqual((self.output / "1.png").read_bytes(), PNG)
                rows = json.loads(self.report.read_text(encoding="utf-8"))["results"]
                self.assertEqual([r["ok"] for r in rows], [False, True, False, False])
                self.assertTrue(rows[3]["not_submitted"])
                self.assertFalse((self.output / "3.png").exists())

    def test_submit_pending_cannot_add_jobs_or_repeat_ambiguous_or_completed_submissions(self):
        for command in (generate, edit):
            with self.subTest(command=command.__name__):
                self.setup_case(command, count=4)
                self.invoke([], "--submit-pending")
                self.invoke([receipt("succeeded", 202), TimeoutError(PRIVATE), error(401)],
                            downloads=[io.BytesIO(PNG)])
                original_report = self.report.read_bytes()
                original_manifest = self.manifest.read_text(encoding="utf-8")
                self.manifest.write_text(original_manifest + original_manifest.splitlines()[0].replace("0.png", "4.png"),
                                         encoding="utf-8")
                self.invoke([], "--submit-pending")
                self.manifest.write_text(original_manifest, encoding="utf-8")
                self.invoke([], "--submit-pending", "--size", "512x512")
                post, = self.invoke([receipt("succeeded", 202, job="imgjob_" + "d" * 32)], "--submit-pending",
                                    downloads=[io.BytesIO(OTHER_PNG)], success=True)
                self.assertEqual((post.get_method(), post.full_url), ("POST", BASE + self.kind + "/async"))
                self.assertEqual(self.report.read_bytes(), original_report)
                self.assertEqual(self.target.read_bytes(), PNG)
                self.assertFalse((self.output / "1.png").exists())
                self.assertFalse((self.output / "2.png").exists())
                self.assertEqual((self.output / "3.png").read_bytes(), OTHER_PNG)
                self.invoke([], "--submit-pending")

    def test_auth_failure_stops_queue_and_resume_never_submits_unstarted_items(self):
        for command in (generate, edit):
            for status in (401, 403):
                with self.subTest(command=command.__name__, status=status):
                    self.setup_case(command, count=8)
                    post, = self.invoke([error(status)])
                    self.assertEqual(post.get_method(), "POST")
                    report = json.loads(self.report.read_text(encoding="utf-8"))
                    self.assertEqual(report["failures"], 8)
                    self.assertEqual(sum(bool(r.get("not_submitted")) for r in report["results"]), 7)
                    lookup, = self.invoke([error(404)], "--resume")
                    self.assertEqual((lookup.get_method(), lookup.full_url, order(lookup)),
                                     ("GET", BASE + "jobs/lookup", order(post)))

    def test_retry_auth_failure_stops_dispatch_and_resume_preserves_attempts(self):
        self.setup_case(generate, count=2)
        calls = self.invoke([receipt("running", 202), error(502), error(403)])
        self.assertEqual([r.get_method() for r in calls], ["POST", "GET", "GET"])
        first, pending = json.loads(self.report.read_bytes())["results"]
        self.assertEqual((first["stage"], first["http_status"], first["poll_retries"]), ("poll", 403, 1))
        self.assertTrue(pending["not_submitted"])
        poll, = self.invoke([receipt("succeeded")], "--resume", downloads=[io.BytesIO(PNG)])
        self.assertEqual((poll.get_method(), poll.full_url), ("GET", BASE + "jobs/" + JOB))
        first, pending = json.loads(self.report.read_bytes())["results"]
        self.assertTrue(first["ok"])
        self.assertEqual(first["poll_retries"], 0)
        self.assertEqual(first["previous_attempts"][0]["poll_retries"], 1)
        self.assertTrue(pending["not_submitted"])


if __name__ == "__main__":
    unittest.main()
