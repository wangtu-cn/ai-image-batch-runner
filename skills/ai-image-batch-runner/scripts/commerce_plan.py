"""Build a local merchandising plan from Codex observations. Never place an order."""
from __future__ import annotations

import argparse
from html import escape
import json
from pathlib import Path
import re
import sys
from string import Template

import batch_preview
from batch_state import digest, write_atomic
import creative_plan as creative
import product_identity as identity_card
from image_validation import valid_webp, validate_image_bytes
from provider_config import XINGTU_BASE_URL
from apparel_constraints import (model_constraint, normalize_garment_gender,
                                 require_model_gender, single_frame_constraint)

# Text here describes what to collect and check, never asserts a product fact.
PROFILES = {
    "garment": ("服装", "背面或侧面", "接缝、纹样或特色部件", "同款尺码表",
                "核对纹样、版型与配件。模特展示不能证明真实上身尺寸。"),
    "digital": ("数码", "侧面或背面", "铭牌、接口或刻度", "型号与规格",
                "逐字核对型号、数字和单位，不推测接口功能、兼容性或标配。"),
    "beauty": ("美妆", "包装背面", "色号、瓶口或标签", "色号与净含量",
               "保留包装和原色，不能从瓶身推断功效或上肤效果。"),
    "food": ("食品", "包装背面", "配料和规格标签", "配料与净含量",
             "核对销售单位与包装数量，场景搭配物不算赠品，不推断营养信息。"),
    "accessory": ("鞋包", "鞋底或包内", "走线、扣件或标记", "尺码或尺寸",
                  "核对单只或成双、提手镂空及五金，不推算容量或内部结构。"),
    "home": ("家居", "侧面或背面", "结构与连接部位", "带单位的尺寸",
             "核对支撑和摆放比例。场景不能证明尺寸、承重或安装条件。"),
}
VIEWS = {
    "flatlay": ("平铺", "垂直俯拍，完整展开，保留自然褶皱。只改变摆放，对齐原片接缝和边缘，"
                "不为铺平而增加布幅、放大印花或改动裁片形状。"),
    "hanging": ("挂拍", "正面挂拍，展示衣架与挂点。衣架只作支撑，衣物自然垂落，不拉伸或遮挡关键细节。"),
    "model": ("成年模特上身", "自然站姿，人物适应原款，手臂和头发避开关键细节。"
              "保持原款剪裁，图案仅沿实际褶皱连续弯曲。"),
    "scene": ("保留原片换景", "只生成空背景，先核对主体轮廓、原色保护区和落点，再在本机合成。"),
}
GARMENT_PARTS = {
    "upper": "保留上装原有的开口形状、衣身比例和下缘轮廓。",
    "lower": "下装从腰头到下缘完整可见，保持原有宽度和长度比例。",
    "onepiece": "保留连身衣物从上至下的整体廓形和分片位置。",
}
HANGING_SUPPORTS = {
    "shoulders": "用衣架承托肩部，保持原肩线和开口深浅。",
    "waist_clips": "用裤夹夹住腰头两侧，夹点避开扣件，不拉宽腰头。",
    "straps": "用原有吊带挂在衣架上，保持吊带数量和连接位置。",
}
METHODS = {"original": "实拍原片", "layout": "本机排版", "edit": "参考图改图", "background": "空景 + 本机合成"}
KEEP_POSES = ("flatlay", "hanging", "display")
STATES = {"review": "可送审", "layout": "可排版", "missing": "待补资料", "conflict": "待核对",
          "planned": "可预览", "blocked": "暂不安排"}


def validate_features(features):
    if not isinstance(features, list) or not 1 <= len(features) <= 8:
        raise ValueError("请列出本款 1 至 8 个能在原片上核对的细节。")
    names = set()
    for feature in features:
        creative.validate_fields(feature, ("name", "keep"))
        name = feature["name"]
        if (name.casefold() in names or len(name) > 24 or len(feature["keep"]) > 160
                or not name.isprintable() or not feature["keep"].isprintable()):
            raise ValueError("请用不重复的短名称和单行文字描述商品细节。")
        names.add(name.casefold())


