"""Run the actual direct command and device flow with a fake browser, vault and gateway."""
from __future__ import annotations

import base64
from contextlib import ExitStack, redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from test_cli_recovery import PNG, OTHER_PNG, BASE
from test_reference_reuse import upload, done
from test_gemini import IMAGE, response
import create
import image_login as login
import image_vault
import provider_config


class ImageDeviceTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        self.home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.dest = self.home / "成品"
        self.photo = self.home / "参考 外套.png"
        self.photo.write_bytes(PNG)
        self.output = io.StringIO()
        stack.enter_context(redirect_stdout(self.output))
        stack.enter_context(redirect_stderr(self.output))
        stack.enter_context(patch.object(Path, "home", return_value=self.home))
        stack.enter_context(patch.dict(os.environ, {}, clear=True))
        stack.enter_context(patch("socket.getaddrinfo", side_effect=AssertionError("network disabled")))
        stack.enter_context(patch("platform.system", return_value="Windows"))
        self.browser = stack.enter_context(patch("webbrowser.open"))
        self.opener = stack.enter_context(patch("urllib.request.build_opener"))
        self.transport = self.opener.return_value.open
        self.post = stack.enter_context(patch("urllib.request.urlopen"))
        self.download = stack.enter_context(patch("image_delivery.open_download", side_effect=lambda url, timeout: io.BytesIO(PNG)))
        self.vault = {}
        self.storage = stack.enter_context(patch("image_vault.access", side_effect=self.store))
        self.sleep = stack.enter_context(patch.object(login.time, "sleep"))
        self.code = 'ABCD-EFGH'
        self.device = 'img_' + 'o' * 43
        self.key = login.PREFIX[login.SUN] + '7' * 64
        self.ticket = dict(device_code=self.device, user_code=self.code, interval=3, expires_in=600)
        self.receipt = dict(access_token=self.key, model=login.SUN, token_type="Bearer", scope="image-skill", key_id=22)
        self.apparel = ["--image", str(self.photo), "--apparel", "--brief", "保留浅卡其色与双排扣"]
        self.generate = ["--generate", "--out-dir", str(self.dest)]
        self.resume = ["--resume", "--out-dir", str(self.dest)]

    def store(self, model, action, key=None):
        if action == "read":
            return self.vault.get(model, "")
        if action == "set":
            self.vault[model] = key
            return
        if action == "clear":
            return self.vault.pop(model, None)
        self.fail("Unknown operation")

    def auth(self, *responses):
        def as_http(data):
            if isinstance(data, BaseException):
                return data
            raw = io.BytesIO(json.dumps(data).encode())
            if "error" in data:
                return urllib.error.HTTPError("url", 400, "", {}, raw)
            raw.status = 200
            return raw
        self.transport.side_effect = [as_http(r) for r in responses]

    def assert_private(self, *more):
        text = self.output.getvalue().encode() + b"".join(p.read_bytes() for p in self.home.rglob("*") if p.is_file())
        for value in (self.device, self.key, *more):
            self.assertNotIn(value.encode(), text)

    def test_windows_apparel_one_consent_one_upload_four_orders_and_no_repeat(self):
        self.auth(self.ticket, {"error": "authorization_pending"}, self.receipt)
        def service(req, timeout):
            self.assertEqual("Bearer " + self.key, req.get_header("Authorization"))
            self.assertTrue(self.vault.get(login.SUN))
            if req.full_url == BASE + "uploads":
                self.assertEqual(req.data, PNG)
                return upload(PNG)
            self.assertEqual(BASE + "edits/async", req.full_url)
            p = json.loads(req.data)
            self.assertEqual([p["model"], p["size"], p["quality"], p["output_format"], p["n"]],
                             [login.SUN, "2048x3072", "high", "png", 1])
            self.assertIn("浅卡其", p["prompt"])
            self.assertIn("image_refs", p)
            return done(self.post.call_count)
        self.post.side_effect = service
        self.assertEqual(0, create.run(self.generate + self.apparel))
        self.assertEqual(self.post.call_count, 5)
        orders = [c.args[0].get_header("Idempotency-key") for c in self.post.call_args_list[1:]]
        self.assertEqual(len(set(orders)), 4)
        self.assertNotIn(None, orders)
        expected = ["flatlay", "hanging", "lifestyle", "model"]
        self.assertEqual(sorted(p.stem for p in self.dest.glob("*.png")), expected)
        self.browser.assert_called_once_with(login.ORIGIN + "/oauth/image-skill/authorize?user_code=" + self.code, new=2)
        self.assertIn(self.code, self.output.getvalue())
        self.assertNotIn("授权提交", self.output.getvalue())
        calls = [c.args[0] for c in self.transport.call_args_list]
        self.assertEqual([c.full_url for c in calls], [login.ORIGIN + "/api/v1/image-skill/" + s for s in ("device", "token", "token")])
        start, token, again = [json.loads(c.data) for c in calls]
        self.assertEqual(token, again)
        self.assertEqual(start["model"], login.SUN)
        self.assertEqual(start["device_name"], "Windows")
        self.assertEqual(start["code_challenge_method"], "S256")
        challenge = base64.urlsafe_b64encode(hashlib.sha256(token["code_verifier"].encode()).digest()).decode().rstrip("=")
        self.assertEqual(challenge, start["code_challenge"])
        self.assertEqual(token["device_code"], self.device)
        self.assertEqual(token["grant_type"], login.GRANT)
        self.assertTrue(all(isinstance(c.args[0], login.NoRedirect) for c in self.opener.call_args_list))
        report = json.loads((self.dest / "batch-results.json").read_bytes())
        self.assertEqual(report["failures"], 0)
        for k in ("preflight_seconds", "connection_seconds", "first_submit_seconds", "first_ready_seconds"):
            self.assertGreaterEqual(report[k], 0)
        self.assertLessEqual(report["first_submit_seconds"], report["first_ready_seconds"] + 0.001)
        self.assert_private(token["code_verifier"], "ref_private.first", "files.example.com")
        with self.assertRaisesRegex(RuntimeError, "目录已存在"):
            create.run(self.generate + self.apparel)
        self.assertEqual(create.run(self.resume), 0)
        self.assertEqual(self.post.call_count, 5)
        self.assertEqual(self.transport.call_count, 3)
        self.assertEqual(report, json.loads((self.dest / "batch-results.json").read_bytes()))
        self.assertNotIn("first_submit_seconds", json.loads((self.dest / "resume-results.json").read_bytes()))

    def test_cached_or_manual_login_and_nano_never_mix(self):
        self.vault[login.SUN] = self.key
        os.environ.update(OPENAI_API_KEY="unrelated", OPENAI_BASE_URL="https://example.invalid", DYOPS_API_KEY="other")
        self.post.side_effect = [done(1), response(IMAGE)]
        self.assertEqual(create.run(self.generate + ["--prompt", "一张竖版茶海报"]), 0)
        self.assertEqual(self.post.call_args.args[0].get_header("Authorization"), "Bearer " + self.key)
        nano = login.PREFIX[login.NANO] + '4' * 64
        self.auth(self.ticket, dict(self.receipt, access_token=nano, model=login.NANO))
        second = self.home / "nano"
        self.assertEqual(create.run(["--generate", "--out-dir", str(second), "--model", login.NANO, "--size", "4K",
                                    "--aspect-ratio", "2:3", "--prompt", "竖版海报"]), 0)
        req = self.post.call_args.args[0]
        self.assertEqual(req.get_header("X-goog-api-key"), nano)
        self.assertEqual(json.loads(req.data)["generationConfig"]["imageConfig"], {"imageSize": "4K", "aspectRatio": "2:3"})
        self.assertEqual(len(list(second.glob("*.jpg"))), 1)
        self.browser.assert_called_once()
        self.assertEqual(self.vault, {login.SUN: self.key, login.NANO: nano})
        os.environ[provider_config.XINGTU_KEY] = "existing"
        self.assertEqual(login.connect(login.SUN, self.home / "missing"), "existing")
        self.assert_private(nano, "unrelated")

    def test_free_preview_no_credentials_no_network_no_output(self):
        with patch("image_login.manual", side_effect=AssertionError("read private config")):
            self.assertEqual(create.run(["--preview", "--out-dir", str(self.dest)] + self.apparel), 0)
        report = json.loads(self.output.getvalue())
        self.assertEqual((report["count"], report["submitted"], report["temporary_uploads"]), (4, 0, 1))
        self.assertFalse(self.dest.exists())
        self.storage.assert_not_called()
        self.post.assert_not_called()
        self.transport.assert_not_called()
        self.browser.assert_not_called()

    def test_bad_input_or_task_mode_cannot_authorize(self):
        for flags in ([], ["--prompt", "a"], self.generate + ["--apparel"], self.generate + self.apparel + ["--prompt", "extra"],
                      self.generate + ["--prompt", "abc", "--quality", "max", "--model", login.NANO],
                      self.generate + self.apparel + ["--aspect-ratio", "2:3"], self.resume + ["--generate"]):
            with self.assertRaises(SystemExit):
                create.run(flags)
        self.photo.write_bytes(b"not an image")
        with self.assertRaises((ValueError, RuntimeError)):
            create.run(self.generate + self.apparel)
        self.storage.assert_not_called()
        self.transport.assert_not_called()
        self.post.assert_not_called()

    def test_invalid_or_interrupted_connection_never_submits(self):
        for i, bad in enumerate([{"error": "access_denied"}, {"error": "expired_token"}, TimeoutError(),
                                 dict(self.receipt, scope="dyops"), dict(self.receipt, model=login.NANO),
                                 dict(self.receipt, access_token="unrelated"), dict(self.receipt, key_id=0)]):
            self.auth(self.ticket, bad)
            with self.assertRaises(RuntimeError):
                create.run(["--generate", "--out-dir", str(self.home / str(i)), "--prompt", "一张海报"])
            self.assertFalse(self.vault)
        self.assertEqual(self.transport.call_count, 14)
        self.post.assert_not_called()
        self.assert_private()

    def test_flatlay_frames_the_whole_item_without_inventing_garment_parts(self):
        for i, brief in enumerate(("黑白灰格纹无袖连衣裙", "浅蓝色阔腿裤", "浅卡其色双排扣风衣")):
            dest = self.home / f"试样-{i}"
            args = create.parse(["--generate", "--out-dir", str(dest), "--apparel",
                                 "--image", str(self.photo), "--brief", brief])
            create.prepare(args, dest)
            prompt = (dest / "flatlay.txt").read_text(encoding="utf-8")
            self.assertIn(brief, prompt)
            self.assertIn("最宽处", prompt)
            self.assertIn("四边", prompt)
            self.assertNotRegex(prompt, "门襟|袖型|领口|下摆")
            self.assertNotIn("最宽处", (dest / "model.txt").read_text(encoding="utf-8"))
        self.storage.assert_not_called()
        self.post.assert_not_called()

    def test_reference_429_offers_one_action_without_claiming_a_specific_cause(self):
        self.vault[login.SUN] = self.key
        self.post.side_effect = urllib.error.HTTPError(
            BASE + "uploads", 429, "busy", {"Retry-After": "10"}, io.BytesIO())
        self.assertEqual(1, create.run(self.generate + self.apparel))
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[0].full_url, BASE + "uploads")
        self.browser.assert_not_called()
        text = self.output.getvalue()
        self.assertEqual(text.count(login.MANAGE), 1)
        self.assertIn("限流", text)
        self.assertIn("额度", text)
        report = json.loads((self.dest / "batch-results.json").read_bytes())
        self.assertTrue(all(r["not_submitted"] for r in report["results"]))
        self.assert_private()

    def test_invalid_code_unsafe_redirect_and_vault_failure(self):
        self.auth(dict(self.ticket, user_code="bad&redirect=other"))
        with self.assertRaises(RuntimeError):
            login.authorize(login.SUN)
        self.browser.assert_not_called()
        with self.assertRaises(RuntimeError):
            login.NoRedirect().redirect_request(None, None, 301, "go", {}, "https://example.invalid")
        self.auth(self.ticket, self.receipt)
        self.storage.side_effect = ["", RuntimeError("locked")]
        with self.assertRaisesRegex(RuntimeError, "凭据库保存失败"):
            create.run(self.generate + self.apparel)
        self.post.assert_not_called()
        self.assert_private()

    def test_input_changed_during_login_is_never_uploaded(self):
        self.auth(self.ticket, self.receipt)
        self.browser.side_effect = lambda *a, **k: self.photo.write_bytes(b"changed")
        self.assertEqual(create.run(self.generate + self.apparel), 1)
        self.post.assert_not_called()

    def test_interrupt_preserves_order_and_resume_cannot_repost(self):
        self.vault[login.SUN] = self.key
        self.post.side_effect = TimeoutError()
        self.assertEqual(create.run(self.generate + ["--prompt", "静物"]), 1)
        self.post.assert_called_once()
        self.vault.clear()
        with self.assertRaisesRegex(RuntimeError, "原订单"):
            create.run(self.resume)
        self.browser.assert_not_called()
        self.post.assert_called_once()
        self.vault[login.SUN] = self.key
        self.post.side_effect = [done(9)]
        self.assertEqual(create.run(self.resume), 0)
        original, lookup = [c.args[0] for c in self.post.call_args_list]
        self.assertEqual(lookup.get_method(), "GET")
        self.assertEqual(lookup.full_url, BASE + "jobs/lookup")
        self.assertEqual(lookup.get_header("Idempotency-key"), original.get_header("Idempotency-key"))
        self.assert_private()

    def test_retry_after_explicit_denial_exact_inputs_only(self):
        self.auth(self.ticket, {"error": "access_denied"})
        argv = self.generate + self.apparel
        with self.assertRaisesRegex(RuntimeError, "拒绝"):
            create.run(argv)
        self.assertTrue((self.dest / "waiting.json").exists())
        with self.assertRaisesRegex(RuntimeError, "未提交"):
            create.run(self.resume)
        with self.assertRaisesRegex(RuntimeError, "目录已存在"):
            create.run(argv + ["--size", "1024x1024"])
        self.photo.write_bytes(OTHER_PNG)
        with self.assertRaisesRegex(RuntimeError, "目录已存在"):
            create.run(argv)
        self.post.assert_not_called()
        self.browser.assert_called_once()
        self.photo.write_bytes(PNG)
        self.auth(self.ticket, self.receipt)
        self.post.side_effect = [upload(PNG)] + [done(i) for i in range(1, 5)]
        self.assertEqual(create.run(argv), 0)
        self.assertFalse((self.dest / "waiting.json").exists())
        self.assertEqual(self.browser.call_count, 2)
        with self.assertRaisesRegex(RuntimeError, "目录已存在"):
            create.run(argv)
        self.assertEqual(self.post.call_count, 5)

    def test_cached_key_cannot_override_legacy_selected_provider(self):
        login.directory(login.SUN).mkdir(parents=True)
        self.vault[login.SUN] = self.key
        cfg = self.home / "explicit.env"
        cfg.write_text("OPENAI_BASE_URL=https://custom.invalid/api\nOPENAI_API_KEY=example\n")
        cfg.chmod(0o600)
        self.assertEqual(provider_config.provider_credentials(cfg), ("https://custom.invalid/api", "example"))
        self.storage.assert_not_called()
        self.assertEqual(provider_config.provider_credentials(self.home / "empty.env"), (provider_config.XINGTU_BASE_URL, self.key))
        self.assertEqual(login.connect(login.SUN, cfg), self.key)
        self.assertFalse(self.transport.called)

    def test_phone_reference_checks_transfer_count_before_login(self):
        from test_gemini import JPEG
        data = bytearray(JPEG)
        # Synthetic frame dimensions; no image is decoded or sent to a real service.
        index = next(i for i in range(len(data)-1) if data[i:i+2] in (b"\xff\xc0", b"\xff\xc2"))
        data[index+5:index+9] = bytes.fromhex("0fc00bd0")  # 4032 x 3024
        self.assertFalse(create.reusable(bytes(data), "jpeg"))
        phone = self.home / "phone.jpg"
        phone.write_bytes(data)
        flags = ["--image", str(phone), "--apparel"]
        for limit in (0, 1, 3):
            with self.assertRaisesRegex(RuntimeError, "超出限定"):
                create.run(self.generate + flags + ["--max-uploads", str(limit)])
        self.storage.assert_not_called()
        self.transport.assert_not_called()
        self.post.assert_not_called()
        self.assertFalse(self.dest.exists())
        self.assertEqual(create.run(["--preview"] + flags), 0)
        preview = json.loads(self.output.getvalue())
        self.assertEqual(preview["temporary_uploads"], 0)
        self.assertNotIn("plan_id", preview)
        self.assertTrue(create.reusable(PNG, "png"))
        self.assertFalse(create.reusable(PNG[:16] + (8193).to_bytes(4, "big") + PNG[20:], "png"))
        self.assertFalse(create.reusable(PNG + bytes(create.MAX_REFERENCE), "png"))
        sample = Path(create.__file__).parents[1] / "examples/gallery/tartan-dress.webp"
        self.assertTrue(create.reusable(sample.read_bytes(), "webp"))

    def test_access_error_does_not_trigger_paid_replay_or_reconnect(self):
        self.vault[login.SUN] = self.key
        self.post.side_effect = urllib.error.HTTPError("url", 401, "expired", {}, io.BytesIO(self.key.encode()))
        self.assertEqual(create.run(self.generate + ["--prompt", "海边的晨光"]), 1)
        self.post.assert_called_once()
        self.browser.assert_not_called()
        self.transport.assert_not_called()
        self.assertIn(login.MANAGE, self.output.getvalue())
        self.assert_private()

    def test_device_reconnect_status_and_local_logout_are_separate_from_orders(self):
        def action(name):
            with patch.object(sys, "argv", ["image_login.py", name]):
                login.main()

        self.vault[login.SUN] = self.key
        action("status")
        action("login")
        self.browser.assert_not_called()
        self.transport.assert_not_called()
        self.auth(self.ticket, {"error": "access_denied"})
        with self.assertRaisesRegex(RuntimeError, "拒绝"):
            action("reconnect")
        self.assertEqual(self.vault[login.SUN], self.key)
        replacement = login.PREFIX[login.SUN] + 'a' * 64
        self.auth(self.ticket, dict(self.receipt, access_token=replacement))
        action("reconnect")
        self.assertEqual(self.vault[login.SUN], replacement)
        os.environ[provider_config.XINGTU_KEY] = "manual-config"
        with self.assertRaisesRegex(RuntimeError, "手动配置"):
            action("reconnect")
        action("logout")
        self.assertNotIn(login.SUN, self.vault)
        self.assertEqual(os.environ[provider_config.XINGTU_KEY], "manual-config")
        self.assertEqual(self.browser.call_count, 2)
        self.assertEqual(self.transport.call_count, 4)
        self.post.assert_not_called()
        self.assert_private(replacement, "manual-config")

    def test_authorization_expires_without_waiting_or_dispatching_an_order(self):
        self.auth(dict(self.ticket, expires_in=2, interval=3))
        with self.assertRaisesRegex(RuntimeError, "超时"):
            create.run(self.generate + self.apparel)
        self.assertTrue((self.dest / "waiting.json").exists())
        self.sleep.assert_not_called()
        self.transport.assert_called_once()
        self.post.assert_not_called()
        self.assert_private()

    def test_windows_vault_adapter_uses_model_namespace(self):
        # Exercise ctypes record layout, including pointer handling, with an in-memory DLL.
        import ctypes
        target = image_vault.PRODUCT_NAME + "/" + login.SUN
        saved = {}

        def write(ptr, flags):
            entry = ctypes.cast(ptr, ctypes.POINTER(image_vault.Credential)).contents
            self.assertEqual(flags, 0)
            self.assertEqual(entry.persist, image_vault.LOCAL_MACHINE)
            saved[entry.target] = ctypes.string_at(entry.blob, entry.size)
            return 1

        raw = (ctypes.c_ubyte * len(self.key)).from_buffer_copy(self.key.encode())
        original = image_vault.Credential(size=len(raw), blob=raw)

        def read(name, kind, flags, out):
            self.assertEqual(name, target + "/" + login.ORIGIN)
            ctypes.cast(out, ctypes.POINTER(ctypes.POINTER(image_vault.Credential)))[0] = ctypes.pointer(original)
            return 1

        with patch("image_vault.library") as dll:
            dll.return_value.CredWriteW.side_effect = write
            dll.return_value.CredReadW.side_effect = read
            image_vault.store(self.key, target)
            self.assertEqual(saved[target + "/" + login.ORIGIN], self.key.encode())
            self.assertEqual(image_vault.read(target), self.key)
            dll.return_value.CredFree.assert_called_once()
            image_vault.clear(target)
            dll.return_value.CredDeleteW.assert_called_once_with(target + "/" + login.ORIGIN, 1, 0)
        self.assert_private()


if __name__ == "__main__":
    unittest.main()
