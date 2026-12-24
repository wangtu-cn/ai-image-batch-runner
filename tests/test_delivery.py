"""Offline tests of the public generation and edit commands, including their reports."""
from __future__ import annotations

import base64
from contextlib import redirect_stderr, redirect_stdout
from email import policy
from email.parser import BytesParser
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import call, patch
from urllib.error import HTTPError, URLError

SCRIPTS = Path(__file__).resolve().parents[1] / "skills/ai-image-batch-runner/scripts"
sys.path.insert(0, str(SCRIPTS))
import run_image_batch as generate
import run_image_edit_batch as edit

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
)
KEY = "only-for-offline-testing"
LINK = "https://files.example.com/image.png?sig=mock-private%2Bvalue&time=123"
BODY = "private-error-body"
B64 = base64.b64encode(PNG).decode("ascii")


def http_error(status):
    return HTTPError(LINK, status, LINK, {}, io.BytesIO(f"{BODY} {LINK} {KEY}".encode()))


class DeliveryTests(unittest.TestCase):
    def invoke(self, module=generate, *, base=None, mode=None, item=None, downloads=None,
               api_error=None, skip=False, expected_exit=0):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            manifest = root / "manifest.tsv"
            output = root / "out"
            target = output / "sample.png"
            (root / "prompt.txt").write_text("offline prompt", encoding="utf-8")
            row = "prompt.txt\tsample.png"
            if module is edit:
                (root / "draft.png").write_bytes(PNG)
                row = "prompt.txt\tdraft.png\tsample.png"
            manifest.write_text(row + "\n", encoding="utf-8")
            args = [module.__file__, "--manifest", str(manifest), "--out-dir", str(output),
                    "--env-file", str(root / "missing.env")]
            if mode:
                args += ["--response-format", mode]
            if skip:
                args += ["--skip-existing"]
                output.mkdir()
                target.write_bytes(PNG)
            env = {"XINGTU_IMAGE_API_KEY": KEY} if not base else {
                "OPENAI_BASE_URL": base, "OPENAI_API_KEY": KEY
            }
            api_body = {"data": [item if item is not None else {"url": LINK}]}
            response = io.BytesIO(json.dumps(api_body).encode())
            logs = io.StringIO()
            with patch.dict(os.environ, env, clear=True), patch.object(sys, "argv", args), \
                    patch("urllib.request.urlopen", return_value=response, side_effect=api_error) as post, \
                    patch("image_delivery.open_download", side_effect=downloads or [io.BytesIO(PNG)]) as get, \
                    patch("time.sleep"), patch("socket.getaddrinfo", side_effect=AssertionError("DNS disabled")), \
                    redirect_stdout(logs), redirect_stderr(logs), self.assertRaises(SystemExit) as stopped:
                module.main()
            self.assertEqual(stopped.exception.code, expected_exit, logs.getvalue())
            self.assertEqual(post.call_count, 0 if skip else 1)
            report = (output / "batch-results.json").read_text(encoding="utf-8")
            for sensitive in (KEY, "mock-private", "files.example.com", BODY, B64):
                self.assertNotIn(sensitive, logs.getvalue() + report)
            row = json.loads(report)["results"][0]
            self.assertEqual(row["ok"], expected_exit == 0)
            if expected_exit:
                self.assertFalse(target.exists())
            else:
                self.assertEqual(target.read_bytes(), PNG)
            if skip:
                get.assert_not_called()
                self.assertTrue(row["skipped"])
                self.assertEqual(row["stage"], "skipped")
                return
            for metric in ("elapsed_seconds", "api_seconds", "download_seconds"):
                self.assertGreaterEqual(row[metric], 0)
            if expected_exit == 0:
                self.assertEqual(row["stage"], "complete")
                self.assertEqual(row["image_bytes"], len(PNG))
                self.assertGreater(row["api_response_bytes"], 0)
            self.assertEqual(row["download_attempts"], get.call_count)
            self.assertEqual(get.call_args_list, [call(LINK, timeout=180)] * get.call_count)
            request = post.call_args.args[0]
            self.assertEqual(request.get_method(), "POST")
            self.assertEqual(request.get_header("Authorization"), "Bearer " + KEY)
            if module is generate:
                self.assertTrue(request.full_url.endswith("/images/generations"))
                fields = json.loads(request.data)
            else:
                self.assertTrue(request.full_url.endswith("/images/edits"))
                header = ("Content-Type: " + request.get_header("Content-type") + "\r\n\r\n").encode()
                message = BytesParser(policy=policy.default).parsebytes(header + request.data)
                fields = {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
                          for part in message.iter_parts()}
                self.assertEqual(fields.pop("image"), PNG)
                fields = {k: v.decode() for k, v in fields.items()}
            self.assertEqual(fields["prompt"], "offline prompt")
            self.assertEqual(fields["output_format"], "png")
            return fields, row

    def test_xingtu_defaults_and_provider_compatibility(self):
        cases = [(None, None, "url"), ("https://xingtudeep.cloud/v1/", None, "url"),
                 ("https://www.xingtudeep.cloud.other.example/v1", None, None),
                 ("https://other.example/v1", "url", "url"),
                 (None, "omit", None), (None, "b64_json", "b64_json")]
        for module in (generate, edit):
            for base, mode, expected in cases:
                with self.subTest(module=module.__name__, base=base, mode=mode):
                    fields, row = self.invoke(module, base=base, mode=mode,
                                              item=None if expected == "url" else {"b64_json": B64})
                    if expected is None:
                        self.assertNotIn("response_format", fields)
                    else:
                        self.assertEqual(fields["response_format"], expected)
                    self.assertEqual(row["delivery"], "url" if expected == "url" else "b64_json")
                    self.assertEqual(row["download_attempts"], int(expected == "url"))

    def test_xingtu_still_accepts_inline_image(self):
        fields, row = self.invoke(item={"b64_json": B64})
        self.assertEqual(fields["response_format"], "url")
        self.assertEqual(row["delivery"], "b64_json")
        self.assertEqual(row["download_attempts"], 0)

    def test_recover_on_fourth_get_without_reposting(self):
        _, row = self.invoke(edit, downloads=[http_error(503), URLError(LINK),
                                             io.BytesIO(PNG[:-10]), io.BytesIO(PNG)])
        self.assertEqual(row["download_attempts"], 4)

    def test_failure_bounds_and_no_partial_output(self):
        for downloads in ([http_error(403)], [TimeoutError(LINK) for _ in range(4)],
                          [io.BytesIO(PNG[:-5]) for _ in range(4)]):
            with self.subTest(attempts=len(downloads)):
                _, row = self.invoke(downloads=downloads, expected_exit=1)
                self.assertEqual(row["download_attempts"], len(downloads))
                self.assertEqual(row["stage"], "download")

    def test_no_replay_on_billable_failure_or_unknown_outcome(self):
        for error in (http_error(424), http_error(500), TimeoutError(LINK)):
            with self.subTest(error=type(error).__name__):
                _, row = self.invoke(api_error=error, expected_exit=1)
                self.assertEqual(row["stage"], "api")
                self.assertEqual(row["download_attempts"], 0)

    def test_resume_does_not_submit(self):
        for module in (generate, edit):
            self.invoke(module, skip=True)


if __name__ == "__main__":
    unittest.main()
