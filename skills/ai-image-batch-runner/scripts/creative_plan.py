"""Turn a Codex-authored product brief into offline previews. No submission mode."""
from __future__ import annotations

import argparse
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
from image_validation import validate_image_bytes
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


def load_brief(path):
    brief = json.loads(local_input(path, {".json"}).read_text(encoding="utf-8-sig"))
    validate_fields(brief, ("product", "goal", "scene", "identity", "style", "model", "reason", "shots"), ("unknowns",))
    shots = brief.get("shots")
    if not isinstance(shots, list) or not shots:
        raise ValueError("Plan at least one shot.")
    for shot in shots:
        validate_fields(shot, ("title", "visual", "check"))
    if len({shot["visual"] for shot in shots}) != len(shots):
        raise ValueError("Give each shot a distinct visual direction.")
    scene = json.loads(CATALOG.read_text(encoding="utf-8")).get(brief["scene"])
    if not scene:
        raise ValueError("Unknown scene. Use scene_compare.py to see available scenes.")
    return brief, scene


def options(args):
    if args.model == NANO:
        if args.quality or (args.size and args.size not in SIZES):
            raise ValueError("Use a Gemini size tier without --quality.")
        return ["--model", NANO, "--size", args.size or "1K", "--aspect-ratio", args.aspect_ratio or "1:1"]
    if args.aspect_ratio or (args.size and not re.fullmatch(r"[1-9]\d{1,4}x[1-9]\d{1,4}", args.size)):
        raise ValueError("Use pixel dimensions without --aspect-ratio for Sunburst.")
    return ["--model", SUN, "--async", "--size", args.size or "1024x1536", "--quality", args.quality or "low"]


def estimate(plan):
    cost = plan["cost"]
    n = plan["new_submissions"]
    if cost["estimated_total_usd"] is not None:
        return cost
    # Keep comparable historical charges separate from live USD quotes.
    if plan["model"] == SUN and plan["quality"] == "max" and plan["size"] == "2400x3456":
        unit, label = "0.201", "美元（折前）"
    elif plan["model"] == NANO and plan["size"] == "4K" and plan["aspect_ratio"] == "2:3":
        unit, label = "1.25", "余额单位"
    else:
        return cost
    return dict(source="xingtu_edit_sample_2026-12-25", unit=label, per_image=unit,
                total=format(Decimal(unit) * n, "f"),
                note="按星途 2026 年 12 月 25 日同规格改图样本估算，未查询当前账户价格。")


def amount(cost):
    if "total" in cost:
        return cost["total"] + " " + cost["unit"]
    value = cost["estimated_total_usd"]
    return value + " 美元" if value is not None else "单价待确认"


def preview(folder, scope, flags, price):
    command = [str(ROOT / "scripts" / "run_image_edit_batch.py"), "--manifest", str(folder / (scope + ".tsv")),
               "--out-dir", str(folder / "images"), "--results", scope + "-results.json",
               "--concurrency", "1", "--timeout", "900", *flags]
    if scope == "series":
        command.append("--skip-existing")
    preview_args = command + ["--preview"]
    if price is not None:
        preview_args.extend(["--unit-price-usd", price])
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", *preview_args], capture_output=True)
    if result.returncode:
        raise ValueError("Preview failed. Preserve the workspace and verify the inputs and original jobs.")
    plan = json.loads(result.stdout)
    if plan["submitted"] or plan["review_rows"] or plan["new_submissions"] != plan["count"]:
        raise ValueError("Unexpected output state. Reconcile the original jobs.")
    return dict(preview_args=preview_args, plan=plan, estimate=estimate(plan))


def sample_note(scene, plan):
    variant = "nano" if plan["model"] == NANO else "sunburst"
    sample = scene["sample"][variant]
    if ("reference" not in scene or sample["size"] != plan["size"] or sample.get("quality") != plan["quality"]
            or (variant == "nano" and plan["aspect_ratio"] != "2:3")):
        return "该场景没有同规格改图耗时样本。"
    return (f"星途 {scene['sample']['date']}「{scene['title']}」同规格改图 1 张，"
            f"用时 {sample['elapsed_seconds']:.1f} 秒，含传输与保存。仅供参考。")


