"""Verify opt-in reference sharing and billing boundaries with a fake Xingtu service."""
from __future__ import annotations

from collections import Counter
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timedelta, timezone
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from test_cli_recovery import BASE, KEY, LINK, OTHER_PNG, PNG, PRIVATE, edit, order

UPLOAD = BASE + "uploads"
EDIT = BASE + "edits/async"
REUSE = ("--async", "--reuse-references")
HANDLES = {PNG: "ref_private.first", OTHER_PNG: "ref_private.second"}


def reply(code, **payload):
    response = io.BytesIO(json.dumps(payload).encode())
    response.status = code
    return response


def upload(data):
    expires = datetime.now(timezone.utc) + timedelta(minutes=30)
    return reply(200, image_ref=HANDLES[data], bytes=len(data), expires_at=expires.isoformat())


def done(index):
    return reply(202, id=f"imgjob_{index:032x}", status="succeeded", charge_state="charged_or_possible",
                 data=[{"url": LINK + f"&id={index}"}])


class ReferenceReuseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.manifest = self.root / "edit.tsv"

    def plan(self, *images):
        lines = []
        for i, data in enumerate(images):
            (self.root / f"prompt{i}").write_text(f"{PRIVATE}-{i}", encoding="utf-8")
            (self.root / f"ref{i}.png").write_bytes(data)
            lines.append(f"prompt{i}\tref{i}.png\t{i}.png\n")
        self.manifest.write_text("".join(lines), encoding="utf-8")

    def invoke(self, service, *options, folder="out", expected=0, key=KEY, workers=4):
        dest = self.root / folder
        argv = [edit.__file__, "--manifest", str(self.manifest), "--out-dir", str(dest),
                "--env-file", str(self.root / "missing.env"), "--concurrency", str(workers), *options]

        def download(url, timeout):
            index = int(url.split("&id=")[1])
            return io.BytesIO(PNG if index % 2 == 0 else OTHER_PNG)

        log = io.StringIO()
        with patch.dict(os.environ, {"XINGTU_IMAGE_API_KEY": key}, clear=True), patch.object(sys, "argv", argv), \
                patch("urllib.request.urlopen", side_effect=service) as http, \
                patch("image_delivery.open_download", side_effect=download), \
                patch("socket.getaddrinfo", side_effect=AssertionError("network disabled")), \
                redirect_stdout(log), redirect_stderr(log), self.assertRaises(SystemExit) as stopped:
            edit.main()
        self.assertEqual(stopped.exception.code, expected, log.getvalue())
        calls = [c.args[0] for c in http.call_args_list]
        for req in calls:
            self.assertEqual(req.get_header("Authorization"), "Bearer " + key)
        stored = log.getvalue().encode() + b"".join(f.read_bytes() for f in dest.rglob("*") if f.is_file())
        for value in (key, PRIVATE, "files.example.com", *HANDLES.values()):
            self.assertNotIn(value.encode(), stored)
        return calls

    @staticmethod
    def success(req, timeout):
        if req.full_url == UPLOAD:
            return upload(req.data)
        if req.full_url == EDIT:
            payload = json.loads(req.data)
            index = int(payload["prompt"].rsplit("-", 1)[1])
            return done(index)
        raise AssertionError("Unexpected request")

    def test_parallel_duplicates_share_bytes_but_not_orders_or_outputs(self):
        # Each row uses a distinct filename. The reference and the delivered image vary independently.
        originals = [PNG, PNG, OTHER_PNG, OTHER_PNG]
        self.plan(*originals)
        calls = self.invoke(self.success, *REUSE)
        self.assertEqual(Counter(r.full_url for r in calls), {UPLOAD: 2, EDIT: 4})
        uploads = [r for r in calls if r.full_url == UPLOAD]
        self.assertCountEqual([r.data for r in uploads], list(HANDLES))
        for req in uploads:
            self.assertEqual(req.get_header("Content-type"), "image/png")
        edits = [r for r in calls if r.full_url == EDIT]
        self.assertTrue(all(order(r) for r in edits))
        self.assertEqual(len({order(r) for r in edits}), 4)
        for req in edits:
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.get_header("Content-type"), "application/json")
            data = json.loads(req.data)
            i = int(data["prompt"].rsplit("-", 1)[1])
            self.assertEqual(data["image_refs"], [HANDLES[originals[i]]])
            self.assertFalse({"image", "image[]", "images", "mask", "image_url"} & data.keys())
            self.assertEqual((self.root / "out" / f"{i}.png").read_bytes(), PNG if i % 2 == 0 else OTHER_PNG)
        rows = json.loads((self.root / "out" / "batch-results.json").read_bytes())["results"]
        self.assertEqual(sum(row["reference_reused"] for row in rows), 2)
        self.assertEqual(sum(row.get("reference_upload_bytes", 0) for row in rows), len(PNG) + len(OTHER_PNG))
        self.assertTrue(all(row["reference_bytes"] == len(originals[i]) for i, row in enumerate(rows)))
        self.assertFalse(self.invoke([], *REUSE, "--resume"))

    def test_unique_or_default_reference_stays_multipart(self):
        for i, (inputs, options) in enumerate([([PNG], REUSE), ([PNG, OTHER_PNG], REUSE),
                                               ([PNG, PNG], ("--async",))]):
            with self.subTest(case=i):
                self.plan(*inputs)
                calls = self.invoke([done(j) for j in range(len(inputs))], *options, folder=str(i), workers=1)
                self.assertEqual([r.full_url for r in calls], [EDIT] * len(inputs))
                for req, data in zip(calls, inputs):
                    self.assertIn("multipart/form-data", req.get_header("Content-type"))
                    self.assertIn(data, req.data)

    def test_no_cross_invocation_or_cross_account_reuse(self):
        self.plan(PNG, PNG)
        for i, key in enumerate([KEY, KEY, "second-mock-account"]):
            calls = self.invoke(self.success, *REUSE, folder=str(i), key=key)
            self.assertEqual(Counter(r.full_url for r in calls), {UPLOAD: 1, EDIT: 2})

    def test_invalid_upload_receipts_or_errors_never_submit_edits(self):
        self.plan(PNG, PNG)
        expired = datetime.now(timezone.utc) - timedelta(minutes=1)
        for i, outcome in enumerate([
            reply(200, image_ref=HANDLES[PNG], expires_at=expired.isoformat(), bytes=len(PNG)),
            reply(200, image_ref=LINK, expires_at="not-a-date", bytes=len(PNG)),
            HTTPError(LINK, 429, PRIVATE, {"Retry-After": "60"}, io.BytesIO(PRIVATE.encode())),
            TimeoutError(PRIVATE),
        ]):
            with self.subTest(case=i):
                calls = self.invoke([outcome], *REUSE, folder=str(i), expected=1)
                self.assertEqual([r.full_url for r in calls], [UPLOAD])
                rows = json.loads((self.root / str(i) / "batch-results.json").read_bytes())["results"]
                self.assertTrue(all(not r["ok"] and r["not_submitted"] for r in rows))
                self.assertFalse(self.invoke([], *REUSE, "--resume", folder=str(i), expected=1))
                self.assertFalse(list((self.root / str(i)).glob("*.png")))

    def test_expiry_between_rows_preserves_first_result_and_blocks_second_order(self):
        self.plan(PNG, PNG)
        with patch("reference_upload.time", wraps=time) as clock:
            clock.time.return_value = time.time()

            def expire_on_edit(req, timeout):
                if req.full_url == EDIT:
                    clock.time.return_value += 1801
                return self.success(req, timeout)

            calls = self.invoke(expire_on_edit, *REUSE, workers=1, expected=1)
        self.assertEqual([r.full_url for r in calls], [UPLOAD, EDIT])
        self.assertEqual((self.root / "out" / "0.png").read_bytes(), PNG)
        self.assertFalse((self.root / "out" / "1.png").exists())
        rows = json.loads((self.root / "out" / "batch-results.json").read_bytes())["results"]
        self.assertTrue(rows[0]["ok"])
        self.assertTrue(rows[1]["not_submitted"])
        self.assertFalse(self.invoke([], *REUSE, "--resume", expected=1))

    def test_malformed_receipt_isolated_to_its_own_reference(self):
        self.plan(PNG, OTHER_PNG, PNG, OTHER_PNG)

        def invalid_first(req, timeout):
            if req.full_url == UPLOAD and req.data == PNG:
                return reply(200, image_ref=LINK, expires_at="2100-01-01T00:00:00Z", bytes=len(PNG))
            return self.success(req, timeout)

        calls = self.invoke(invalid_first, *REUSE, expected=1)
        self.assertEqual(Counter(r.full_url for r in calls), {UPLOAD: 2, EDIT: 2})
        rows = json.loads((self.root / "out" / "batch-results.json").read_bytes())["results"]
        self.assertEqual([row["ok"] for row in rows], [False, True, False, True])
        for req in calls:
            if req.full_url == EDIT:
                self.assertEqual(json.loads(req.data)["image_refs"], [HANDLES[OTHER_PNG]])

    def test_upload_throttle_leaves_jobs_pending_for_explicit_approval(self):
        self.plan(PNG, PNG)
        error = HTTPError(LINK, 503, PRIVATE, {"Retry-After": "2"}, io.BytesIO(PRIVATE.encode()))
        calls = self.invoke([error], *REUSE, workers=1, expected=1)
        self.assertEqual([r.full_url for r in calls], [UPLOAD])
        rows = json.loads((self.root / "out" / "batch-results.json").read_bytes())["results"]
        self.assertEqual(rows[0]["retry_after_seconds"], 2)
        self.assertFalse(self.invoke([], *REUSE, "--resume", expected=1))
        retry = self.invoke(self.success, *REUSE, "--submit-pending")
        self.assertEqual(Counter(r.full_url for r in retry), {UPLOAD: 1, EDIT: 2})
        self.assertFalse(self.invoke([], *REUSE, "--submit-pending", expected=1))

    def test_mixed_batch_counts_only_rows_actually_being_submitted(self):
        self.plan(PNG, PNG, OTHER_PNG, OTHER_PNG)
        out = self.root / "out"
        out.mkdir()
        (out / "0.png").write_bytes(PNG)
        calls = self.invoke([done(1), upload(OTHER_PNG), done(2), done(3)], *REUSE, "--skip-existing", workers=1)
        self.assertEqual([r.full_url for r in calls], [EDIT, UPLOAD, EDIT, EDIT])
        self.assertIn("multipart/form-data", calls[0].get_header("Content-type"))
        self.assertEqual(calls[1].data, OTHER_PNG)
        for req in calls[2:]:
            self.assertEqual(json.loads(req.data)["image_refs"], [HANDLES[OTHER_PNG]])

    def test_recover_ambiguous_receipt_by_order_without_reupload(self):
        self.plan(PNG, PNG)
        initial = self.invoke([upload(PNG), TimeoutError(PRIVATE), done(1)], *REUSE, workers=1, expected=1)
        self.assertEqual([r.full_url for r in initial], [UPLOAD, EDIT, EDIT])
        self.assertNotEqual(order(initial[1]), order(initial[2]))
        calls = self.invoke([done(0)], *REUSE, "--resume")
        self.assertEqual([(r.get_method(), r.full_url, order(r)) for r in calls],
                         [("GET", BASE + "jobs/lookup", order(initial[1]))])
        self.assertEqual((self.root / "out" / "0.png").read_bytes(), PNG)
        self.assertEqual((self.root / "out" / "1.png").read_bytes(), OTHER_PNG)
        row = json.loads((self.root / "out" / "batch-results.json").read_bytes())["results"][0]
        self.assertEqual(row["reference_upload_bytes"], len(PNG))
        self.assertGreaterEqual(row["reference_upload_seconds"], 0)
        self.assertNotIn("submit_seconds", row)
        self.assertGreaterEqual(row["lookup_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
