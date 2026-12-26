"""Turn a Codex-interpreted visual brief into one offline suggestion, never an order."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
from statistics import median
from types import SimpleNamespace

from batch_timing import measured
from prompt_review import review
from creative_plan import NANO, RATIOS, SIZES, SUN, local_path, options, preview_command, validate_fields

MODEL_NAMES = {"sunburst": SUN, "nano": NANO}
FRAMES = {"portrait": "竖版", "landscape": "横版", "square": "方形"}
# Proposed exact-ratio sizes, not claims about service support. Bare orientations
# use the measured case settings. 2400x3456, for example, is not exactly 2:3.
PIXELS = {"1:1": "2048x2048", "2:3": "2048x3072", "3:2": "3072x2048",
          "3:4": "1920x2560", "4:3": "2560x1920", "4:5": "2048x2560", "5:4": "2560x2048",
          "9:16": "1440x2560", "16:9": "2560x1440", "21:9": "3584x1536"}


def unique_fields(entries):
    obj = dict(entries)
    if len(obj) != len(entries):
        raise ValueError("Duplicate fields in the recommendation brief.")
    return obj


def read_json(stream, limit):
    raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("Creative brief input is too large.")
    try:
        return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Expected UTF-8 JSON on stdin.") from None


def brief_fields(brief):
    if not isinstance(brief, dict):
        raise ValueError("Expected a single recommendation brief.")
    flags = ("recoverable", "draft", "white_background", "no_text")
    for key in flags:
        if key in brief and type(brief[key]) is not bool:
            raise ValueError("Use booleans for brief flags.")
    fields = {k: v for k, v in brief.items() if k not in (*flags, "copy", "labels", "transition", "framing",
                                                          "margin_percent", "label_count", "copy_count")}
    optional = ("composition", "check", "avoid", "model", "format", "frame", "ratio", "size", "quality")
    if set(fields) - {"goal", "subject", "visual", *optional}:
        raise ValueError("Unsupported field. Use text-only inputs from the recommendation guide.")
    strings = list(fields.values())
    validate_fields(fields, ("goal", "subject", "visual"), optional)
    if "transition" in brief:
        obj = brief["transition"]
        if not isinstance(obj, dict):
            raise ValueError("Use origin, target and keep for a continuous transition.")
        strings.extend(obj.values())
        fields["transition"] = dict(obj)
        validate_fields(fields["transition"], ("origin", "target", "keep"))
    if "framing" in brief:
        f = brief["framing"]
        if not isinstance(f, dict):
            raise ValueError("Expected a framing object.")
        f = dict(f)
        margins = f.pop("margins", {})
        if (not isinstance(margins, dict) or set(margins) - {"left", "right", "top", "bottom"}
                or any(type(v) is not int or not 0 < v < 100 for v in margins.values())):
            raise ValueError("Use whole percentages for individual margins.")
        validate_fields(f, ("view",), ("position", "edges", "extension"))
        strings.extend(f.values())
        if f["view"] not in ("whole", "detail") or f.get("position", "center") not in (
                "center", "left", "right", "top", "bottom"):
            raise ValueError("Invalid framing view or position.")
        if "extension" in f and ("transition" not in fields or f["extension"] not in ("left", "right", "up", "down")):
            raise ValueError("Use a transition and a single direction for framing.extension.")
        fields["framing"] = dict(f, margins=margins)
    if "copy_count" in brief:
        count = brief["copy_count"]
        if type(count) is not int or count < 1:
            raise ValueError("Use a positive copy_count for literal lines.")
        fields["copy_count"] = count
    if "label_count" in brief:
        count = brief["label_count"]
        if fields["goal"] not in ("steps", "parts") or type(count) is not int or count < 1:
            raise ValueError("Use a positive label_count for steps or parts.")
        fields["label_count"] = count
    if "margin_percent" in brief:
        pct = brief["margin_percent"]
        if type(pct) is not int or not 0 < pct < 50:
            raise ValueError("Use an integer margin_percent from 1 to 49.")
        fields["margin_percent"] = pct
    for key in ("copy", "labels"):
        lines = brief.get(key, [])
        if not isinstance(lines, list):
            raise ValueError("Use a list of literal lines for copy and labels.")
        for line in lines:
            validate_fields({"line": line}, ("line",))
        strings.extend(lines)
        fields[key] = lines
    if any(re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", s) for s in strings):
        raise ValueError("Use a separate string per line, without control characters.")
    fields.update((key, brief.get(key, False)) for key in flags)
    fields.setdefault("avoid", "")
    return fields


def clarify(question):
    return dict(status="clarify", submitted=0, question=question)


def frame_of(width, height):
    return "square" if width == height else "landscape" if width > height else "portrait"


def choose(b, preferred, questions):
    model = b.get("model")
    if model in MODEL_NAMES.values():
        model = next(k for k, v in MODEL_NAMES.items() if v == model)
    if model and model not in MODEL_NAMES:
        raise ValueError("Unknown image model. Do not substitute another model.")
    fmt = b.get("format", "").lower()
    if fmt == "jpg":
        fmt = "jpeg"
    if fmt and fmt not in ("png", "webp", "jpeg"):
        raise ValueError("Expected PNG, JPEG or WebP.")
    quality, size = b.get("quality"), b.get("size", "")
    tier = size.upper() in SIZES
    if size and not tier and not re.fullmatch(r"[1-9][0-9]{1,4}x[1-9][0-9]{1,4}", size):
        raise ValueError("Use a pixel size or a Nano resolution tier.")
    if quality and quality not in ("low", "medium", "high", "max"):
        raise ValueError("Unsupported quality.")
    needs_sun = b["recoverable"] or fmt in ("png", "webp") or quality or (size and not tier)
    if (tier or model == "nano") and (needs_sun or model == "sunburst"):
        tier_note = " " + size.upper() if tier else ""
        questions.append(f"Nano Banana 3{tier_note} 使用同步 JPEG，不能按原单补下载。"
                         "Sunburst 支持 PNG、WebP 和异步查单，使用像素尺寸和画质参数。请确认保留哪项要求。")
    selected = model or ("sunburst" if needs_sun else "nano" if tier else preferred)
    return selected, fmt or ("jpeg" if selected == "nano" else "png")


def check_frame(b, landscape, questions):
    frame, ratio, size = b.get("frame"), b.get("ratio"), b.get("size")
    if (frame and frame not in FRAMES) or (ratio and ratio not in RATIOS):
        raise ValueError("Unsupported orientation or aspect ratio.")
    dimensions = {}
    if size and size.upper() not in SIZES:
        dimensions[size] = tuple(map(int, size.split("x")))
    if ratio:
        dimensions[ratio] = tuple(map(int, ratio.split(":")))
    if len(dimensions) == 2:
        (w, h), (rw, rh) = dimensions.values()
        if w * rh != h * rw:
            questions.append("指定的像素尺寸与比例不同。希望保留哪一项？")
    for value, (w, h) in dimensions.items():
        orientation = frame_of(w, h)
        if frame and orientation != frame:
            questions.append(f"{value} 是{FRAMES[orientation]}，与指定的{FRAMES[frame]}冲突，请确认最终画幅。")
    if dimensions and not frame:
        frame = frame_of(*next(iter(dimensions.values())))
    return frame or ("landscape" if landscape else "portrait")


def settings(b, selected, fmt, frame):
    nano = selected == "nano"
    size, ratio = b.get("size"), b.get("ratio")
    draft = b["draft"]
    quality = None
    if nano:
        size = size.upper() if size else "1K" if draft else "4K"
        ratio = ratio or dict(portrait="2:3", landscape="3:2", square="1:1")[frame]
    else:
        quality = b.get("quality", "low" if draft else "max")
        standard = (dict(portrait="1024x1536", landscape="1536x1024", square="1024x1024") if draft
                    else dict(portrait="2400x3456", landscape="3456x2400", square="2048x2048"))
        if draft and ratio in ("1:1", "2:3", "3:2"):
            size = size or standard[frame]
        size = size or (PIXELS[ratio] if ratio else standard[frame])
        ratio = None
    model = MODEL_NAMES[selected]
    flags = options(SimpleNamespace(model=model, size=size, quality=quality, aspect_ratio=ratio))
    return dict(model=model, model_args=flags + ["--output-format", fmt], frame=frame, size=size,
                quality=quality, aspect_ratio=ratio, output_format=fmt, asynchronous=not nano)


def compose(b, audit, frame):
    checks = [audit["check"], audit["framing_check"]]
    parts = [f"{FRAMES[frame]}单张画面，主体为{b['subject']}。", b["visual"].rstrip("。") + "。",
             audit["craft"].rstrip("。") + "。"]
    labels = b["labels"]
    if labels:
        order = "自上而下" if frame == "portrait" else "从左至右"
        if b["goal"] == "parts":
            order = "主图在上，局部在下" if frame == "portrait" else "主图在左，局部在右"
        kind = "局部" if b["goal"] == "parts" else "步骤"
        if audit["order"] is not None:
            order = audit["order"]
        layout = order + "，" if order else ""
        parts.append(f"{layout}恰好{len(labels)}个{kind}，图和标签按给定顺序一一对应。")
    if b["avoid"]:
        parts.append("画面排除" + b["avoid"].rstrip("。") + "。")
    if b["copy"] or labels:
        parts.append("只允许出现下列原文，逐字保留原文自带的空格、大小写、数字、引号和标点。")
        if b["copy"]:
            parts.append("画面文案按以下顺序逐行排印。\n" + "\n".join(b["copy"]))
        if labels:
            parts.append("各图的标签依次为\n" + "\n".join(labels))
        parts.append("以上为指定原文，不额外添加引号、编号或其他字样。")
        checks.append("逐字核对原文与顺序，画面没有额外文字")
    else:
        parts.append("画面无文字、数字、商标或水印。")
        checks.append("没有生成文字、数字、商标或水印")
    return "\n\n".join(parts), checks


def load_goals(examples: Path):
    path = examples / "scenes/goals.json"
    if path.resolve() != path or not path.is_file():
        raise ValueError("Missing recommendation guide. Check the installation.")
    goals = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(goals, dict):
        raise ValueError("Invalid recommendation guide.")
    return goals


def suggest(b, library, examples, goals):
    if b["goal"] not in goals:
        raise ValueError("Unknown creative goal. See examples/scenes/guide.md.")
    goal = goals[b["goal"]]
    if not b["copy"] and "blank" in goal:
        goal = {**goal, **goal["blank"]}
    if goal["model"] not in MODEL_NAMES:
        raise ValueError("Invalid case model. Check the installation.")
    item = library["cases"].get(goal["case"])
    if not item or item["evidence"]["status"] != "tested":
        raise ValueError("Missing tested case. Check the installation.")
    evidence = item["evidence"]
    prompt = (examples / item["prompt"]).read_text(encoding="utf-8")
    if hashlib.sha256(prompt.encode()).hexdigest() != evidence.get("prompt_sha256"):
        raise ValueError("Historical prompt changed. Check the installation.")
    if b["labels"] and b["goal"] not in ("parts", "steps"):
        raise ValueError("Only parts and steps take diagram labels.")
    questions = []
    key, fmt = choose(b, goal["model"], questions)
    frame = check_frame(b, item.get("landscape", False), questions)
    audit = review(b, goal, frame, questions)
    if questions:
        return clarify(" ".join(dict.fromkeys(questions)))
    spec = settings(b, key, fmt, frame)
    draft, checks = compose(b, audit, spec["frame"])
    reason = ""
    if b.get("model"):
        reason = "沿用指定模型。"
    elif key != goal["model"]:
        reason = ("优先满足指定的分辨率档位。" if key == "nano"
                  else "优先满足指定的图像格式、尺寸或画质要求。")
    result = evidence[key]
    if b["recoverable"]:
        reason = "需要异步查单，优先保留请求中断后继续查询的能力。"
    measured_size = result["pixels"].replace(" × ", "x")
    reference = (spec["size"] == measured_size and spec["quality"] == "max" and fmt == "png"
                 if key == "sunburst" else spec["size"] == "4K" and
                 spec["aspect_ratio"] == ("3:2" if item.get("landscape") else "2:3"))
    basis = goal["basis"] if key == goal["model"] else result["observation"]
    if audit["bleed"]:
        direction = "让背景延伸到指定画边，保留主要视觉关系"
        reason += "沿用海报类请求参数。缺少同题满版背景的实测样本，请以实际出图为准。"
    else:
        direction = goal["direction"]
        reason += f"《{item['title']}》中，{basis}"
    return dict(status="recommended", submitted=0, tested=False, category=item["category"],
                case=goal["case"], direction=direction, prompt=draft, checks=checks,
                reason=reason, risk=audit["risk"], same_settings=reference,
                changes=audit["changes"], timing=history(library, key, spec),
                source=dict(title=item["title"], date=evidence["date"], observation=result["observation"],
                            pixels=result["pixels"], takeaway=evidence["takeaway"], per_model=evidence["per_model"]),
                **spec)


def history(library, key, spec):
    """Comparable text-only gallery rows. Never infer speed for other request parameters."""
    frame = spec["frame"]
    if frame == "square":
        return None
    wide = frame == "landscape"
    if key == "sunburst":
        if spec["quality"] != "max" or spec["output_format"] != "png" or spec["size"] != ("3456x2400" if wide else "2400x3456"):
            return None
    elif spec["size"] != "4K" or spec["aspect_ratio"] != ("3:2" if wide else "2:3"):
        return None
    durations, dates = [], set()
    for case in library["cases"].values():
        ev = case["evidence"]
        if ev["status"] != "tested" or case.get("landscape", False) != wide:
            continue
        value = ev[key].get("elapsed_seconds")
        if measured(value) and value > 0:
            durations.append(value)
            dates.add(ev["date"])
    if not durations:
        return None
    return dict(samples=len(durations), dates=sorted(dates), median_seconds=round(median(durations), 3),
                min_seconds=min(durations), max_seconds=max(durations),
                note="同规格历史文生图耗时，含接口等待、传输和保存。仅作参考。")


def recommend(stream, library, examples: Path, *, batch=False):
    raw = read_json(stream, 262144 if batch else 16384)
    goals = load_goals(examples)
    if not batch:
        return suggest(brief_fields(raw), library, examples, goals)
    if not isinstance(raw, list) or not 1 <= len(raw) <= 32:
        raise ValueError("Expected 1 to 32 independent briefs.")
    items, groups, seen = [], {}, {}
    questions, duplicates = [], []
    for row, doc in enumerate(raw, 1):
        try:
            b = brief_fields(doc)
            if len(json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode()) > 16384:
                raise ValueError("Creative brief input is too large.")
            item = suggest(b, library, examples, goals)
        except ValueError as exc:
            raise ValueError(f"Brief {row}: {exc}") from None
        items.append(item)
        if item["status"] == "clarify":
            questions.append(dict(row=row, question=item["question"]))
            continue
        signature = tuple(item["model_args"])
        identity = signature, item["prompt"]
        if identity in seen:
            duplicates.append(dict(row=row, same_as=seen[identity]))
        else:
            seen[identity] = row
        groups.setdefault(signature, []).append(row)
    # Preserve every request. Never silently drop a requested variant or give
    # partial execution instructions while any row needs clarification.
    ready = not questions and not duplicates
    return dict(status="recommended" if ready else "review", submitted=0, items=items,
                questions=questions, duplicates=duplicates,
                groups=[dict(rows=rows, model_args=list(args), concurrency=min(2, len(rows)))
                        for args, rows in groups.items()] if ready else [])


def prepare_previews(doc, workspace, root):
    """Only for new independent work. No command for a submission is constructed."""
    if doc["status"] != "recommended":
        return
    folder = local_path(workspace)
    if workspace.expanduser().is_symlink():
        raise ValueError("Use a new local workspace, not a symlink.")
    if folder == root or root in folder.parents or folder.exists():
        raise ValueError("Use a new directory outside the skill. Preserve any earlier plans and orders.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    if "groups" in doc:
        items, groups = doc["items"], doc["groups"]
    else:
        items = [doc]
        groups = [dict(rows=[1], model_args=doc["model_args"], concurrency=1)]
    previews = []
    for group_id, group in enumerate(groups, 1):
        work = folder / f"group-{group_id:02}"
        work.mkdir(mode=0o700)
        manifest = work / "input.tsv"
        with manifest.open("x", encoding="utf-8", newline="") as stream:
            for row in group["rows"]:
                item = items[row - 1]
                ext = "jpg" if item["output_format"] == "jpeg" else item["output_format"]
                prompt = work / f"{row:02}.txt"
                with prompt.open("xb") as file:
                    file.write(item["prompt"].encode("utf-8"))
                stream.write(f"{prompt.name}\t{row:02}.{ext}\n")
        command = [str(root / "scripts/run_image_batch.py"), "--manifest", str(manifest),
                   "--out-dir", str(work / "images"), "--concurrency", str(group["concurrency"]),
                   *group["model_args"]]
        if len(group["rows"]) > 1:
            command.append("--progress-page")
        preview = preview_command(command, gallery=True)
        previews.append(dict(rows=group["rows"], **preview))
    doc["previews"] = previews
    with (folder / "review.json").open("x", encoding="utf-8") as stream:
        json.dump(doc, stream, indent=2, ensure_ascii=False)
