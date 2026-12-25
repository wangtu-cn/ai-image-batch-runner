"""Exercise both public commands with a simulated native Xingtu response."""
from __future__ import annotations

import base64
from contextlib import redirect_stdout, redirect_stderr
from http.client import IncompleteRead
import io
import json
import os
from pathlib import Path
import socket
import ssl
import sys
from urllib.error import URLError
import tempfile
import unittest
from unittest.mock import patch

from test_delivery import SCRIPTS, PNG, KEY, http_error
import batch_runner as runner
import gemini_image as gemini
import provider_config as config

JPEG = (SCRIPTS.parent / "examples/gallery/previews/01-tide.jpg").read_bytes()
IMAGE = {"inlineData": {"mimeType": "image/jpeg", "data": base64.b64encode(JPEG).decode()}}


def response(*parts):
    return io.BytesIO(json.dumps({"candidates": [{"content": {"parts": parts}}]}).encode())


class GeminiTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.tsv = self.root / "jobs.tsv"
        self.out = self.root / "out"
        self.tsv.write_text("p.txt\timage.jpg\n")
        (self.root / "p.txt").write_text("private-prompt")
        self.log = io.StringIO()
        env = patch.dict(os.environ, {config.GEMINI_KEY: KEY, config.XINGTU_KEY: "other"}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        post = patch("urllib.request.urlopen", side_effect=AssertionError("unexpected request"))
        self.post = post.start()
        self.addCleanup(post.stop)

    def run_cli(self, *options, edit=False, code=0):
        stdout = io.StringIO()
        argv = ["run", "--manifest", str(self.tsv), "--out-dir", str(self.out), "--model", gemini.MODEL, *options]
        with redirect_stdout(stdout), redirect_stderr(self.log), patch.object(sys, "argv", argv), \
                self.assertRaises(SystemExit) as stopped:
            runner.run(edit=edit)
        self.assertEqual(stopped.exception.code, code, self.log.getvalue())
        self.assertNotIn(KEY, self.log.getvalue() + stdout.getvalue())
        if code == 0 and "--preview" in options:
            return json.loads(stdout.getvalue())
        if code in (0, 1) and (self.out / "batch-results.json").exists():
            text = (self.out / "batch-results.json").read_text(encoding="utf-8")
            self.assertNotIn(KEY, text)
            self.assertNotIn("private-prompt", text)
            return json.loads(text)

    def test_bundled_previews_without_key_or_network(self):
        with patch.object(runner, "gemini_credentials", side_effect=AssertionError("key access")):
            for edit, filename in [(False, "gemini.tsv"), (True, "gemini-edit.tsv")]:
                self.tsv = SCRIPTS.parent / "examples" / filename
                for size in ("1K", "2K", "4K", "8K"):
                    plan = self.run_cli("--size", size, "--aspect-ratio", "2:3", "--preview", edit=edit)
                    self.assertEqual((plan["new_submissions"], plan["submitted"]), (1, 0))
                    self.assertEqual((plan["size"], plan["aspect_ratio"]), (size, "2:3"))
                    self.assertIsNone(plan["cost"]["estimated_total_usd"])
                    self.assertFalse(plan["asynchronous"])
            self.assertFalse(self.out.exists())
            self.post.assert_not_called()

    def test_native_request_and_local_resume(self):
        plan = self.run_cli("--preview")
        self.post.side_effect = [response({"text": "ignored"}, dict(IMAGE, thought=True), IMAGE)]
        result = self.run_cli("--expect-plan", plan["plan_id"])
        request = self.post.call_args.args[0]
        self.assertEqual(request.full_url, "https://www.xingtudeep.cloud/v1beta/models/gemini-nano-banana-3:generateContent")
        self.assertEqual(request.get_method(), "POST")
        self.assertEqual(request.unredirected_hdrs, {"X-goog-api-key": KEY})
        self.assertEqual(json.loads(request.data), {
            "contents": [{"role": "user", "parts": [{"text": "private-prompt"}]}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                 "imageConfig": {"imageSize": "1K", "aspectRatio": "1:1"}}})
        item = result["results"][0]
        self.assertEqual(item["delivery"], "inlineData")
        self.assertEqual((item["image_width"], item["image_height"]), (720, 1037))
        self.assertEqual((self.out / "image.jpg").read_bytes(), JPEG)
        with patch.object(runner, "gemini_credentials", side_effect=AssertionError("unexpected key lookup")):
            self.assertTrue(self.run_cli("--resume")["results"][0]["skipped"])
        self.post.assert_called_once()

    def test_reference_json_and_snake_case(self):
        self.tsv.write_text("p.txt\tref.png\timage.jpeg\n")
        (self.root / "ref.png").write_bytes(PNG)
        self.post.side_effect = [response({"inline_data": {"mime_type": "image/jpeg",
                                                           "data": IMAGE["inlineData"]["data"]}})]
        self.run_cli("--size", "2k", "--aspect-ratio", "16:9", edit=True)
        request = self.post.call_args.args[0]
        self.assertEqual(request.get_header("Content-type"), "application/json")
        body = json.loads(request.data)
        inline = body["contents"][0]["parts"][1]["inlineData"]
        self.assertEqual(inline["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(inline["data"]), PNG)
        self.assertEqual(body["generationConfig"]["imageConfig"], {"imageSize": "2K", "aspectRatio": "16:9"})
        self.assertEqual((self.out / "image.jpeg").read_bytes(), JPEG)

    def test_plan_binds_ratio_size_and_reference(self):
        self.tsv.write_text("p.txt\tref.png\timage.jpg\n")
        ref = self.root / "ref.png"
        ref.write_bytes(PNG)
        approval = self.run_cli("--preview", edit=True)["plan_id"]
        for opts in [("--size", "8K"), ("--aspect-ratio", "9:16"), ()]:
            if not opts:
                ref.write_bytes((SCRIPTS.parent / "examples/gallery/orange.png").read_bytes())
            self.run_cli(*opts, "--expect-plan", approval, edit=True, code=1)
        self.assertEqual(self.log.getvalue().count("Plan changed"), 3)
        self.post.assert_not_called()

    def test_invalid_options_do_not_submit(self):
        for opts in [("--async",), ("--quality", "max"), ("--size", "1024x1024"),
                     ("--response-format", "url"), ("--aspect-ratio", "5:9"), ("--output-format", "png")]:
            self.run_cli(*opts, code=2)
        self.run_cli("--reuse-references", edit=True, code=2)
        self.run_cli("--image-field", "image", edit=True, code=2)
        self.run_cli("--preview", "--preview-base-url", "https://example.org/v1", code=1)
        self.tsv.write_text("p.txt\twrong.png\n")
        self.run_cli(code=1)
        self.assertFalse(self.out.exists())
        self.post.assert_not_called()

    def test_sync_unknown_does_not_retry_or_expose_body(self):
        self.post.side_effect = http_error(503)
        report = self.run_cli(code=1)
        self.assertEqual(report["results"][0]["http_status"], 503)
        self.run_cli(code=1)
        self.assertEqual(self.run_cli("--resume", code=1)["results"][0]["stage"], "verify")
        self.assertFalse((self.out / "image.jpg").exists())
        self.post.assert_called_once()

    def test_interrupted_transport_never_retries_or_logs_raw_errors(self):
        for kind, exc in [("timeout", URLError(socket.timeout(KEY))), ("dns", URLError(socket.gaierror(KEY))),
                          ("tls", ssl.SSLError(KEY)), ("connection", ConnectionResetError(KEY)),
                          ("unknown", ValueError(KEY))]:
            with self.subTest(kind=kind):
                self.out = self.root / kind
                self.post.reset_mock()
                self.post.side_effect = exc
                row = self.run_cli(code=1)["results"][0]
                self.assertEqual((row["interruption_phase"], row["interruption_kind"]), ("before_headers", kind))
                self.assertNotIn("http_status", row)
                self.assertFalse((self.out / "image.jpg").exists())
                self.assertEqual(self.run_cli("--resume", code=1)["results"][0]["stage"], "verify")
                self.post.assert_called_once()

    def test_interrupted_body_preserves_http_status_and_hides_partial_data(self):
        class Partial(io.BytesIO):
            status = 200

            def read(self):
                raise IncompleteRead(KEY.encode())

        self.post.side_effect = [Partial()]
        row = self.run_cli(code=1)["results"][0]
        self.assertEqual((row["http_status"], row["interruption_phase"], row["interruption_kind"]),
                         (200, "response_body", "incomplete_read"))
        self.assertNotIn("image_width", row)
        self.assertFalse((self.out / "image.jpg").exists())
        self.post.assert_called_once()

    def test_invalid_frame_size_cannot_be_reported_as_success(self):
        marker = JPEG.index(b"\xff\xc0") if b"\xff\xc0" in JPEG else JPEG.index(b"\xff\xc2")
        bad = JPEG[:marker+5] + b"\x00\x00" + JPEG[marker+7:]
        inline = {"mimeType": "image/jpeg", "data": base64.b64encode(bad).decode()}
        self.post.side_effect = [response({"inlineData": inline})]
        row = self.run_cli(code=1)["results"][0]
        self.assertEqual(row["stage"], "response")
        self.assertNotIn("image_height", row)
        self.assertFalse((self.out / "image.jpg").exists())
        self.post.assert_called_once()

    def test_fail_closed_for_invalid_responses(self):
        for bad in (response({"text": KEY}), response(IMAGE, IMAGE), response(dict(IMAGE, thought=True)),
                    response({"inlineData": {"data": "!!", "mimeType": "image/jpeg"}}),
                    response({"inlineData": {"data": IMAGE["inlineData"]["data"], "mimeType": "image/png"}}),
                    io.BytesIO(b'{"data":[{"url":"https://example.org"}]}')):
            with self.assertRaises(RuntimeError) as error:
                gemini.decode(bad.read(), {})
            self.assertNotIn(KEY, str(error.exception))

    def test_blocked_or_incomplete_response_never_publishes_an_image(self):
        for field, reason in [("finishReason", "SAFETY"), ("finish_reason", "IMAGE_SAFETY"),
                              ("finishReason", "MAX_TOKENS")]:
            doc = json.loads(response(IMAGE).read())
            doc["candidates"][0][field] = reason
            with self.assertRaises(RuntimeError):
                gemini.decode(json.dumps(doc), {})
        for metadata in ({"error": {"message": KEY}}, {"promptFeedback": {"blockReason": "SAFETY"}},
                         {"prompt_feedback": {"block_reason": "IMAGE_SAFETY"}}):
            with self.assertRaises(RuntimeError):
                gemini.decode(json.dumps(dict(json.loads(response(IMAGE).read()), **metadata)), {})
        self.post.side_effect = [io.BytesIO(json.dumps(doc).encode())]
        self.run_cli(code=1)
        self.assertFalse((self.out / "image.jpg").exists())
        with patch.object(runner, "gemini_credentials", side_effect=AssertionError("unexpected key lookup")):
            self.run_cli("--resume", code=1)
        self.post.assert_called_once()

    def test_separate_credentials_and_config_input_protection(self):
        del os.environ[config.GEMINI_KEY]
        os.environ["OPENAI_API_KEY"] = "other"
        with patch.object(Path, "home", return_value=self.root):
            self.run_cli(code=1)
            self.assertIn(config.GEMINI_KEY, self.log.getvalue())
            cfg = config.default_env_file(True)
            cfg.parent.mkdir()
            cfg.write_text(config.GEMINI_KEY + "=" + KEY)
            cfg.chmod(0o600)
            self.assertEqual(config.gemini_credentials(cfg)[1], KEY)
            self.tsv.write_text(f"{cfg}\timage.jpg\n")
            self.run_cli("--preview", code=1)
            self.assertIn("Private configuration", self.log.getvalue())
        self.post.assert_not_called()

    def test_check_model_only_gets_metadata(self):
        self.post.side_effect = [io.BytesIO(json.dumps({"name": "models/" + gemini.MODEL}).encode()),
                                 http_error(404)]
        with patch.object(sys, "argv", ["provider_config.py", "--gemini", "--check-model"]), \
                redirect_stdout(self.log), redirect_stderr(self.log):
            config.main()
            with self.assertRaises(SystemExit):
                config.main()
        self.assertIn("HTTP 404", self.log.getvalue())
        self.assertNotIn(KEY, self.log.getvalue())
        for invocation in self.post.call_args_list:
            req = invocation.args[0]
            self.assertEqual((req.get_method(), req.full_url), ("GET", gemini.MODEL_URL))
            self.assertEqual(req.unredirected_hdrs, {"X-goog-api-key": KEY})
