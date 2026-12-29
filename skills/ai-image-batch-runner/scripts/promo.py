"""The Xingtu film's numbered shots and named product edits, separate from gallery IDs."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
import unicodedata

ROOT = Path(__file__).resolve().parents[1] / "examples" / "promo"
SUNBURST = "gpt-image-2.6-sunburst"
DEFAULT_SIZE, QUALITY = "2400x3456", "max"


@dataclass(frozen=True)
class Edit:
    title: str
    category: str
    scenes: tuple[str, ...]
    works: tuple[str, ...]
    size: str = DEFAULT_SIZE


APPAREL = Edit("服装三拍", "独立成片", ("平铺", "挂拍", "成年模特上身"),
               ("09-flatlay", "10-hanging", "11-model"))
GRID = Edit("香水四格", "四宫格",
            ("左上海浪与湿润礁石", "右上赭色拱门和日光投影", "左下俯拍冰雪与冷杉", "右下深色桌面与夜兰"),
            ("05-campaign",))


@dataclass(frozen=True)
class Shot:
    id: str
    title: str
    category: str
    aliases: tuple[str, ...]
    source: str
    method: str
    size: str = DEFAULT_SIZE
    preview: str = ""

    @property
    def thumbnail(self):
        return self.preview or f"previews/{self.id}.webp"

    def original(self):
        path = ROOT / (self.source + ".txt")
        if path.is_symlink() or not path.is_file():
            raise ValueError("缺少同款原提示词，请先检查安装包。")
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            raise ValueError("同款提示词为空，请先检查安装包。")
        return text

    def card(self):
        return dict(id=self.id, title=self.title, category=self.category, preview=self.thumbnail,
                    prompt=self.original(), method=self.method, size=self.size,
                    model=SUNBURST, quality=QUALITY,
                    transfer=f"用星途 AI，借鉴宣传片第 {self.id} 镜《{self.title}》的拍法，给我附的商品原图做 1 张。"
                             f"保留商品原貌和标识，不加文字。Sunburst max，{self.size}，上传这张原图，按账户计费。",
                    instruction=f"用星途 AI 生成宣传片第 {self.id} 镜《{self.title}》同款，"
                                f"沿用原提示词，Sunburst max，{self.size}，只做 1 张，按账户计费。")


# Keep directions free of sample brands, dates, materials and pictured subjects.
SHOTS = (
    Shot("01", "柠檬海港", "微缩世界", ("柠檬", "海港", "微缩海港"), "../gallery/prompts/07-harbor",
         "把与主题相关的产地或制作场景缩成微缩世界，嵌入主体轮廓中。用一条连贯的流线把微缩细节接到真实前景，逆光照出材质层次。",
         preview="../gallery/previews/07-harbor.jpg"),
    Shot("02", "日食腕表", "腕表广告", ("腕表", "手表", "日食"), "../scenes/prompts/eclipse",
         "以暗色背景和一道日食般的弧光勾勒外缘，正面用窄幅柔光补亮，让精细刻度或结构在暗部也能分辨。"),
    Shot("03", "潮线追光", "汽车广告", ("汽车", "跑车", "汽车大片"), "prompts/car",
         "低机位斜前方取景，暖色日光擦过主体最高的轮廓线。湿润地面映出倒影，背景用冷色远山压低，边缘细小水花突出速度感。", "2160x3840"),
    Shot("04", "末班车的余光", "眼镜人像", ("眼镜", "末班车", "站台人像"), "../scenes/prompts/prism",
         "深蓝环境中用一道橙色灯带倒影穿过高光区，避开视觉焦点。中长焦浅景深，柔光保留真实肤质和织物纹理。"),
    Shot("05", "无花果可颂", "美食特写", ("可颂", "无花果", "甜品"), "../scenes/prompts/fig",
         "近距离侧拍，突出切面与外层的质感反差。用一处即将落下的细节点出瞬间，深色背景和侧逆光突出主体边缘。"),
    Shot("06", "一束祖母绿", "珠宝微距", ("珠宝", "戒指", "祖母绿", "祖母绿戒指"), "prompts/jewel",
         "在深色漆面上以微距呈现金属高光、精细结构和贴地倒影。让一束斜光穿过或掠过主体，投射与实物颜色一致的光斑，适度留黑。", "2160x3840"),
    Shot("07", "雨后赤陶", "时装摄影", ("雨后美术馆", "大衣", "风衣", "时装"), "../scenes/fashion",
         "在雨后极简建筑前抓拍成年模特迈步的瞬间。侧逆光照出面料纹理，让衣摆和水洼倒影形成呼应，全身完整入镜。"),
    Shot("08", "天光之庭", "建筑摄影", ("建筑", "天井", "美术馆", "中庭"), "prompts/space",
         "用几何开口引入自然光，静水倒影延伸空间。校正透视垂直线，让一处暖色小主体交代尺度，保留墙面真实肌理。", "2160x3840"),
    Shot("09", "最后一班飞船", "科幻剧照", ("科幻", "飞船", "发射场"), "../gallery/prompts/03-orbit",
         "前景近景人物与远处巨型建筑形成尺度反差。沿视线布置远方光源与环境反射，用冷暖光突出表情和空气层次。",
         preview="../gallery/previews/03-orbit.jpg"),
    Shot("10", "潮汐 03", "香水广告", ("潮汐", "香水原图", "香水单瓶", "单瓶香水"), "../gallery/prompts/01-tide",
         "主体正面置于浅色承托面，侧逆光勾勒轮廓，水纹和折射光避开标识区，接触阴影与反射符合材质。",
         preview="../gallery/previews/01-tide.jpg"),
    Shot("11", "纸鹤入云", "国潮纸雕", ("国潮", "纸鹤", "朱鹤入云", "白鹤", "纸雕"), "prompts/crane",
         "用多层宣纸剪影构成鲜明的主体轮廓。朱砂与米白形成反差，极细金线引导视线，斜向柔光强调纸纤维和层间投影。", "2160x3840"),
    Shot("12", "春山有信", "春茶海报", ("春茶", "茶叶", "龙井", "茶海报"), "../gallery/prompts/02-tea",
         "在米白棉纸上用一枚与主题相关的轮廓容纳层叠的微缩山水，用细金线连起远景与实物。青绿套色木刻，留出干净的标题区。"),
)


def lookup(value):
    key = unicodedata.normalize("NFKC", value).strip().removeprefix("宣传片").removesuffix("同款").strip()
    # Product edits have no shot number. Never accept a number paired with an edit.
    for edit in (APPAREL, GRID):
        if key.strip("《》「」 ") == edit.title:
            return edit
    # Do not join two separate shot numbers or treat a quantity like "三张" as a shot.
    match = re.fullmatch(r"(第\s*)?(0?[1-9]|1[0-2]|十一|十二|[一二三四五六七八九十])"
                         r"(?:\s*(号镜头|镜头|镜|张|号)\s*(.*))?", key)
    if match and (match[3] != "张" or match[1]):
        token = match[2]
        nums = "一 二 三 四 五 六 七 八 九 十 十一 十二".split()
        shot = SHOTS[int(token) - 1 if token.isdigit() else nums.index(token)]
        if not match[4]:
            return shot
        key = match[4]
    else:
        shot = None
    title = re.sub(r"[\s《》「」]+", "", key)
    hits = [s for s in SHOTS if title in {s.title.replace(" ", ""), s.category, *s.aliases}]
    if len(hits) != 1 or (shot and hits[0] != shot):
        raise ValueError("请选择宣传片 01–12 中的一镜、香水四格或服装三拍。单瓶香水选 10。")
    return hits[0]


def make_prompt(shot, brief, has_image, ratio):
    if brief is not None or has_image:
        preserve = ("以本次参考图为唯一实物依据，保留可见的形状、比例、颜色、材质和已有标识。"
                    if has_image else "")
        return (f"{brief or ''}\n{preserve}只借鉴以下表现手法，与用户要求冲突时以用户要求为准。"
                "不编造品牌、价格、日期或额外文字。\n" + shot.method)
    prompt = shot.original()
    if ratio is None:
        return prompt
    # Only adapt framing. Keep e.g. vertical lettering and upright objects intact.
    x, y = map(int, ratio.split(":"))
    direction = "横幅" if x > y else "正方形" if x == y else "竖幅"
    prompt = re.sub(r"(?:近似 |约 )?(?:2:3|9:16)", ratio, prompt)
    return re.sub("竖版|竖幅", direction, prompt)


def configure(args):
    """Fill only missing options. Keep generation and recovery on the normal runner."""
    if len(args.promo) != 1 or args.apparel or args.prompt:
        raise ValueError("请只选一个宣传片案例，改主题用 --brief，不混用整套或其他提示词。")
    if args.brief is not None and not args.brief.strip():
        raise ValueError("换主题时请填写新的主体或要求。")
    shot = lookup(args.promo[0])
    if isinstance(shot, Edit) and not args.image:
        raise ValueError("宣传片改图需要本次指定的商品原图，不能用画册预览代替。")
    if args.image and (ROOT.parent == args.image or ROOT.parent in args.image.parents):
        raise ValueError("请使用本次提供的商品原图，不要上传 Skill 内置示例文件。")
    size = shot.size
    original_ratio = "9:16" if size == "2160x3840" else "2:3"
    override = None
    if args.model == SUNBURST:
        if args.size and args.size != size:
            from math import gcd
            w, h = map(int, args.size.split("x"))
            ratio = f"{w // gcd(w, h)}:{h // gcd(w, h)}"
            if ratio != original_ratio:
                override = ratio
        args.size = args.size or size
        args.quality = args.quality or QUALITY
    else:
        args.aspect_ratio = args.aspect_ratio or original_ratio
        if args.aspect_ratio != original_ratio:
            override = args.aspect_ratio
    if shot is APPAREL:
        args.apparel = True
    elif shot is GRID:
        args.prompt = [
            "以参考图中的商品为唯一实物依据，保持轮廓、材质、颜色、包装和可见标识，"
            "不要虚构品牌或新增文字。输出一张两行两列等宽等高的四宫格广告，画面之间用极细的白缝分隔。"
            f"{'，'.join(GRID.scenes)}。"
            "各格只出现一件完整商品，主体突出，反光不遮挡标识。按商品结构合理摆放。"
            + (args.brief or "")
        ]
    else:
        args.prompt = [make_prompt(shot, args.brief, bool(args.image), override)]
