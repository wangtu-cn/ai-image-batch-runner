"""Turn a Codex-authored product brief into offline previews. No submission mode."""
from __future__ import annotations

import argparse
import hashlib
from decimal import Decimal
from html import escape
import json
from pathlib import Path
import re
from string import Template
import subprocess
import sys

from batch_state import write_atomic
from gemini_image import MODEL as NANO, RATIOS, SIZES
from image_validation import valid_webp, validate_image_bytes
from provider_config import default_env_file, SECRET_PATTERNS
from scene_compare import ROOT, CATALOG

SUN = "gpt-image-2.6-sunburst"


def local_path(path):
    path = path.expanduser()
    if str(path).startswith(("//", "\\\\")):
        raise ValueError("Choose a local path.")
    path = path.resolve()
    if (str(path).startswith(("//", "\\\\")) or any(c in str(path) for c in "\r\n\t")
            or any(pattern.search(str(path)) for pattern in SECRET_PATTERNS)):
        raise ValueError("Choose a local path without control characters or credentials.")
    return path


def local_input(path, extensions):
    path = local_path(path)
    if path.suffix.lower() not in extensions or not path.is_file():
        raise ValueError("Expected a regular local input with the correct file extension.")
    for gemini in (False, True):
        private = default_env_file(gemini)
        if private.is_file() and path.samefile(private):
            raise ValueError("Private configuration cannot be used as creative input.")
    return path


def validate_fields(obj, required, optional=()):
    if not isinstance(obj, dict) or set(obj) - set(required) - set(optional):
        raise ValueError("Unexpected brief fields. See examples/creative/brief.json.")
    for key in (*required, *optional):
        if key == "shots" or (key in optional and key not in obj):
            continue
        v = obj.get(key)
        if not isinstance(v, str) or not v.strip() or "\0" in v:
            raise ValueError(f"Missing text in {key}.")
        if any(pattern.search(v) for pattern in SECRET_PATTERNS) or re.search(r"https?://", v, re.I):
            raise ValueError("Remove credentials and URLs from the creative brief.")
        obj[key] = v.strip()


def numbers(value, length, limit):
    return (isinstance(value, list) and len(value) == length
            and all(type(n) in (int, float) and 0 <= n <= limit for n in value))


def validate_cutout(cutout):
    if cutout == "alpha":
        return
    if not isinstance(cutout, list) or not cutout:
        raise ValueError("Provide alpha or a traced product outline.")
    for ring in cutout:
        if (not isinstance(ring, list) or not 3 <= len(ring) <= 4096
                or not all(numbers(pt, 2, 1000) for pt in ring)):
            raise ValueError("Expected polygon points in 0..1000.")
        if not sum(x * v - y * u for (x, y), (u, v) in zip(ring, ring[1:] + ring[:1])):
            raise ValueError("Empty product outline.")


PRESENTATIONS = {"tabletop": "桌拍", "flatlay": "俯拍平铺", "hanging": "挂拍",
                 "display": "正面立体展示", "model": "模特展示"}
GARMENT = re.compile(r"裙|衬衫|外套|上衣|毛衣|卫衣|大衣|风衣|西装|裤|T恤|连体衣|羽绒服|"
                     r"\b(?:dress(?:es)?|frock|skirt|shirt|t-shirt|trousers|pants|jeans|jacket|hoodie|sweater)\b", re.I)
ACCESSORY = re.compile(r"鞋|手袋|配饰|包装|衣架|\b(?:shoes?|bags?|accessories|packaging)\b", re.I)
TABLE_SCENE = re.compile(r"桌沿|桌面|木桌|石台|展台|水平承托|\b(?:tabletop|pedestal|horizon)\b", re.I)