def shot_direction(info, view):
    """Use only the structure specified in the brief, never guess from a SKU or name."""
    direction = VIEWS[view][1]
    if view == "scene":
        return direction
    part = info.get("garment_part")
    if view == "hanging":
        support = info.get("hanging_support")
        if support:
            direction += HANGING_SUPPORTS[support]
        elif part == "lower":
            direction += "从腰头承托，避免遮挡腰头细节。"
    if view == "model":
        direction += model_constraint(require_model_gender(info.get("garment_gender")))
        direction += single_frame_constraint()
    return direction + GARMENT_PARTS.get(part, "")


def read_brief(path):
    info = json.loads(creative.local_input(path, {".json"}).read_text(encoding="utf-8-sig"))
    if not isinstance(info, dict):
        raise ValueError("请提供单款商品简报。")
    spec = info.pop("spec", {"state": "unknown"})
    features = []
    if "features" in info:
        features = info.pop("features")
        validate_features(features)
    locked_text = info.pop("locked_text", None)
    forbidden_changes = info.pop("forbidden_changes", None)
    creative.validate_fields(info, ("product", "sku", "category", "channel", "identity"),
                             ("style", "unknowns", "identity_conflict", "focus", "source_pose",
                              "garment_part", "hanging_support", "garment_gender"))
    # v1.9 declarations are validated before any workspace is created. They are
    # merchant-provided locks, never claims inferred from pixels.
    info["locked_text"] = identity_card.declarations(locked_text, "locked_text")
    info["forbidden_changes"] = identity_card.declarations(forbidden_changes, "forbidden_changes")
    if "source_pose" in info and (info["category"] != "garment"
                                  or info["source_pose"] not in (*KEEP_POSES, "model", "unknown")):
        raise ValueError("服装原片姿态应为 flatlay、hanging、display、model 或 unknown。")
    part, support = info.get("garment_part"), info.get("hanging_support")
    if "garment_gender" in info:
        if info["category"] != "garment":
            raise ValueError("garment_gender 只适用于服装。")
        info["garment_gender"] = normalize_garment_gender(info["garment_gender"])
    if part and (info["category"] != "garment" or part not in GARMENT_PARTS):
        raise ValueError("服装结构可选 upper、lower 或 onepiece，无法确认时省略。")
    if support and (info["category"] != "garment" or support not in HANGING_SUPPORTS):
        raise ValueError("挂拍支撑可选 shoulders、waist_clips 或 straps，无法确认时省略。")
    if (part == "lower" and support == "shoulders") or (part == "upper" and support == "waist_clips"):
        raise ValueError("挂拍支撑与服装结构冲突，请核对承托位置。")
    if features:
        info["features"] = features
    if info["category"] not in PROFILES:
        raise ValueError("请选择支持的商品品类。")
    if not isinstance(spec, dict) or spec.get("state") not in ("unknown", "confirmed", "conflict"):
        raise ValueError("请核对规格资料状态。")
    fields = {"unknown": (), "confirmed": ("source", "value"), "conflict": ("reason",)}
    creative.validate_fields(spec, ("state", *fields[spec["state"]]))
    return info, spec


def inspect_photo(path):
    path = creative.local_input(path, {".png", ".webp", ".jpeg", ".jpg"})
    data = path.read_bytes()
    fmt = path.suffix[1:].lower()
    validate_image_bytes(data, "jpeg" if fmt == "jpg" else fmt)
    if fmt == "webp" and not valid_webp(data, static=True):
        raise ValueError("请选择单帧商品照片。")
    return path, digest(data)


def collect(args, sku):
    reference, fingerprint = inspect_photo(args.reference)
    assets = {"reference": dict(sha256=fingerprint, sku=sku)}
    links = {"reference": reference}
    seen = set()
    for role, item, path in args.photo:
        if role not in ("front", "angle", "detail") or role in assets or item != sku:
            raise ValueError("实拍角色须唯一且属于同一款同一规格。请将不同款式分开策划。")
        source, checksum = inspect_photo(Path(path))
        if checksum in seen:
            raise ValueError("同一张实拍不能充当不同角度。细节说明会自动复用近照。")
        seen.add(checksum)
        assets[role] = dict(sha256=checksum, sku=sku)
        links[role] = source
    return assets, links


