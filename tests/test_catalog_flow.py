"""Run the merchant commands through the batch runner with an offline image gateway."""
import base64
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from email import policy
from email.parser import BytesParser
import io
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import zlib

from test_cli_recovery import BASE, KEY, PNG, order
from test_gemini import IMAGE, JPEG, response
from test_reference_reuse import EDIT, done
import catalog
import styles


def sample(shade):
    # Reuse the 1x1 grayscale + alpha PNG header and trailer with one distinct pixel.
    data = zlib.compress(bytes([0, shade, 255]))
    chunk = b"IDAT" + data
    return PNG[:33] + len(data).to_bytes(4, "big") + chunk + zlib.crc32(chunk).to_bytes(4, "big") + PNG[-12:]


def fields(request):
    header = ("Content-Type: " + request.get_header("Content-type") + "\r\n\r\n").encode()
    message = BytesParser(policy=policy.default).parsebytes(header + request.data)
    return {part.get_param("name", header="content-disposition"): part.get_payload(decode=True)
            for part in message.iter_parts()}


class CatalogFlowTests(unittest.TestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        home = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        stack.enter_context(patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}, clear=True))
        stack.enter_context(patch.object(Path, "home", return_value=home))
        for target in ("socket.getaddrinfo", "urllib.request.build_opener", "webbrowser.open", "image_vault.access"):
            stack.enter_context(patch(target, side_effect=AssertionError(target)))
        self.connect = stack.enter_context(patch("image_login.connect", return_value=KEY))
        self.configured = stack.enter_context(patch("image_login.configured", return_value=("config_file", KEY)))
        self.http = stack.enter_context(patch("urllib.request.urlopen"))
        stack.enter_context(patch("async_jobs.open_poll", self.http))
        self.download = stack.enter_context(patch("image_delivery.open_download", side_effect=self.deliver))
        self.services = (self.connect, self.configured, self.http, self.download)
        self.source = home / "本月 新品"
        self.source.mkdir()
        self.out = home / "广告成品"
        self.resume = ["--resume", "--out-dir", str(self.out)]
        self.args = ["--input-dir", str(self.source), "--out-dir", str(self.out), "--style", "黑金奢华"]
        self.look = "黑色背景，金色轮廓光"

    @staticmethod
    def deliver(url, timeout):
        # Return a different result for each original, independent of worker order.
        return io.BytesIO(sample(100 + int(url.split("&id=")[1])))

    def invoke(self, args, code=0):
        log = io.StringIO()
        with redirect_stdout(log), redirect_stderr(log):
            self.assertEqual(catalog.run(args), code, log.getvalue())
        self.assertNotIn(KEY, log.getvalue())
        return log.getvalue()

    def check_round(self, total, *, limit=True):
        previous = len(self.orders)
        new = {sample(i): i for i in range(previous + 1, total + 1)}
        for photo, index in new.items():
            (self.source / f"商品{index:02}.png").write_bytes(photo)
        for mock in self.services:
            mock.reset_mock()
        plan = json.loads(self.invoke(["--preview", *self.args]))
        self.assertEqual((plan["new_submissions"], plan["skipped"], plan["reference_transfers"],
                          plan["submitted"], len(plan["items"])), (len(new), previous, len(new), 0, total))
        if not previous:
            self.assertFalse(self.out.exists())
        for mock in self.services:
            mock.assert_not_called()

        self.http.side_effect = lambda req, timeout: done(new[fields(req)["image"]])
        limits = ["--max-images", str(len(new)), "--max-uploads", str(len(new))] if limit else []
        self.invoke(["--generate", *self.args, *limits])
        if not new:
            self.connect.assert_not_called()
            self.configured.assert_not_called()
        self.assertEqual(self.http.call_count, len(new))
        self.assertEqual(self.download.call_count, len(new))
        for call in self.http.call_args_list:
            req = call.args[0]
            self.assertEqual((req.get_method(), req.full_url), ("POST", EDIT))
            self.assertIsNotNone(order(req))
            self.orders.add(order(req))
            body = fields(req)
            self.assertIn(self.look, body["prompt"].decode())
            self.assertEqual(body["n"], b"1")
        self.assertEqual(len(self.orders), total)
        self.assertEqual(len(list(self.out.glob("*/*.png"))), total)
        for index in range(1, total + 1):
            stem = f"商品{index:02}"
            self.assertEqual((self.out / stem / f"{stem}.png").read_bytes(), sample(100 + index))

    def test_twenty_then_ten_then_repeat_and_rename(self):
        styles.save(styles.make("黑金奢华", self.look))
        self.orders = set()
        self.check_round(20)
        self.check_round(30)
        self.check_round(30, limit=False)
        (self.source / "商品01.png").rename(self.source / "新名称.png")
        self.check_round(30)

    def test_interrupted_submission_recovers_by_original_order_only(self):
        styles.save(styles.make("黑金奢华", self.look))
        (self.source / "腕表.png").write_bytes(PNG)
        self.http.side_effect = [TimeoutError(), done(1)]
        self.invoke(["--generate", *self.args, "--config-only"], code=1)
        self.http.assert_called_once()
        self.download.assert_not_called()
        self.invoke(self.resume)
        post, lookup = [call.args[0] for call in self.http.call_args_list]
        self.assertEqual((post.get_method(), post.full_url), ("POST", EDIT))
        self.assertIsNotNone(order(post))
        self.assertEqual((lookup.get_method(), lookup.full_url, order(lookup)),
                         ("GET", BASE + "jobs/lookup", order(post)))
        self.connect.assert_not_called()
        self.assertEqual(self.configured.call_count, 2)
        for call in self.configured.call_args_list:
            self.assertTrue(call.kwargs["config_only"])
        self.assertEqual((self.out / "腕表/腕表.png").read_bytes(), sample(101))

    def test_nano_uses_saved_spec_and_current_product(self):
        styles.save(styles.make("黑金奢华", self.look, styles.NANO, size="2K", aspect_ratio="3:2"))
        (self.source / "香水.png").write_bytes(PNG)
        self.http.side_effect = [response(IMAGE)]
        self.invoke(["--generate", *self.args, "--existing-only"])
        self.http.assert_called_once()
        self.connect.assert_called_once()
        self.assertFalse(self.connect.call_args.kwargs["login"])
        req = self.http.call_args.args[0]
        self.assertEqual(req.get_method(), "POST")
        body = json.loads(req.data)
        prompt, photo = body["contents"][0]["parts"]
        self.assertIn(self.look, prompt["text"])
        self.assertEqual(base64.b64decode(photo["inlineData"]["data"]), PNG)
        self.assertEqual(body["generationConfig"]["imageConfig"], {"imageSize": "2K", "aspectRatio": "3:2"})
        self.assertEqual((self.out / "香水/香水.jpg").read_bytes(), JPEG)


if __name__ == "__main__":
    unittest.main()