def presentation_for(brief, preserve):
    """Codex inspects the photo. Catch incompatible plans before creating a workspace."""
    mode = brief.get("presentation", "auto")
    if mode != "auto" and mode not in PRESENTATIONS:
        raise ValueError("Expected presentation auto, tabletop, flatlay, hanging, display or model.")
    category = brief.get("category", "auto")
    if category not in ("auto", "garment", "object"):
        raise ValueError("Expected category auto, garment or object.")
    name = brief["product"]
    garment = category == "garment" or (category == "auto" and GARMENT.search(name) and not ACCESSORY.search(name))
    if mode == "auto":
        if not preserve:
            return None  # Existing reference edits keep their exact prompts.
        if garment:
            raise ValueError("服装请先核对原片姿态。平铺用 flatlay，带衣架用 hanging。"
                             "模特上身需另做 model 改图方案，不自动上传。")
        mode = "tabletop"
    if mode == "model" and preserve:
        raise ValueError("模特上身需单独的参考图改图方案，确认上传与费用后才能执行。")
    if garment and mode == "tabletop":
        raise ValueError("服装不宜直立桌拍。请按原片改用 flatlay 平铺、hanging 挂拍或另做模特方案。")
    if mode == "display" and (not garment or not preserve):
        raise ValueError("立体展示仅适用于已有正面立体姿态的服装换景。")
    if preserve and mode in ("flatlay", "hanging", "display"):
        for i, shot in enumerate(brief["shots"], 1):
            visual = re.sub(r"(?:不要|不出现|不含|无|没有|避免)(?:任何|出现)?(?:桌沿|桌面|木桌|石台|展台)", "", shot["visual"])
            if TABLE_SCENE.search(visual) or (mode != "flatlay" and re.search("平铺|俯拍", visual)):
                raise ValueError(f"第 {i} 张空景与{PRESENTATIONS[mode]}冲突，请重写 visual 并核对拍摄角度。")
    return mode


def composition_prompt(mode, x, y, width):
    if mode == "tabletop":
        return (f"画面从左向右 {x}% 处，距顶部 {y}% 的位置是放置基线。为占画宽 {width}% 的主体"
                "向上留出干净空间，承托面平稳，不要画出商品或它的倒影。")
    view = {"flatlay": "垂直俯拍平铺底面，整幅为平整连续的材质，不出现桌沿或地平线。",
            "hanging": "正面挂拍，使用干净的竖直墙面，衣架及挂点随原片保留，背景不要再画支架或桌面。",
            "display": "正面平视的无缝影棚空景，背景与地面平滑过渡，不出现人台、衣架或道具。"}[mode]
    return view + f"在水平中心 {x}%、底边距顶部 {y}% 的位置向上预留占画宽 {width}% 的干净空间。"


def load_brief(path, preserve=False):
    brief = json.loads(local_input(path, {".json"}).read_text(encoding="utf-8-sig"))
    if preserve:
        if not isinstance(brief, dict):
            raise ValueError("Expected a product brief.")
        cutout = brief.pop("cutout", None)
        validate_cutout(cutout)
        protect = brief.pop("protect", [])
        if (not isinstance(protect, list) or len(protect)>32 or
                any(not numbers(box, 4, 1000) or box[0]>=box[2] or box[1]>=box[3] for box in protect)):
            raise ValueError("Expected protect rectangles [left, top, right, bottom] in 0..1000.")
    validate_fields(brief, ("product", "goal", "scene", "identity", "style", "model", "reason", "shots"), ("unknowns", "presentation", "category"))
    shots = brief.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ValueError("Plan at least one shot.")
    for shot in shots:
        if preserve:
            layout = shot.pop("layout", None) if isinstance(shot, dict) else None
            if not numbers(layout, 3, 100):
                raise ValueError("Expected [center, baseline, width] percentages.")
            x, y, w = layout
            if not (y > 0 and 0 < w <= 2 * min(x, 100 - x)):
                raise ValueError("Keep the complete product inside the frame.")
        validate_fields(shot, ("title", "visual", "check"))
        if preserve:
            shot["layout"] = layout
    if preserve:
        brief["cutout"] = cutout
        brief["protect"] = protect
    if len({shot["visual"] for shot in shots}) != len(shots):
        raise ValueError("Give each shot a distinct visual direction.")
    scene = json.loads(CATALOG.read_text(encoding="utf-8")).get(brief["scene"])
    if not scene:
        raise ValueError("Unknown scene. Use scene_compare.py to see available scenes.")
    brief["presentation"] = presentation_for(brief, preserve)
    return brief, scene