def listing(info, spec, assets):
    _, angle, detail, label, _ = PROFILES[info["category"]]
    detail = info.get("focus", detail)
    rows = []
    for num, role, title, tip in [
        ("M1", "front", "正面全貌", "确认是同款实拍，主体完整，数量与在售规格相符。"),
        ("M2", "angle", angle + "实拍", "换一个真实视角，和正面照对比，不用推演补全。"),
        ("M3", "detail", "局部近照", "看清" + detail + "，放大后仍能辨认。"),
    ]:
        ready = role in assets
        rows.append(dict(id=num, title=title, method="original", state="review" if ready else "missing",
                         evidence=[role] if ready else [], note=tip))
    rows.append(dict(id="D1", title="款式与细节说明", method="layout",
                     state="layout" if "detail" in assets else "missing",
                     evidence=["detail"] if "detail" in assets else [],
                     note="复用 M3，对照近照排版，只描述能看清的外观。" if "detail" in assets
                     else "等 M3 近照后排版。同一份素材可用于两处。"))
    confirmed = spec["state"] == "confirmed"
    rows.append(dict(id="D2", title=label, method="layout",
                     state={"confirmed": "layout", "unknown": "missing", "conflict": "conflict"}[spec["state"]],
                     evidence=["spec"] if confirmed else [],
                     note=(spec["value"] + "　依据 · " + spec["source"]) if confirmed else
                     spec.get("reason", "缺少商家确认的资料，先省略这一页。")))
    if info.get("identity_conflict"):
        for row in rows:
            row.update(state="conflict", evidence=[], note="先确认商品与规格是否一致。")
    return rows


def resolve_pose(info, keep, requested):
    """Select the local foreground before quoting. One campaign has one upload policy."""
    source = info.get("source_pose")
    if keep:
        if info["category"] != "garment" or keep not in KEEP_POSES or source not in (None, keep):
            raise ValueError("请核实原片姿态。只能按已有的服装平铺、挂拍或立体展示换景。")
        return keep
    if source in KEEP_POSES and (source in requested or "scene" in requested):
        if len(requested) != 1:
            raise ValueError(f"同姿态请用 --keep-pose {source} 单独预览空景。其他拍法另建改图方案，分别核对上传与费用。")
        return source
    return None


def marketing(args, info, pose):
    if len(set(args.marketing)) != len(args.marketing):
        raise ValueError("所选展示图有重复。")
    rows = []
    for index, view in enumerate(["scene"] if pose else args.marketing, 1):
        background = view == "scene"
        if (info["category"] == "garment" and background and not pose) or (info["category"] != "garment" and not background):
            raise ValueError("服装可规划平铺、挂拍、模特展示。其他品类可规划保留原片换景。")
        title, note = VIEWS[view][0], shot_direction(info, view)
        if pose:
            title = "保留原片" + creative.PRESENTATIONS[pose] + "换景"
            note = "按原片姿态在本机合成，仅生成空景。请先检查抠图轮廓、细小配件和清晰度。"
            if pose == "hanging" and info.get("hanging_support"):
                note += "挂具沿用原片，若与要求不符，请补拍。"
        elif not background:
            note += "模型会重绘商品。若细节必须原样保留，请改用目标姿态的实拍。"
        blocked = None
        if info.get("identity_conflict"):
            blocked = "先解决商品身份冲突。"
        elif args.local_only:
            blocked = "仅本机处理。请补对应实拍或复用本机已有素材。"
        elif not background and args.no_upload:
            blocked = "不上传原图。改姿态请补对应实拍。"
        rows.append(dict(id=f"C{index}", view=view, title=title,
                         method="background" if background else "edit",
                         state="blocked" if blocked else "planned", evidence=["reference"],
                         note=blocked or note, requires_photo_upload=not background))
    return rows