def proposal(brief, ref, prompts, first, series, timing):
    plan = first["plan"]
    spec = ("Sunburst · " + plan["size"] + " · " + plan["quality"] if plan["model"] == SUN
            else "Nano Banana 3 · " + plan["size"] + " · " + plan["aspect_ratio"])
    cards = []
    for i, (shot, prompt) in enumerate(zip(brief["shots"], prompts), 1):
        cards.append(f'<article><div class="no">{i:02d}</div><div><h3>{escape(shot["title"])}</h3>'
                     f'<p>{escape(shot["visual"])}</p><p class="check">验收时看　{escape(shot["check"])}</p>'
                     f'<details><summary>查看完整提示词</summary><pre>{escape(prompt)}</pre></details></div></article>')
    template = Template((ROOT / "scripts" / "creative_plan.html").read_text(encoding="utf-8"))
    return template.substitute(timing=escape(timing), product=escape(brief["product"]), goal=escape(brief["goal"]),
                               identity=escape(brief["identity"]), unknowns=escape(brief.get("unknowns", "")),
                               style=escape(brief["style"]), reason=escape(brief["reason"]), spec=escape(spec),
                               image=escape(ref.as_uri()), count=len(cards), cards="".join(cards),
                               first=escape(amount(first["estimate"])), series=escape(amount(series["estimate"])),
                               note=escape(first["estimate"]["note"]))


def prepare(args):
    brief, scene = load_brief(args.brief)
    if brief["model"] not in (SUN, NANO):
        raise ValueError("Choose the Sunburst or Nano Banana 3 model ID in the brief.")
    args.model = brief["model"]
    flags = options(args)
    ref = local_input(args.reference, {".png", ".jpg", ".jpeg", ".webp"})
    fmt = ref.suffix[1:].lower()
    validate_image_bytes(ref.read_bytes(), "jpeg" if fmt == "jpg" else fmt)
    folder = local_path(args.workspace)
    if folder == ROOT or ROOT in folder.parents:
        raise ValueError("Choose a separate workspace outside the installed Skill.")
    if args.unit_price_usd is not None and not re.fullmatch(r"[0-9]{1,8}(?:\.[0-9]{1,8})?", args.unit_price_usd):
        raise ValueError("Invalid unit price.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)

    def put(name, data):
        write_atomic(folder / name, data.encode("utf-8"), force=False)

    rows, prompts = [], []
    ext = "jpg" if args.model == NANO else "png"
    for i, shot in enumerate(brief["shots"], 1):
        prompt = "\n\n".join(["以所附商品图为唯一产品参考。" + brief["identity"], brief["style"], shot["visual"],
                              "只呈现可核实的商品特征，不添加未提供的功效、价格、认证或规格。"])
        prompts.append(prompt)
        put(f"prompts/{i:02d}.txt", prompt + "\n")
        rows.append(f"prompts/{i:02d}.txt\t{ref}\t{i:02d}.{ext}\n")
    put("first.tsv", rows[0])
    put("series.tsv", "".join(rows))
    first = preview(folder, "first", flags, args.unit_price_usd)
    series = preview(folder, "series", flags, args.unit_price_usd)
    timing = sample_note(scene, first["plan"])
    put("proposal.html", proposal(brief, ref, prompts, first, series, timing))
    put("previews.json", json.dumps(dict(first=first, series=series), ensure_ascii=False, indent=2))
    return dict(submitted=0, proposal=str(folder / "proposal.html"), previews=str(folder / "previews.json"),
                timing=timing, model=args.model, count=len(rows), first=first["estimate"], series=series["estimate"])


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--brief", required=True, type=Path)
    parser.add_argument("--reference", required=True, type=Path)
    parser.add_argument("--workspace", required=True, type=Path)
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