def options(args):
    if args.model == NANO:
        if args.quality or (args.size and args.size not in SIZES):
            raise ValueError("Use a Gemini size tier without --quality.")
        return ["--model", NANO, "--size", args.size or "1K", "--aspect-ratio", args.aspect_ratio or "1:1"]
    if args.aspect_ratio or (args.size and not re.fullmatch(r"[1-9]\d{1,4}x[1-9]\d{1,4}", args.size)):
        raise ValueError("Use pixel dimensions without --aspect-ratio for Sunburst.")
    return ["--model", SUN, "--async", "--size", args.size or "1024x1536", "--quality", args.quality or "low"]


def estimate(plan, *, gallery=False):
    cost = plan["cost"]
    n = plan["new_submissions"]
    if cost["estimated_total_usd"] is not None:
        return cost
    # Keep comparable historical charges separate from live USD quotes.
    if gallery and (plan["operation"] != "generate" or plan["provider"] != "xingtu"):
        return cost
    wide = gallery and plan["size"] == "3456x2400"
    if (plan["model"] == SUN and plan["quality"] == "max" and (plan["size"] == "2400x3456" or wide)
            and (not gallery or (plan["asynchronous"] and plan["output_format"] == "png"))):
        unit, label = "0.201", "美元（折前）"
    elif (plan["model"] == NANO and plan["size"] == "4K"
          and plan["aspect_ratio"] in (("2:3", "3:2") if gallery else ("2:3",))):
        unit, label = "1.25", "余额单位"
    else:
        return cost
    operation = plan["operation"]
    sample = "文生图" if operation == "generate" else "改图"
    day = "26" if gallery else "25"
    return dict(source=f"xingtu_{operation}_sample_2026-12-{day}", unit=label, per_image=unit,
                total=format(Decimal(unit) * n, "f"),
                note=f"按星途 2026 年 12 月 {day} 日同规格{sample}样本估算，未查询当前账户价格。")


def amount(cost):
    if "total" in cost:
        return cost["total"] + " " + cost["unit"]
    value = cost["estimated_total_usd"]
    return value + " 美元" if value is not None else "单价待确认"


def preview(folder, scope, flags, price, preserve):
    script = "run_image_batch.py" if preserve else "run_image_edit_batch.py"
    command = [str(ROOT / "scripts" / script), "--manifest", str(folder / (scope + ".tsv")),
               "--out-dir", str(folder / ("backgrounds" if preserve else "images")), "--results", scope + "-results.json",
               "--concurrency", "1", "--timeout", "900", *flags]
    if scope == "series":
        command.append("--skip-existing")
    return preview_command(command, price)


def preview_command(command, price=None, *, gallery=False):
    preview_args = command + ["--preview"]
    if price is not None:
        preview_args.extend(["--unit-price-usd", price])
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", *preview_args], capture_output=True)
    if result.returncode:
        raise ValueError("Preview failed. Preserve the workspace and verify the inputs and original jobs.")
    plan = json.loads(result.stdout)
    if plan["submitted"] or plan["review_rows"] or plan["new_submissions"] != plan["count"]:
        raise ValueError("Unexpected output state. Reconcile the original jobs.")
    return dict(preview_args=preview_args, plan=plan, estimate=estimate(plan, gallery=gallery))


def sample_note(scene, plan):
    variant = "nano" if plan["model"] == NANO else "sunburst"
    sample = scene["sample"][variant]
    if ("reference" not in scene or sample["size"] != plan["size"] or sample.get("quality") != plan["quality"]
            or (variant == "nano" and plan["aspect_ratio"] != "2:3")):
        return "该场景没有同规格改图耗时样本。"
    return (f"星途 {scene['sample']['date']}「{scene['title']}」同规格改图 1 张，"
            f"用时 {sample['elapsed_seconds']:.1f} 秒，含传输与保存。仅供参考。")


def framing_note(brief):
    if "cutout" in brief and len(brief["shots"]) >= 3:
        widths = [shot["layout"][2] for shot in brief["shots"]]
        if max(widths) - min(widths) < 15:
            return "这组商品占宽接近。建议用一张环境远景拉开差异，固定构图的对照组可保留。"
    return ""