def budget(args, rows):
    """Forecast for a fresh plan, without manufacturing a runner plan ID or reading orders."""
    jobs = [r for r in rows if r["state"] == "planned"]
    creative.options(args)
    nano = args.model == creative.NANO
    if any(r["method"] == "background" for r in jobs):
        creative.validate_composition_size(args)
    if args.unit_price_usd is not None and not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8})?", args.unit_price_usd):
        raise ValueError("请提供非负的美元单价。")
    config = dict(model=args.model, size=args.size or ("1K" if nano else "1024x1536"),
                  quality=None if nano else args.quality or "low",
                  aspect_ratio=(args.aspect_ratio or "1:1") if nano else None)
    pricing = argparse.Namespace(**config, unit_price_usd=args.unit_price_usd, asynchronous=not nano,
                                 output_format="jpeg" if nano else "png")
    operation = "generate" if jobs and jobs[0]["method"] == "background" else "edit"

    def cost(n):
        return creative.estimate(dict(**config, operation=operation, new_submissions=n,
                                     cost=batch_preview.estimate(pricing, XINGTU_BASE_URL, n)))

    count = len(jobs)
    # All selected shots use the same model, specification and operation.
    prices = [cost(n) for n in range(count + 1)]
    first, rest = min(1, count), max(0, count - 1)
    estimate = dict(count=count, first_id=jobs[0]["id"] if jobs else None,
                    photo_submissions=sum(r["requires_photo_upload"] for r in jobs),
                    spec=config if jobs else None, first=prices[first], total=prices[count],
                    after_first=prices[rest], live_quote=None)
    return estimate, prices


def next_step(info, rows):
    if "identity_conflict" in info:
        return "请先核对同款身份。" + info["identity_conflict"]
    todo = [r for r in rows if r["state"] in ("missing", "conflict")]
    if not todo:
        return "资料已齐，请人工核对商品、销售单位和渠道要求，再决定采用哪些图。"
    item = todo[0]
    if item["id"] == "M1":
        return "先确认这张参考图是否为在售同款的正面实拍。若不是，请补一张完整正面照。"
    return ("请核对" if item["state"] == "conflict" else "请补充") + item["title"] + "。" + item["note"]


def render(plan, links, prices):
    info = plan["product"]
    category, _, _, _, check = PROFILES[info["category"]]
    ready = plan["ready"]
    cards = []
    for row in plan["items"]:
        state = row["state"]
        photo = ""
        if row["evidence"] and row["evidence"][0] in ("front", "angle", "detail"):
            url = escape(links[row["evidence"][0]].as_uri())
            photo = f'<a href="{url}" target="_blank" rel="noopener noreferrer">查看实拍 ↗</a>'
        select = ""
        if state == "planned":
            select = f'<input type="checkbox" checked aria-label="选入{escape(row["title"])}" value="{row["id"]}">'
        cards.append(f'<article class="{state}"><span class="id">{row["id"]}</span>'
                     f'<div><h3>{select}{escape(row["title"])}</h3>'
                     f'<p>{escape(row["note"])}</p>{photo}</div>'
                     f'<div class="right"><b>{STATES[state]}</b><small>{METHODS[row["method"]]}</small></div></article>')
    cfg = plan["estimate"]["spec"]
    model = ""
    if cfg:
        model = ("Sunburst" if cfg["model"] == creative.SUN else "Nano Banana 3")
        model += " · " + cfg["size"] + " · " + (cfg["quality"] or cfg["aspect_ratio"])
    amounts = [creative.amount(p).replace(" 美元（折前）", " 美元") for p in prices]
    labels = [[amounts[min(1, n)], amounts[n], amounts[max(0, n - 1)]] for n in range(len(amounts))]
    if plan["estimate"]["total"].get("unit") == "美元（折前）":
        model += " · 历史折前估算"
    disclosure = ("若后续提交，原图随每张改图独立上传。AI 示意需与实拍分开，逐张检查变形。"
                  if plan["estimate"]["photo_submissions"] else
                  "若后续生成，只提交空景描述，商品留在本机。合成前请确认原图轮廓和保护区。")
    if not cfg:
        disclosure = "当前仅整理本机资料，无需上传或生图。"
    features = "".join(f'<li><b>{escape(row["name"])}</b>{escape(row["keep"])}</li>'
                       for row in info.get("features", []))
    template = Template((creative.ROOT / "scripts/commerce_plan.html").read_text(encoding="utf-8"))
    return template.substitute(
        product=escape(info["product"]), sku=escape(info["sku"]), channel=escape(info["channel"]),
        features=f'<b>本款须保留</b><ol>{features}</ol>' if features else "",
        category=category, image=escape(links["reference"].as_uri()), identity=escape(info["identity"]),
        unknowns=escape(info.get("unknowns", "未提供其他资料，未确认的内容先省略。")),
        style=escape(info.get("style", "优先保留原色、标记和真实比例。")), check=check,
        next=escape(plan["next"]), ready=ready, listing="".join(cards[:5]),
        marketing="".join(cards[5:]) or '<p class="empty">未选择展示图。如需试稿，请告诉 Codex 想看的拍法。</p>',
        model=escape(model), disclosure=disclosure, note=escape(prices[-1]["note"]),
        quotes=escape(json.dumps(labels, ensure_ascii=False)), count=len(prices)-1,
        first=escape(labels[-1][0]), total=escape(labels[-1][1]), rest=escape(labels[-1][2]))


