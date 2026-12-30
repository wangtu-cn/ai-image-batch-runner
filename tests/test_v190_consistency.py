"""v1.9 identity, manual consistency and deterministic overlay contracts."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from test_cli_recovery import PNG, SCRIPTS
import consistency_review
import layout_slots
import product_identity


class IdentityCardTests(unittest.TestCase):
    def setUp(self):
        self.product = {
            "product": "TIDRA 香水", "sku": "TIDRA-50", "category": "beauty",
            "identity": "透明方瓶，银色瓶盖，正面黑色 TIDRA 字标",
            "features": [{"name": "瓶盖", "keep": "银色方形，盖面孔隙按原片核对"}],
            "locked_text": ["TIDRA", "50 ml"],
            "forbidden_changes": ["不要改动瓶身比例", "不要添加第二支商品"],
            "style": "冷白柔光，浅灰背景",
        }
        self.assets = {"reference": {"sku": "TIDRA-50", "sha256": hashlib.sha256(PNG).hexdigest()}}

    def test_card_is_hash_bound_and_prompt_is_explicit(self):
        card = product_identity.build(self.product, self.assets)
        self.assertIs(product_identity.validate(card), card)
        self.assertEqual(card["references"][0]["sha256"], self.assets["reference"]["sha256"])
        prompt = product_identity.lock_prompt(card)
        for text in ("商品身份锁定", "TIDRA", "50 ml", "不要改动瓶身比例", "后合成"):
            self.assertIn(text, prompt)
        with self.assertRaisesRegex(ValueError, "Current references"):
            product_identity.bind(card, {"reference": {"sku": "TIDRA-50", "sha256": "0" * 64}})

    def test_card_tamper_and_private_declaration_fail_closed(self):
        card = product_identity.build(self.product, self.assets)
        tampered = dict(card, identity_statement="changed")
        with self.assertRaisesRegex(ValueError, "digest"):
            product_identity.validate(tampered)
        with self.assertRaises(ValueError):
            product_identity.build(dict(self.product, locked_text=["https://example.invalid"]), self.assets)
        with self.assertRaises(ValueError):
            product_identity.build(dict(self.product, locked_text=["密钥=bad"]), self.assets)
        broken = dict(self.product, category=[])
        with self.assertRaises(ValueError):
            product_identity.build(broken, self.assets)


class ConsistencyReviewTests(unittest.TestCase):
    def setUp(self):
        product = {"product": "鞋", "sku": "S-1", "category": "accessory", "identity": "白色低帮鞋",
                   "features": [{"name": "鞋头", "keep": "圆头轮廓"}], "style": "白底柔光"}
        assets = {"reference": {"sku": "S-1", "sha256": hashlib.sha256(PNG).hexdigest()}}
        self.card = product_identity.build(product, assets)
        self.shots = [{"id": "C1", "sha256": "1" * 64}, {"id": "C2", "sha256": "2" * 64}]
        self.dimensions = {key: "match" for key in consistency_review.DIMENSIONS}
        self.features = {"鞋头": "match"}

    def review(self, **changes):
        args = dict(card=self.card, shots=self.shots, consistency_score=7, dimensions=self.dimensions,
                    features=self.features, decision="approve", note="逐张人工核对",
                    style_sha256=self.card["style"]["sha256"])
        args.update(changes)
        return consistency_review.build(**args)

    def test_approval_is_bound_to_card_style_and_shots(self):
        review = self.review(style_sha256=self.card["style"]["sha256"])
        self.assertIs(consistency_review.validate(self.card, review), review)
        self.assertTrue(review["manual_only"])
        self.assertEqual(len(review["shots"]), 2)

    def test_approval_rejects_low_score_or_unresolved_dimension(self):
        for changes in ({"consistency_score": 5}, {"dimensions": dict(self.dimensions, label="unknown")},
                        {"features": {"鞋头": "diff"}}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.review(**changes)
        review = self.review(decision="review", consistency_score=2,
                             dimensions=dict(self.dimensions, label="unknown"), features={"鞋头": "unknown"})
        self.assertEqual(review["decision"], "review")

    def test_style_and_card_mismatch_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Style binding"):
            self.review(style_sha256="3" * 64)
        changed = dict(self.card, sha256="4" * 64)
        with self.assertRaisesRegex(ValueError, "digest"):
            consistency_review.validate(changed, self.review(style_sha256=self.card["style"]["sha256"]))

    def test_malformed_json_types_fail_as_validation_errors(self):
        review = self.review(style_sha256=self.card["style"]["sha256"])
        with self.assertRaises(ValueError):
            consistency_review.validate(self.card, dict(review, decision=[]))
        with self.assertRaises(ValueError):
            consistency_review.validate(self.card, dict(review, shots=[{"id": "C1", "sha256": []}]))


class LayoutSlotTests(unittest.TestCase):
    def test_reserved_slots_are_normalized_and_deterministic(self):
        slots = [{"id": "headline", "type": "text", "x": 80, "y": 80, "w": 400, "h": 120,
                  "copy": "TIDRA 50 ml"},
                 {"id": "logo", "type": "logo", "x": 560, "y": 80, "w": 300, "h": 180,
                  "asset_sha256": "a" * 64}]
        self.assertEqual(layout_slots.validate(slots), layout_slots.validate(json.loads(json.dumps(slots))))
        self.assertEqual(layout_slots.slot_hash(slots), layout_slots.slot_hash(slots))
        for invalid in (
                [dict(slots[0], x=700)],
                [dict(slots[0], x=5)],
                [dict(slots[0], copy="a\nb")],
                [dict(slots[0], type="logo")],
                [dict(slots[0], id="Headline")],
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                layout_slots.validate(invalid)
        with self.assertRaises(ValueError):
            layout_slots.validate([dict(slots[0], type=[])])

    @unittest.skipUnless(layout_slots.Image is not None, "optional Pillow")
    def test_text_overlay_is_local_and_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / "source.png"
            out = root / "out.png"
            layout_slots.Image.new("RGB", (100, 100), "white").save(source)
            slots = [{"id": "copy", "type": "text", "x": 100, "y": 100, "w": 800, "h": 200,
                      "copy": "TIDRA"}]
            first = layout_slots.render_overlay(source, out, slots)
            second = layout_slots.render_overlay(source, out, slots)
            self.assertEqual(first["sha256"], second["sha256"])
            self.assertEqual(first["slot_sha256"], layout_slots.slot_hash(slots))
            self.assertNotEqual(first["sha256"], hashlib.sha256(source.read_bytes()).hexdigest())
            logo = root / "logo.png"
            layout_slots.Image.new("RGBA", (8, 8), "black").save(logo)
            logo_slot = [{"id": "logo", "type": "logo", "x": 100, "y": 500, "w": 300, "h": 300,
                          "asset_sha256": hashlib.sha256(logo.read_bytes()).hexdigest()}]
            rendered = layout_slots.render_overlay(source, out, logo_slot, {"logo": logo})
            self.assertEqual(rendered["slot_sha256"], layout_slots.slot_hash(logo_slot))

    @unittest.skipUnless(os.name == "posix", "symlink privileges")
    def test_overlay_rejects_redirected_parent_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            real = root / "real"
            real.mkdir()
            source = real / "source.png"
            layout_slots.Image.new("RGB", (20, 20), "white").save(source)
            link = root / "link"
            link.symlink_to(real, target_is_directory=True)
            slots = [{"id": "copy", "type": "text", "x": 100, "y": 100, "w": 800, "h": 200,
                      "copy": "TIDRA"}]
            with self.assertRaises(ValueError):
                layout_slots.render_overlay(link / "source.png", link / "out.png", slots)


if __name__ == "__main__":
    unittest.main()