def proposal(brief, ref, prompts, first, series, timing):
    plan = first["plan"]
    spec = ("Sunburst · " + plan["size"] + " · " + plan["quality"] if plan["model"] == SUN
            else "Nano Banana 3 · " + plan["size"] + " · " + plan["aspect_ratio"])
    note = "确认提交后才会将参考图和对应提示词发给星途。"
    mode = "参考图改图 · 模型可能改写文字和数字，需逐字对照原图。"
    if "cutout" in brief:
        note = "仅提交空景提示词。背景完成后还需本机合成与验收。"
        if brief.get("blend"):
            note += " 开启场景融合，实际摆位可能根据桌面调整。"
            note += f'已设 {len(brief["protect"])} 个原色保护区。' if brief["protect"] else "没有指定保护区，关闭主体调色。"
        mode = ('商品保真 · 原图留在本机，按原比例合成。'
                '<a href="studio.html">先核对轮廓和构图 →</a>')
    if brief["presentation"]:
        mode = PRESENTATIONS[brief["presentation"]] + " · " + mode
    cards = []
    for i, (shot, prompt) in enumerate(zip(brief["shots"], prompts), 1):
        layout = ""
        if "layout" in shot:
            x, y, w = shot["layout"]
            layout = f'<small>原图占宽 {w}%　·　水平中心 {x}%　·　底边 {y}%</small>'
        cards.append(f'<article><div class="no">{i:02d}</div><div><h3>{escape(shot["title"])}</h3>{layout}'
                     f'<p>{escape(shot["visual"])}</p><p class="check">验收时看　{escape(shot["check"])}</p>'
                     f'<details><summary>查看完整提示词</summary><pre>{escape(prompt)}</pre></details></div></article>')
    template = Template((ROOT / "scripts" / "creative_plan.html").read_text(encoding="utf-8"))
    return template.substitute(mode=mode, disclosure=note, framing=framing_note(brief), timing=escape(timing), product=escape(brief["product"]), goal=escape(brief["goal"]),
                               identity=escape(brief["identity"]), unknowns=escape(brief.get("unknowns", "")),
                               style=escape(brief["style"]), reason=escape(brief["reason"]), spec=escape(spec),
                               image=escape(ref.as_uri()), count=len(cards), cards="".join(cards),
                               first=escape(amount(first["estimate"])), series=escape(amount(series["estimate"])),
                               note=escape(first["estimate"]["note"]))


def validate_composition_size(args):
    if args.size == "8K":
        raise ValueError("Local composition supports Nano up to 4K. Confirm a smaller tier before continuing.")
    if args.model == SUN:
        width, height = map(int, (args.size or "1024x1536").split("x"))
        if max(width, height) > 16384 or width * height > 50_000_000:
            raise ValueError("Background too large for local composition.")