def prepare(args):
    info, spec = read_brief(args.brief)
    assets, links = collect(args, info["sku"])
    card = identity_card.build(info, assets)
    items = listing(info, spec, assets)
    pose = resolve_pose(info, args.keep_pose, args.marketing)
    extra = marketing(args, info, pose)
    estimate, prices = budget(args, extra)
    plan = dict(product=info, identity_card=card, spec=spec, assets=assets, items=items + extra, next=next_step(info, items),
                ready=sum(r["state"] in ("review", "layout") for r in items), estimate=estimate,
                keep_pose=pose,
                local_only=args.local_only, no_upload=bool(args.no_upload or args.local_only or pose),
                review_version=2, preview=True, submitted=0, uploads=0)
    page = render(plan, links, prices)
    folder = creative.local_path(args.workspace)
    if folder == creative.ROOT or creative.ROOT in folder.parents:
        raise ValueError("请在 Skill 安装目录外创建新方案。")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    write_atomic(folder / "plan.json", json.dumps(plan, ensure_ascii=False, indent=2).encode(), force=False)
    write_atomic(folder / "proposal.html", page.encode(), force=False)
    return dict(proposal=str(folder / "proposal.html"), plan=str(folder / "plan.json"),
                next=plan["next"], ready=plan["ready"], estimate=estimate, keep_pose=pose, submitted=0, uploads=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brief", type=Path, required=True)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--photo", nargs=3, action="append", default=[], metavar=("ROLE", "SKU", "PATH"),
                        help="Merchant-confirmed original front, angle or detail shot of this SKU")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--marketing", nargs="+", choices=VIEWS, default=[])
    mode.add_argument("--keep-pose", choices=KEEP_POSES, help="服装沿用已有姿态，仅生成空景")
    parser.add_argument("--no-upload", action="store_true", help="Keep product photos local")
    parser.add_argument("--local-only", action="store_true", help="Exclude all online production")
    parser.add_argument("--model", choices=(creative.SUN, creative.NANO), default=creative.SUN)
    parser.add_argument("--quality", choices=("low", "medium", "high", "max"))
    parser.add_argument("--size")
    parser.add_argument("--aspect-ratio", choices=creative.RATIOS)
    parser.add_argument("--unit-price-usd")
    try:
        result = prepare(parser.parse_args())
    except FileExistsError:
        parser.error("工作区已存在，请保留旧方案并另选目录。")
    except OSError:
        parser.error("无法读取本机素材或写入新方案。请检查文件与权限。")
    except (ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8", indent=2))


if __name__ == "__main__":
    main()
