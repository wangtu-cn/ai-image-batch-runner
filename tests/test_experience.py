"""Offline customer paths. A plan must never schedule work or touch credentials."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from test_delivery import B64, PNG, SCRIPTS
import batch_runner as runner
import batch_state
from provider_config import XINGTU_BASE_URL
import welcome


class ExperienceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.out = self.root / "out"
        self.tsv = self.root / "jobs.tsv"
        self.prompt = self.root / "p.txt"
        self.prompt.write_text("private example")
        self.tsv.write_text("p.txt\ta.png\np.txt\tb.png\n")
        for target in ("urllib.request.urlopen", "socket.getaddrinfo", "batch_runner.ReferenceCache"):
            mock = patch(target, side_effect=AssertionError("unexpected network or upload"))
            mock.start()
            self.addCleanup(mock.stop)

    def args(self, *flags, edit=False):
        with patch.object(sys, "argv", ["test", "--manifest", str(self.tsv), "--out-dir", str(self.out), *flags]):
            return runner.parse_args(edit)

    def plan(self, *flags, edit=False):
        stream = io.StringIO()
        with patch.object(runner, "provider_credentials", side_effect=AssertionError("credentials")), \
                patch.object(runner, "locked", side_effect=AssertionError("lock")), \
                patch.object(runner, "schedule", side_effect=AssertionError("submit")), redirect_stdout(stream):
            self.assertEqual(runner.execute(self.args("--preview", *flags, edit=edit)), 0)
        self.assertNotIn("private example", stream.getvalue())
        data = json.loads(stream.getvalue())
        self.assertEqual(data["submitted"], 0)
        return data

    def test_welcome_and_bundled_samples(self):
        data = welcome.welcome()
        self.assertTrue(Path(data["gallery"]).is_file())
        self.assertEqual(len(data["options"]), 3)
        self.assertEqual(self.plan("--async", "--manifest", str(welcome.EXAMPLES / "manifest.tsv"))["new_submissions"], 1)
        edits = self.plan("--async", "--manifest", str(welcome.EXAMPLES / "edits.tsv"),
                          "--size", "1024x1536", "--quality", "low", "--reuse-references", edit=True)
        self.assertEqual((edits["new_submissions"], edits["temporary_uploads"]), (3, 1))
        self.assertEqual(edits["cost"]["estimated_total_usd"], "0.603")
        self.assertFalse(self.out.exists())
        with patch.object(welcome, "EXAMPLES", self.root):
            self.assertFalse(welcome.welcome()["ok"])

    def test_windows_pipe_json(self):
        for cmd in [["welcome.py", "--json"], ["run_image_batch.py", "--preview", "--manifest",
                    str(self.tsv), "--out-dir", str(self.out)]]:
            output = subprocess.check_output([sys.executable, "-B", str(SCRIPTS / cmd[0]), *cmd[1:]],
                                             env=dict(os.environ, PYTHONIOENCODING="cp1252"))
            self.assertTrue(json.loads(output)["message"])

    def test_unknown_price_and_decimal_math(self):
        for flags in [(), ("--async", "--quality", "high"), ("--async", "--size", "1024x1024"),
                      ("--async", "--model", "other"), ("--preview-base-url", "https://example.com/v1")]:
            self.assertIsNone(self.plan(*flags)["cost"]["estimated_total_usd"])
        self.assertEqual(self.plan("--unit-price-usd", "0.105")["cost"]["estimated_total_usd"], "0.210")
        self.assertEqual(self.plan("--unit-price-usd", "0")["cost"]["source"], "user")
        self.assertEqual(self.plan("--async")["cost"]["estimated_total_usd"], "0.402")
        self.assertFalse(self.out.exists())

    def test_invalid_flags_fail_closed(self):
        for flags in [("--unit-price-usd", "1"), ("--preview-base-url", "https://example.com"),
                      ("--preview", "--expect-plan", "a" * 64), ("--preview", "--preview-base-url",
                      "https://user@example.com/"), ("--expect-plan", ""), ("--prev",)] + [
                        ("--preview", "--unit-price-usd", n) for n in ("1e2", "nan", "-1", "", "0.000000001")]:
            with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
                self.args(*flags)

    def test_configuration_and_hardlink_are_not_inputs(self):
        alias = self.root / "private.env"
        os.link(self.prompt, alias)
        for config in (self.tsv, self.prompt, alias):
            with self.assertRaisesRegex(RuntimeError, "Private configuration"):
                self.plan("--env-file", str(config))

    def test_skip_force_and_resume(self):
        self.out.mkdir()
        (self.out / "a.png").write_bytes(PNG)
        self.assertEqual(self.plan("--skip-existing")["actions"], {"skip": 1, "submit": 1})
        forced = self.plan("--force")
        self.assertEqual((forced["new_submissions"], forced["replacements"]), (2, 1))
        self.assertEqual(self.plan("--resume")["review_rows"], [2])
        self.prompt.unlink()
        blocked = self.plan("--resume")
        self.assertEqual(blocked["review_rows"], [1, 2])
        self.assertEqual(blocked["cost"]["estimated_total_usd"], "0")
        self.assertIn("待核对", blocked["message"])
        self.assertEqual(list(self.out.iterdir()), [self.out / "a.png"])

    def test_submit_pending_selects_only_unsent_rows(self):
        self.out.mkdir()
        (self.out / "b.png").write_bytes(PNG)
        args = self.args("--submit-pending")
        item = runner.plan(args)[0][0]
        sig, _, _ = runner.content(item, args, XINGTU_BASE_URL + "/images/generations", {"response_format": "url"})
        batch_state.write_json(batch_state.journal_path(item.output), batch_state.new_state(sig, "sync"))
        plan = self.plan("--submit-pending")
        self.assertEqual(plan["actions"], {"submit": 1, "excluded": 1})
        with patch.object(runner, "provider_credentials", return_value=(XINGTU_BASE_URL, "fake")), \
                patch.object(runner, "schedule", side_effect=InterruptedError) as dispatch, self.assertRaises(InterruptedError):
            runner.execute(self.args("--submit-pending", "--expect-plan", plan["plan_id"]))
        self.assertEqual([i.index for i in dispatch.call_args.args[0]], [1])

    def test_reconfirm_after_inputs_account_path_or_paid_count_change(self):
        self.out.mkdir()
        existing = self.out / "a.png"
        existing.write_bytes(PNG)
        flags = ["--skip-existing", "--env-file", str(self.root / "a.env")]
        approved = self.plan(*flags)["plan_id"]
        with patch.object(runner, "provider_credentials", return_value=(XINGTU_BASE_URL, "fake")), \
                patch.object(runner, "schedule", side_effect=AssertionError("submit")), \
                patch.object(runner, "new_state", side_effect=AssertionError("planned")):
            for extra in [["--env-file", str(self.root / "b.env")], ["--size", "512x512"], ["--async"]]:
                with self.assertRaisesRegex(RuntimeError, "Plan changed"):
                    runner.execute(self.args(*flags, *extra, "--expect-plan", approved))
            existing.unlink()
            with self.assertRaisesRegex(RuntimeError, "Plan changed"):
                runner.execute(self.args(*flags, "--expect-plan", approved))
            existing.write_bytes(PNG)
            self.prompt.write_text("different")
            with self.assertRaisesRegex(RuntimeError, "Plan changed"):
                runner.execute(self.args(*flags, "--expect-plan", approved))

    def test_approved_plan_submits_exactly_the_missing_image(self):
        self.out.mkdir()
        (self.out / "a.png").write_bytes(PNG)
        plan = self.plan("--skip-existing", "--unit-price-usd", "0.07")
        result = io.BytesIO(json.dumps({"data": [{"b64_json": B64}]}).encode())
        with patch.object(runner, "provider_credentials", return_value=(XINGTU_BASE_URL, "fake")), \
                patch("urllib.request.urlopen", return_value=result) as post, \
                redirect_stderr(io.StringIO()), redirect_stdout(io.StringIO()):
            code = runner.execute(self.args("--skip-existing", "--expect-plan", plan["plan_id"]))
        self.assertEqual(code, 0)
        self.assertEqual(post.call_count, plan["new_submissions"])
        self.assertEqual(post.call_count, 1)
        self.assertEqual((self.out / "b.png").read_bytes(), PNG)
        self.assertEqual(self.plan("--skip-existing")["new_submissions"], 0)

    def test_reference_change_before_submission_requires_new_approval(self):
        ref = self.root / "ref.png"
        ref.write_bytes(PNG)
        self.tsv.write_text("p.txt\tref.png\ta.png")
        approved = self.plan("--async", edit=True)["plan_id"]
        ref.write_bytes((welcome.EXAMPLES / "gallery" / "orange.png").read_bytes())
        with patch.object(runner, "provider_credentials", return_value=(XINGTU_BASE_URL, "fake")), \
                patch.object(runner, "new_state", side_effect=AssertionError("planned")), \
                self.assertRaisesRegex(RuntimeError, "Plan changed"):
            runner.execute(self.args("--async", "--expect-plan", approved, edit=True))

    def test_showcase_catalog_previews_and_manifests(self):
        welcome_data = welcome.welcome()
        folder = welcome.EXAMPLES / "gallery"
        page = (folder / "index.html").read_text(encoding="utf-8")
        items = json.loads(page.split('id="catalog">')[1].split("</script>")[0])
        names = [item["id"] for item in items]
        self.assertEqual(len(set(names)), 11)
        self.assertEqual(names[:8], ["07-harbor", "03-orbit", "02-tea", "01-tide",
                                     "05-campaign", "04-return", "06-atlas", "08-couture"])
        self.assertEqual(names, list(welcome_data["works"]))
        self.assertEqual([Path(p).stem for p in welcome_data["previews"]], names[:3])
        self.assertEqual([item["group"] for item in items[:3]], ["brand", "film", "art"])
        self.assertIn(welcome_data["hd_pack"], page)
        self.assertEqual({i["id"]: i["ref"] for i in items if i["ref"]},
                         {"05-campaign": "01-tide", "04-return": "03-orbit",
                          "09-flatlay": "tartan-dress", "10-hanging": "tartan-dress", "11-model": "tartan-dress"})
        for item in items:
            name = item["id"]
            image = folder / "previews" / (name + ".jpg")
            self.assertEqual(image, Path(welcome_data["works"][name]))
            self.assertTrue(image.read_bytes().startswith(b"\xff\xd8\xff"))
            self.assertEqual((folder / "prompts" / (name + ".txt")).read_text(encoding="utf-8").strip(),
                             item["prompt"])
            self.assertEqual(item["size"], "3456 × 2400" if item["wide"] else "2400 × 3456")
        self.assertEqual(set(folder.glob("*.png")), {folder / "orange.png"})
        for filename, wide, size, count in (("generate.tsv", False, "2400x3456", 4),
                                            ("landscape.tsv", True, "3456x2400", 2)):
            manifest = folder / filename
            wanted = [i["id"] for i in items if not i["ref"] and i["wide"] == wide]
            self.assertEqual(manifest.read_text(encoding="utf-8").splitlines(),
                             [f"prompts/{n}.txt\t{n}.png" for n in wanted])
            plan = self.plan("--async", "--manifest", str(manifest), "--size", size, "--quality", "max")
            self.assertEqual(plan["new_submissions"], count)
            self.assertIsNone(plan["cost"]["estimated_total_usd"])
        self.assertFalse(self.out.exists())

    def test_garment_feature_offline_and_three_independent_edit_previews(self):
        data = welcome.welcome()
        feature = data["featured"]
        names = ["09-flatlay", "10-hanging", "11-model"]
        self.assertEqual(feature["works"], names)
        self.assertEqual(list(data["works"])[-3:], names)
        self.assertIn("格纹裙", data["message"])
        manifest, ref = Path(feature["manifest"]), Path(feature["reference"])
        self.assertEqual(ref, manifest.parent / "tartan-dress.webp")
        self.assertEqual(manifest.read_text(encoding="utf-8").splitlines(),
                         [f"prompts/{name}.txt\t{ref.name}\t{name}.png" for name in names])
        result = self.plan("--async", "--manifest", str(manifest), "--size", "2400x3456",
                           "--quality", "max", edit=True)
        self.assertEqual((result["operation"], result["new_submissions"], result["temporary_uploads"]),
                         ("edit", 3, 0))
        self.assertFalse(self.out.exists())
        original = Path.is_file
        for missing in (ref, manifest, Path(data["works"][names[-1]])):
            with patch.object(Path, "is_file", lambda p: p != missing and original(p)):
                self.assertFalse(welcome.welcome()["ok"])

    def test_legacy_showcase_preview_only(self):
        examples = welcome.EXAMPLES
        for name, size in (("harbor", "2560x3200"), ("couture", "3456x2400")):
            sample = self.plan("--async", "--manifest", str(examples / (name + ".tsv")),
                               "--size", size, "--quality", "max")
            self.assertEqual(sample["new_submissions"], 1)
            self.assertIsNone(sample["cost"]["estimated_total_usd"])
        ad = self.plan("--async", "--manifest", str(examples / "campaign.tsv"),
                       "--size", "1024x1536", "--quality", "low", edit=True)
        self.assertEqual((ad["new_submissions"], ad["temporary_uploads"]), (3, 0))
        self.assertEqual(ad["cost"]["estimated_total_usd"], "0.603")
        self.assertFalse(self.out.exists())