def prepare(args, *, commerce_shot=None):
    if args.blend and not args.preserve:
        raise ValueError("Use --blend with --preserve to keep the product local.")
    brief, scene = load_brief(args.brief, args.preserve)
    if brief["model"] not in (SUN, NANO):
        raise ValueError("Choose the Sunburst or Nano Banana 3 model ID in the brief.")
    if args.blend and brief["presentation"] != "tabletop":
        raise ValueError("场景融合仅用于桌拍，平铺和挂拍请保留 --preserve 并移除 --blend。")
    brief["blend"] = args.blend
    args.model = brief["model"]
    flags = options(args)
    if args.preserve:
        validate_composition_size(args)
    ref = local_input(args.reference, {".png", ".jpg", ".jpeg", ".webp"})
    fmt = ref.suffix[1:].lower()
    data = ref.read_bytes()
    if args.preserve and brief["cutout"] == "alpha" and fmt not in ("png", "webp"):
        raise ValueError("Alpha mode needs a transparent PNG or static WebP. Otherwise trace the outline.")
    validate_image_bytes(data, "jpeg" if fmt == "jpg" else fmt)
    if args.preserve and fmt == "webp" and not valid_webp(data, static=True):
        raise ValueError("请使用静态 WebP，动画无法保持同一帧。")
    folder = local_path(args.workspace)
    if folder == ROOT or ROOT in folder.parents:
        raise ValueError("Choose a separate workspace outside the installed Skill.")
    if args.unit_price_usd is not None and not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8})?", args.unit_price_usd):
        raise ValueError("Invalid unit price.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)

    def put(name, data):
        write_atomic(folder / name, data.encode("utf-8"), force=False)

    if commerce_shot is not None:
        put(".commerce-shot", commerce_shot)
    rows, prompts = [], []
    ext = "jpg" if args.model == NANO else "png"
    for i, shot in enumerate(brief["shots"], 1):
        if args.preserve:
            x, y, width = shot["layout"]
            prompt = "\n\n".join([
                "只生成空场景底图。画面中不要放入主体商品、人物、文字、标识或占位框。",
                shot["visual"],
                composition_prompt(brief["presentation"], x, y, width)])
        else:
            identity = "以所附商品图为唯一产品参考。" + brief["identity"]
            sections = ([shot["visual"], identity, brief["style"]] if commerce_shot is not None
                        else [identity, brief["style"], shot["visual"]])
            prompt = "\n\n".join([*sections, "只呈现可核实的商品特征，不添加未提供的功效、价格、认证或规格。"])
            if brief["presentation"]:
                prompt = "拍摄方式为" + PRESENTATIONS[brief["presentation"]] + "。\n\n" + prompt
        prompts.append(prompt)
        put(f"prompts/{i:02d}.txt", prompt + "\n")
        fields = [f"prompts/{i:02d}.txt", f"{i:02d}.{ext}"]
        if not args.preserve:
            fields.insert(1, str(ref))
        rows.append("\t".join(fields) + "\n")
    put("first.tsv", rows[0])
    put("series.tsv", "".join(rows))
    first = preview(folder, "first", flags, args.unit_price_usd, args.preserve)
    series = preview(folder, "series", flags, args.unit_price_usd, args.preserve)
    previews = dict(first=first, series=series)
    if args.preserve:
        plan = first["plan"]
        size = (list(map(int, plan["size"].split("x"))) if args.model == SUN else
                list(map(int, plan["aspect_ratio"].split(":"))))
        config = dict(sha256=hashlib.sha256(data).hexdigest(), cutout=brief["cutout"],
                      layouts=[shot["layout"] for shot in brief["shots"]], size=size, ext=ext)
        config.update(blend=args.blend, protect=brief["protect"], presentation=brief["presentation"])
        if commerce_shot is not None:
            config["check_protection"] = True
        previews["placement"] = config
        # Only validated numbers, constants and the digest enter the script. Never embed product data.
        template = (ROOT / "scripts" / "studio.html").read_text(encoding="utf-8")
        template = template.replace("/*FUSION*/", (ROOT / "scripts" / "fusion.js").read_text(encoding="utf-8"))
        put("studio.html", template.replace("/*PLAN*/null", json.dumps(config, allow_nan=False)))
        timing = "背景生成和本机合成分开进行，暂无同流程耗时样本。"
    else:
        timing = sample_note(scene, first["plan"])
    put("proposal.html", proposal(brief, ref, prompts, first, series, timing))
    put("previews.json", json.dumps(previews, ensure_ascii=False, indent=2))
    return dict(submitted=0, operation=first["plan"]["operation"], presentation=brief["presentation"],
                studio=str(folder / "studio.html") if args.preserve else None, framing=framing_note(brief),
                proposal=str(folder / "proposal.html"), previews=str(folder / "previews.json"),
                timing=timing, model=args.model, count=len(rows), first=first["estimate"], series=series["estimate"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brief", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
    parser.add_argument("--preserve", action="store_true", help="Plan background generation with local product placement")
    parser.add_argument("--blend", action="store_true", help="Locally estimate the tabletop, shadows and ambient light")
    parser.add_argument("--size")
    parser.add_argument("--quality", choices=("low", "medium", "high", "max"))
    parser.add_argument("--aspect-ratio", choices=RATIOS)
    parser.add_argument("--unit-price-usd")
    try:
        doc = prepare(parser.parse_args())
    except FileExistsError:
        parser.error("Existing workspace or file. Keep the original plans and verify existing orders.")
    except (ValueError, OSError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(doc, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8", indent=2))


if __name__ == "__main__":
    main()
