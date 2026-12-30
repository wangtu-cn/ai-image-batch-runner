"""Catalog interruption and isolation checks, using the offline gateway fixture."""
import os
import unittest
from unittest.mock import patch

import test_catalog_flow as flow
from batch_state import journal_path, load_state
import catalog


class CatalogFailureTests(unittest.TestCase):
    # Reuse the gateway and temporary home without inheriting another test suite.
    deliver = staticmethod(flow.CatalogFlowTests.deliver)
    invoke = flow.CatalogFlowTests.invoke

    def setUp(self):
        flow.CatalogFlowTests.setUp(self)
        flow.styles.save(flow.styles.make("黑金奢华", self.look))
        self.photo = self.source / "A.png"
        self.photo.write_bytes(flow.sample(1))
        self.result = self.out / "A/A.png"
        self.generate = ["--generate", *self.args]
        self.http.side_effect = lambda req, timeout: flow.done(1)

    def rejected(self, args):
        before = self.http.call_count
        try:
            self.invoke(args, code=1)
        except (RuntimeError, ValueError):
            pass  # Local errors can also stop the command during preflight.
        self.assertEqual(self.http.call_count, before)

    def test_replacing_a_renamed_photo_does_not_create_a_second_order(self):
        self.invoke(self.generate)
        renamed = self.photo.rename(self.source / "B.png")
        self.invoke(self.generate)
        self.http.assert_called_once()
        renamed.write_bytes(flow.sample(2))
        self.rejected(self.generate)
        self.assertEqual(self.result.read_bytes(), flow.sample(101))
        self.assertFalse((self.out / "B/B.png").exists())

    def test_interrupted_project_write_allows_only_matching_unsubmitted_plan(self):
        journal = journal_path(self.result)
        write = catalog.write_json

        def disk_full(path, data):
            if path.name == "project.json" and journal.exists():
                raise OSError("disk full")
            write(path, data)

        with patch.object(catalog, "write_json", side_effect=disk_full), self.assertRaises(OSError):
            self.invoke(self.generate)
        self.assertEqual(load_state(journal)["phase"], "planned")
        self.http.assert_not_called()
        self.rejected([*self.generate, "--quality", "max"])
        self.invoke(self.generate)
        self.invoke(self.generate)
        self.http.assert_called_once()
        self.assertEqual(self.result.read_bytes(), flow.sample(101))

    def redirected_during_login(self, name):
        outside = self.out.parent / "unrelated"
        outside.mkdir()
        sentinel = outside / "project.json"
        sentinel.write_bytes(b"preserve me")
        target = self.out / name

        def redirect(*args, **kwargs):
            target.rename(self.out / "original")
            target.symlink_to(outside, target_is_directory=True)
            return flow.KEY

        self.connect.side_effect = redirect
        self.rejected(self.generate)
        self.connect.assert_called_once()
        self.assertEqual(sentinel.read_bytes(), b"preserve me")
        self.assertEqual(list(outside.iterdir()), [sentinel])

    @unittest.skipUnless(os.name == "posix", "symlink privileges")
    def test_redirected_catalog_cannot_replace_another_project(self):
        self.redirected_during_login(".catalog")

    @unittest.skipUnless(os.name == "posix", "symlink privileges")
    def test_redirected_product_cannot_write_an_external_journal(self):
        self.redirected_during_login("A")

    def test_missing_journal_does_not_block_other_lookup(self):
        (self.source / "B.png").write_bytes(flow.sample(2))
        self.http.side_effect = [TimeoutError(), TimeoutError()]
        self.invoke(self.generate, code=1)
        posts = [call.args[0] for call in self.http.call_args_list]
        self.assertEqual([req.get_method() for req in posts], ["POST", "POST"])
        original = next(flow.order(req) for req in posts if flow.fields(req)["image"] == flow.sample(2))
        self.assertIsNotNone(original)
        journal_path(self.result).unlink()
        self.http.reset_mock()
        self.http.side_effect = [flow.done(2)]
        self.invoke(self.resume, code=1)
        self.http.assert_called_once()
        lookup = self.http.call_args.args[0]
        self.assertEqual((lookup.get_method(), flow.order(lookup)), ("GET", original))
        self.assertEqual((self.out / "B/B.png").read_bytes(), flow.sample(102))
        self.assertFalse(self.result.exists())

    def test_unknown_order_still_blocks_generation_when_its_photo_is_missing(self):
        self.http.side_effect = [TimeoutError(), flow.done(2)]
        self.invoke(self.generate, code=1)
        self.http.assert_called_once()
        self.photo.unlink()
        (self.source / "B.png").write_bytes(flow.sample(2))
        self.rejected(self.generate)

    def test_rejected_limits_do_not_bind_style_or_connect(self):
        for limit in ("--max-images", "--max-uploads"):
            self.rejected([*self.generate, limit, "0"])
        for service in self.services:
            service.assert_not_called()
        self.invoke([*self.generate, "--quality", "max"])
        self.http.assert_called_once()
        self.assertEqual(flow.fields(self.http.call_args.args[0])["quality"], b"max")

    def test_limit_rejection_keeps_connection_policy_but_not_the_frame(self):
        self.rejected([*self.generate, "--config-only", "--max-images", "0"])
        for service in self.services:
            service.assert_not_called()
        self.invoke([*self.generate, "--whole"])
        self.connect.assert_not_called()
        self.configured.assert_called_once()
        self.assertTrue(self.configured.call_args.kwargs["config_only"])
        self.assertEqual(flow.fields(self.http.call_args.args[0])["prompt"].decode(),
                         flow.styles.prompt(flow.styles.load("黑金奢华"), whole=True))

    def test_failed_first_connection_never_forces_whole_on_a_later_ordinary_request(self):
        self.configured.return_value = (None, None)
        self.rejected([*self.generate, "--config-only", "--whole"])
        self.configured.return_value = ("config_file", flow.KEY)
        self.invoke(self.generate)
        self.connect.assert_not_called()
        self.http.assert_called_once()
        self.assertEqual(flow.fields(self.http.call_args.args[0])["prompt"].decode(),
                         flow.styles.prompt(flow.styles.load("黑金奢华")))

    def test_nested_output_rejected_without_touching_source(self):
        self.rejected(["--generate", "--input-dir", str(self.source), "--out-dir",
                       str(self.source / "nested"), "--look", self.look])
        self.assertEqual(list(self.source.iterdir()), [self.photo])
        self.assertEqual(self.photo.read_bytes(), flow.sample(1))

    def test_failed_config_only_cannot_fall_back_to_login_on_retry(self):
        self.configured.return_value = (None, None)
        self.rejected([*self.generate, "--config-only"])
        self.rejected(self.generate)
        self.assertEqual(self.configured.call_count, 2)
        self.connect.assert_not_called()
        self.configured.return_value = ("config_file", flow.KEY)
        self.invoke(self.generate)
        self.connect.assert_not_called()
        self.http.assert_called_once()

    def test_new_receipt_or_output_during_login_is_not_replaced(self):
        from batch_state import new_state, write_json
        path = journal_path(self.result)
        receipt = new_state("a" * 64, "async")
        receipt["phase"] = "submitted_or_unknown"

        def restored(*args, **kwargs):
            write_json(path, receipt)
            return flow.KEY

        self.connect.side_effect = restored
        self.rejected(self.generate)
        self.assertEqual(load_state(path), receipt)
        path.unlink()
        self.connect.side_effect = lambda *a, **kw: (self.result.write_bytes(flow.sample(10)), flow.KEY)[1]
        self.rejected(self.generate)
        self.assertEqual(self.result.read_bytes(), flow.sample(10))

    @unittest.skipUnless(os.name == "posix", "symlink privileges")
    def test_redirect_after_submission_preserves_unrelated_directory(self):
        outside = self.out.parent / "external"
        outside.mkdir()
        original = self.out.parent / "original"

        def redirect(*args, **kwargs):
            self.out.rename(original)
            self.out.symlink_to(outside, target_is_directory=True)
            return flow.done(1)

        self.http.side_effect = redirect
        with self.assertRaises(RuntimeError):
            self.invoke(self.generate)
        self.http.assert_called_once()
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(load_state(journal_path(original / "A/A.png"))["phase"], "submitted_or_unknown")

    def test_absent_original_with_damaged_result_prevents_new_orders(self):
        self.invoke(self.generate)
        self.result.write_bytes(flow.sample(7))
        self.photo.unlink()
        (self.source / "B.png").write_bytes(flow.sample(2))
        self.rejected(self.generate)
        self.http.assert_called_once()

    def test_pilot_then_bulk_uses_saved_look_and_groups_duplicates(self):
        import json
        args = ["--out-dir", str(self.out)]
        self.invoke(["--generate", "--image", str(self.photo), "--look", self.look, *args])
        (self.source / "同款.png").write_bytes(self.photo.read_bytes())
        (self.source / "B.png").write_bytes(flow.sample(2))
        (self.source / "不要上传").mkdir()
        (self.source / "不要上传/C.png").write_bytes(flow.sample(3))
        (self.source / "说明.md").write_text("other", encoding="utf-8")
        plan = json.loads(self.invoke(["--preview", *self.args]))
        self.assertEqual((plan["new_submissions"], plan["skipped"], plan["reference_transfers"]), (1, 1, 1))
        self.assertIn("已完成 1 款", plan["message"])
        self.assertIn("1 份重复原图", plan["message"])
        self.assertIn("忽略 2 个", plan["message"])
        self.assertEqual(plan["catalog"]["ignored"], 2)
        self.assertEqual(len(plan["catalog"]["duplicates"]), 1)
        self.invoke([*self.generate, "--max-images", "1", "--max-uploads", "1"])
        self.invoke(["--generate", "--input-dir", str(self.source), *args, "--max-images", "0"])
        self.assertEqual(self.http.call_count, 2)

    def test_concurrent_writer_and_invalid_input_do_not_start_a_job(self):
        from batch_state import locked
        with locked(self.out / ".catalog"):
            self.rejected(self.generate)
        (self.source / "bad.jpg").write_bytes(b"not a photo")
        self.rejected(self.generate)
        self.connect.assert_not_called()
        self.assertFalse(self.result.exists())



if __name__ == "__main__":
    unittest.main()
