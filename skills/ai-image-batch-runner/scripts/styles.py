"""Save and reuse a shooting direction locally, without opening an earlier job."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

from batch_state import check_path, digest, write_atomic
from creative_plan import NANO, RATIOS, ROOT, SUN, options, validate_fields

FIELDS = {"name", "look", "model", "size", "quality", "aspect_ratio"}
PRIVATE = re.compile(
    r"[/\\@]|[.](?:png|webp|jpe?g|heic|env|json|tsv)(?![a-z])|data:image|base64|"
    r"imgjob_|igw_|sk-[a-z0-9_-]{8,}|api[_ -]?key|access[_ -]?token|authorization|bearer |"
    r"(?:cookie|secret|password|token|account|order|job|request|user)(?:[_ -]?id)?\s*[:=]|"
    r"密钥|密码|账户|账号|订单|授权码|权限", re.I)


def _text(field, value):
    text = unicodedata.normalize("NFKC", value) if isinstance(value, str) else None
    if not text or not text.isprintable():
        raise ValueError("请用单行文字描述风格名称和拍法。")
    validate_fields({field: text}, (field,))
    # Allow camera apertures and fractions, but no file paths or links.
    if PRIVATE.search(re.sub(r"(?i)(?<=[\df])/(?=\d)", "", text)):
        raise ValueError("只保留拍法，请移除地址、文件名和私人信息。")
    if field == "name":
        name = " ".join(text.split())
        if not re.fullmatch(r"\w[\w ·()-]{0,63}", name):
            raise ValueError("请用 1 至 64 个字为风格命名，避免特殊符号。")
        return name
    if len(value.strip()) > 1000:
        raise ValueError("请在 1000 字内概括拍法。")
    return value.strip()


def make(name, look, model=None, size=None, quality=None, aspect_ratio=None):
    """Resolve edit defaults now so future runs reuse the same specification."""
    model = SUN if model is None else model
    if model not in (SUN, NANO):
        raise ValueError("请选择 Sunburst 或 Nano Banana 3 的模型 ID。")
    if size is None:
        size = "2048x3072" if model == SUN else "1K"
    if model == SUN and quality is None:
        quality = "high"
    if model == NANO and aspect_ratio is None:
        aspect_ratio = "1:1"
    if (not isinstance(size, str) or not size or not size.isascii()
            or quality not in (None, "low", "medium", "high", "max")
            or aspect_ratio not in (None, *RATIOS)):
        raise ValueError("请检查风格的输出尺寸、画质和比例。")
    spec = dict(model=model, size=size, quality=quality, aspect_ratio=aspect_ratio)
    options(argparse.Namespace(**spec))
    return dict(name=_text("name", name), look=_text("look", look), **spec)


def whole_orientation(dimensions):
    if (not isinstance(dimensions, tuple) or len(dimensions) != 2
            or not all(type(n) is int and n > 0 for n in dimensions)):
        raise ValueError("商品原片尺寸无效，无法选择全貌画幅。")
    width, height = dimensions
    ratio = width / height
    if ratio > 1.05:
        orientation = "landscape"
    elif ratio < 0.95:
        orientation = "portrait"
    else:
        orientation = "square"
    return orientation


def orient_whole(style, dimensions):
    """Choose a model-native whole-product frame from the reference orientation."""
    _validate(style)
    orientation = whole_orientation(dimensions)
    if style["model"] == SUN:
        size = {"landscape": "3456x2400", "portrait": "2400x3456", "square": "2400x2400"}[orientation]
        return make(style["name"], style["look"], SUN, size=size, quality=style["quality"])
    ratio_name = {"landscape": "3:2", "portrait": "2:3", "square": "1:1"}[orientation]
    return make(style["name"], style["look"], NANO, size=style["size"], aspect_ratio=ratio_name)


def _validate(style):
    if not isinstance(style, dict) or set(style) != FIELDS or style != make(**style):
        raise ValueError("风格字段或规格有误。")


def prompt(style, *, whole=False):
    _validate(style)
    if whole:
        from prompt_review import frame_instruction
        layout = dict(view="whole", position="center", extension=None, edges="商品最左端、最右端、最高点和底部")
        margin = 12
        frame, _ = frame_instruction(layout, margin, [])
        return ("以当前所附原片为唯一商品参考，拍一张独立的电商全貌远景。" + frame[0] + "。"
                f"将商品整体等比缩小放进画面中央，主体宽度和高度均不超过画幅对应方向的 {100 - 2 * margin}%。"
                "横长物件按宽度取景，上下多出的空间自然延展场景，不要放大主体填满竖幅。\n"
                f"仅复用以下拍法和画面风格：{style['look']}\n"
                "按原片保留件数、朝向、开合状态、结构、比例、颜色、材质、图案、文字和标识。"
                "用指定光向表现原有表面起伏，浅色处留细节，亮面反光避开标识，暗部与背景分开。"
                "实际接触面下留贴底的软影。不得虚构孔眼、拼缝或配件，不添加其他商品、文案、水印或拼图。")
    # The exact prompt is part of the order signature of existing projects.
    return ("以当前所附原片为唯一商品参考，拍摄一张独立的电商广告图。"
            f"仅复用以下拍法和画面风格：{style['look']}\n"
            "让布光和构图适应当前商品，准确保留原片中商品的颜色、材质、结构、比例、图案、文字和标识。"
            "主体完整清晰，不添加其他商品、文案、水印或拼图。")


def _directory():
    home = Path.home()
    folder = home / ".config" / "ai-image-batch-runner" / "styles"
    check_path(home, folder)
    if folder.resolve().is_relative_to(ROOT) or (folder.exists() and not folder.is_dir()):
        raise ValueError("请核对本机风格目录。")
    return folder


def _filename(name):
    return digest(name.casefold().encode()) + ".json"


def _record(style):
    return dict(version=1, style=style, sha256=digest(json.dumps(style, sort_keys=True).encode()))


def _read(path):
    if (not re.fullmatch(r"[0-9a-f]{64}\.json", path.name) or path.is_symlink()
            or not path.is_file() or path.stat().st_size > 16384):
        raise ValueError("找不到本机风格或记录异常，请先核对风格列表。")
    try:
        record = json.loads(path.read_text(encoding="utf-8"))
        style = record["style"]
        _validate(style)
        if path.name != _filename(style["name"]) or record != _record(style):
            raise ValueError
        return style
    except (KeyError, TypeError, ValueError, RecursionError):
        raise ValueError("本机风格记录已损坏，请保留原文件并核对。") from None


def load(name):
    return _read(_directory() / _filename(_text("name", name)))


def save(style):
    _validate(style)
    folder = _directory()
    folder.mkdir(parents=True, mode=0o700, exist_ok=True)
    path = folder / _filename(style["name"])
    data = json.dumps(_record(style), ensure_ascii=False, indent=2) + "\n"
    try:
        write_atomic(path, data.encode(), force=False)
    except FileExistsError:
        previous = _read(path)
        if previous != dict(style, name=previous["name"]):
            raise ValueError("同名风格已有不同的拍法或规格，请另取名称。") from None
        return previous
    return style


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("save", allow_abbrev=False)
    create.add_argument("--name", required=True)
    create.add_argument("--look", required=True, help="仅描述可复用的构图、布光和氛围")
    create.add_argument("--model")
    create.add_argument("--size")
    create.add_argument("--quality")
    create.add_argument("--aspect-ratio")
    commands.add_parser("show", allow_abbrev=False).add_argument("--name", required=True)
    commands.add_parser("list", allow_abbrev=False)
    args, extra = parser.parse_known_args(argv)
    if extra:
        parser.error("请移除多余参数，仅提供风格名称、拍法及出图规格。")
    try:
        if args.command == "save":
            result = save(make(args.name, args.look, args.model, args.size, args.quality, args.aspect_ratio))
        elif args.command == "show":
            result = load(args.name)
        else:
            items = (_read(path) for path in _directory().glob("*.json"))
            result = dict(styles=sorted(items, key=lambda item: item["name"].casefold()))
    except (OSError, RuntimeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=sys.stdout.encoding != "utf-8", indent=2))


if __name__ == "__main__":
    main()
