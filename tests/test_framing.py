"""Review the commercial brief before preparing a paid plan."""
import io
import json
import unittest
from test_delivery import SCRIPTS
from recommend import recommend

EXAMPLES = SCRIPTS.parent / "examples"
LIBRARY = json.loads((EXAMPLES / "scenes/library.json").read_bytes())


def propose(**changes):
    b = dict(goal="impact", subject="一盏阅读灯", visual="柔和侧光", frame="landscape")
    b.update(changes)
    result = recommend(io.BytesIO(json.dumps(b).encode()), LIBRARY, EXAMPLES)
    assert result["submitted"] == 0
    return result


class FramingTests(unittest.TestCase):
    def test_whole_with_extension_keeps_outer_parts_and_settings(self):
        for direction, side in [("left", "左"), ("up", "上"), ("right", "右"), ("down", "下")]:
            layout = dict(view="whole", edges="灯罩尖端和底座", extension=direction)
            p = propose(transition=dict(origin="一缕灯光", target="缓缓流淌的溪水", keep="灯臂"), framing=layout)
            for word in ("灯罩尖端和底座", "向" + side, "灯臂", "一缕灯光", "可见的背景"):
                self.assertIn(word, p["prompt"])
            self.assertIn("灯罩尖端", "".join(p["checks"]))
            self.assertEqual(p["model_args"], propose()["model_args"])

    def test_opposite_edges_limit_axes_independently(self):
        layout = dict(view="whole", margins=dict(left=40, right=8, top=5, bottom=8))
        p = propose(visual="主体占画宽52%，主体占画高80%", framing=layout)
        for phrase in ("左侧至少留 40%", "右侧至少留 8%", "52%", "87%"):
            self.assertIn(phrase, p["prompt"])
        for msg in ("主体宽度占画面 70%", "主体占画幅六成", "主体高度占画面90%"):
            self.assertEqual(propose(visual=msg, framing=layout)["status"], "clarify")
        for key in ("center", "left"):
            q = propose(visual="主体占画宽50%", framing=dict(view="whole", position=key, margins={"left":60}))
            self.assertEqual(q["status"], "clarify")
        self.assertEqual(propose(framing=dict(view="whole", margins={"top":50,"bottom":50}))["status"], "clarify")
        msg = propose(visual="整支器具必须正好占画宽 85%，四周各留10%白边")["question"]
        self.assertIn("85%", msg)
        self.assertIn("80%", msg)

    def test_incompatible_whole_and_crop_stop_together_with_model_conflicts(self):
        framing = dict(view="whole", edges="顶端和三只脚")
        for visual in ("主体完整入画，同时只拍一个局部", "最下面那只脚一定得伸出画面底边被裁掉",
                       "主体出框", "主体伸出画面"):
            p = propose(framing=framing, visual=visual, model="nano", format="png")
            self.assertNotIn("prompt", p)
            self.assertIn("JPEG", p["question"])
            self.assertIn("完整", p["question"])
        for phrase in ("主体不出框", "主体一定不被裁掉", "灯光必须伸出画面"):
            self.assertEqual(propose(visual="主体完整入画，"+phrase)["status"], "recommended")

    def test_keep_position_and_heading_separate(self):
        words = ["  亮灯 01", "夜航"]
        p = propose(visual="产品完整入画，标题位于左侧三分线，标题四周各留 12% 安全区",
                    copy=words, framing={"view":"whole","position":"right"})
        self.assertIn("画面右侧", p["prompt"])
        self.assertNotIn("76%", p["prompt"])
        self.assertIn("\n".join(words), p["prompt"])
        launch = propose(goal="launch", framing=dict(view="whole", position="right"))
        self.assertNotIn("版心偏下", launch["prompt"])
        q = propose(visual="主体在画面右侧，完整入画", framing={"view":"whole","position":"left"})
        self.assertEqual(q["status"], "clarify")
        q = propose(transition=dict(origin="光线", target="一条向右的路", keep="底座"),
                    framing=dict(view="whole", extension="left"))
        self.assertEqual(q["status"], "clarify")

    def test_detail_vs_whole_vs_full_bleed(self):
        for opts in ({}, {"framing":dict(view="detail")}):
            d = propose(goal="drink", subject="苏打水", visual="微距，气泡完整入画", **opts)
            self.assertNotRegex(d["prompt"] + "".join(d["checks"]), "容器|杯沿|四边")
        self.assertNotIn("收紧取景", propose(subject="一台微距镜头", goal="metal")["prompt"])
        p = propose(goal="event", subject="暮色", visual="满版舞台背景，两侧帷幕铺到画外")
        self.assertNotIn("器物", p["direction"])
        self.assertIn("缺少同题", p["reason"])
        self.assertNotIn("留白区域", p["risk"])
        self.assertNotIn("完整", p["prompt"])
        self.assertEqual(propose(framing={"view":"detail"}, margin_percent=10)["status"], "clarify")

    def test_invalid_or_private_geometry_is_rejected(self):
        for f in (None, {}, {"view":"other"}, {"view":"whole","position":"bogus"},
                  {"view":"whole","extension":"left"}, {"view":"whole","edges":"https://example.invalid"},
                  {"view":"whole","edges":"a\nb"}, {"view":"whole","margins":[]},
                  *[{"view":"whole","margins":m} for m in ({"left":True},{"right":100},{"weird":7})]):
            with self.subTest(f=f), self.assertRaises(ValueError):
                propose(framing=f)
