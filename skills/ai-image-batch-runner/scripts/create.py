"""One explicit request, one local workspace, one run through the existing runner."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import re
import tempfile
import time

import batch_runner
from batch_state import PRIVATE_DIR, digest, write_atomic
from creative_plan import local_input, local_path, validate_fields
import gemini_image
import image_login
from image_validation import jpeg_dimensions, validate_image_bytes, valid_webp
from provider_config import die
from reference_upload import MAX_REFERENCE
from apparel_constraints import (model_constraint, require_model_gender,
                                 resolve_garment_gender, single_frame_constraint)

SHOTS = {
    "flatlay": ("垂直俯拍平铺。衣物自然展开，只呈现原图可见的结构和接缝。"
                "按整件衣物的最宽处和最长处拉远取景，轮廓完整居中，四边都留出充足的浅灰底，不贴边、不裁切。"),
    "hanging": "正面挂拍。用符合这件服装结构的衣架自然承托，挂钩有支撑，呈现垂坠与版型。",
    "model": "成年模特自然站立穿着展示。正面略侧，手臂不遮挡重点结构，完整展示穿着比例。",
    "lifestyle": "成年模特在与服装风格相符的简洁日常场景中自然行走，服装主体清晰，背景克制。",
}
IDENTITY = ("为参考图中的同一件服装拍摄一张独立电商成片。准确保留可见颜色、材质、纹样位置、剪裁、"
            "比例及扣件数量。禁止增添标识、文字、水印、拼图或新装饰。完整呈现衣物，四周留白，"
            "柔和自然侧光，真实织物细节和接触阴影。" + single_frame_constraint())
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--generate", action="store_true", help="Submit this explicit image request")
    mode.add_argument("--preview", action="store_true", help="Offline only, no login or uploads")
    mode.add_argument("--check", action="store_true", help="Plan and check the local credential source only, no API call")
    mode.add_argument("--resume", action="store_true", help="Reconcile existing orders without resubmitting")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("--existing-only", dest="connection", action="store_const", const="existing",
                       help="Use an existing model connection only, never start browser authorization")
    scope.add_argument("--config-only", dest="connection", action="store_const", const="config",
                       help="Use only the selected model's dedicated local config file, no environment or vault fallback")
    parser.add_argument("--out-dir", type=Path)
    parser.add_argument("--model", choices=image_login.PREFIX)
    parser.add_argument("--size")
    parser.add_argument("--quality", choices=("low", "medium", "high", "max"))
    parser.add_argument("--aspect-ratio", choices=gemini_image.RATIOS)
    parser.add_argument("--image", type=Path)
    parser.add_argument("--max-uploads", type=int, help="Stop before login if the reference transfer count exceeds this limit")
    parser.add_argument("--apparel", action="store_true", help="One flatlay, hanging, adult model and lifestyle shot")
    parser.add_argument("--garment-gender", choices=("male", "female", "unisex", "unknown"),
                        help="Explicit apparel audience for model shots")
    parser.add_argument("--promo", action="append", help="One film shot (01–12), 服装三拍 or 香水四格")
    parser.add_argument("--brief", help="Describe the new subject for --promo or the garment for --apparel")
    parser.add_argument("--prompt", action="append", help="One prompt per requested image")
    args = parser.parse_args(argv)
    if args.connection and not (args.check or args.generate):
        parser.error("本机连接限制只用于 --check 或 --generate。")
    if args.check:
        if args.out_dir:
            parser.error("--check 只核对本机配置和新任务参数，不使用任务目录。")
        args.preview = True
    if not args.preview and not args.out_dir:
        parser.error("请指定本次任务目录 --out-dir")
    if args.resume:
        if args.max_uploads is not None or any(v for k, v in vars(args).items() if k not in ("out_dir", "resume")):
            parser.error("恢复只使用原任务目录。")
        return args
    if args.promo is None and (bool(args.prompt) == args.apparel or (args.apparel and not args.image)
                               or (args.brief is not None and not args.apparel)):
        parser.error("服装套图使用 --apparel --image，可附加 --brief。其他任务每张用一个 --prompt。")
    args.model = args.model or image_login.SUN
    if args.model == image_login.SUN:
        if args.aspect_ratio or (args.size and not re.fullmatch(r"[1-9]\d{1,4}x[1-9]\d{1,4}", args.size)):
            parser.error("Sunburst 请用宽x高像素尺寸。")
    elif args.quality or (args.size and args.size not in gemini_image.SIZES):
        parser.error("Nano Banana 3 请用 1K、2K、4K 或 8K 和画幅比例，不使用 quality。")
    if args.max_uploads is not None and (not args.image or args.max_uploads < 0):
        parser.error("请为改图指定非负的原片上传次数。")
    if args.size == "" or args.brief == "":
        parser.error("尺寸和服装描述不能为空。")
    if args.image:
        args.image = local_input(args.image, EXTENSIONS)
    if args.promo is not None:
        import promo
        promo.configure(args)
    if args.garment_gender and not args.apparel:
        parser.error("--garment-gender 只能和服装套图一起使用。")
    return args


def reusable(data, fmt):
    """Check the independent image gateway's raw byte and decoded pixel limits locally."""
    if len(data) > MAX_REFERENCE:
        return False
    if fmt == "jpeg":
        width, height = jpeg_dimensions(data) or (0, 0)
    elif fmt == "png":
        width, height = int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big")
    elif not valid_webp(data, static=True):
        return False
    elif data[12:16] == b"VP8X":
        width, height = (1 + int.from_bytes(data[i:i+3], "little") for i in (24, 27))
    elif data[12:16] == b"VP8L":
        dims = int.from_bytes(data[21:25], "little")
        width, height = 1 + (dims & 16383), 1 + ((dims >> 14) & 16383)
    elif data[12:16] == b"VP8 ":
        width, height = (int.from_bytes(data[i:i+2], "little") & 16383 for i in (26, 28))
    else:
        return False
    return 0 < width <= 8192 and 0 < height <= 8192 and width * height <= 12000000


def prepare(args, root):
    nano = args.model == image_login.NANO
    ext = "jpg" if nano else "png"
    if args.apparel:
        names = ("flatlay", "hanging", "model") if args.promo else SHOTS
        gender = require_model_gender(resolve_garment_gender(args.brief, args.garment_gender))
        constraint = model_constraint(gender)
        shots = []
        for name in names:
            prompt = IDENTITY + SHOTS[name]
            if name in ("model", "lifestyle") and constraint:
                prompt += "\n" + constraint
            shots.append((name, prompt + (args.brief or "")))
    else:
        shots = [(f"image-{i:02d}", text) for i, text in enumerate(args.prompt, 1)]
    rows = []
    for name, text in shots:
        validate_fields({"prompt": text}, ["prompt"])
        filename = name + ".txt"
        rows.append("\t".join([filename] + ([str(args.image)] if args.image else []) + [f"{name}.{ext}"]))
    reuse = False
    reference = None
    if args.image:
        fmt = batch_runner.normalize(args.image.suffix[1:])
        data = args.image.read_bytes()
        validate_image_bytes(data, fmt)
        reference = digest(data)
        reuse = not nano and len(shots) > 1 and reusable(data, fmt)
        uploads = 1 if reuse else len(shots)
        if args.max_uploads is not None and uploads > args.max_uploads:
            raise RuntimeError(f"当前方案需要传输原片 {uploads} 次，超出限定次数，未提交。")
    spec = dict(model=args.model, edit=bool(args.image), size=args.size, quality=args.quality,
                ratio=args.aspect_ratio or ("2:3" if nano and args.apparel else None),
                reuse=reuse, reference=reference,
                garment_gender=resolve_garment_gender(args.brief, args.garment_gender)
                if args.apparel else None)
    if args.connection:
        # Bind the restriction to both waiting and accepted orders.
        spec["connection"] = args.connection
    files = {name + ".txt": text.encode() for name, text in shots}
    files["images.tsv"] = ("\n".join(rows) + "\n").encode()
    if not args.preview:
        # Only an interrupted *connection* may reuse a directory. Match every
        # input including original image bytes before re-opening the browser.
        files["waiting.json"] = json.dumps(spec, sort_keys=True).encode()
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=False)
        except FileExistsError:
            def matches(name, expected):
                path = root / name
                return (not path.is_symlink() and path.is_file() and path.stat().st_size == len(expected)
                        and path.read_bytes() == expected)

            if ((root / "request.json").exists() or any((root / PRIVATE_DIR).glob("*.json"))
                    or not all(matches(name, raw) for name, raw in files.items())):
                raise RuntimeError("任务目录已存在。请先用 --resume 核对原任务，不要换目录重复提交。") from None
            return spec
    for name, data in files.items():
        write_atomic(root / name, data, force=False)
    return spec


def resolve_key(model, path, policy, *, login):
    if policy == "config":
        return image_login.configured(model, path, config_only=True)[1]
    return image_login.connect(model, path, login=login and policy != "existing")


def run(argv=None):
    start = time.monotonic()
    args = parse(argv)
    with (tempfile.TemporaryDirectory() if args.preview else nullcontext()) as temp:
        root = Path(temp) if temp else local_path(args.out_dir)
        if args.resume:
            if (root / "waiting.json").exists() and not (root / "request.json").exists():
                raise RuntimeError("上次停在连接步骤，未提交生图。用户要求继续生成时可按原参数执行。")
            spec = json.loads((root / "request.json").read_text(encoding="utf-8"))
            if (not isinstance(spec, dict) or spec.get("model") not in image_login.PREFIX
                    or spec.get("connection") not in (None, "existing", "config")
                    or not all(type(spec.get(k)) is bool for k in ("edit", "reuse"))
                    or not all(spec.get(k) is None or isinstance(spec[k], str) for k in ("size", "quality", "ratio"))):
                raise RuntimeError("任务参数不完整，请核对原目录。")
        else:
            spec = prepare(args, root)
        flags = ["--manifest", str(root / "images.tsv"), "--out-dir", str(root), "--model", spec["model"]]
        for flag, field in (("--size", "size"), ("--quality", "quality"), ("--aspect-ratio", "ratio")):
            if spec.get(field):
                flags.append(flag + "=" + spec[field])
        if spec["model"] == image_login.SUN:
            flags.append("--async")
        if spec["reuse"]:
            flags.append("--reuse-references")
        if args.preview:
            flags.append("--preview")
        else:
            flags.append("--progress-page")
        if args.resume:
            flags.extend(["--resume", "--results", "resume-results.json"])
        options = batch_runner.parse_args(spec["edit"], flags)

        policy = spec.get("connection")

        def check_connection(model, path):
            return image_login.local_source(model, path, config_only=policy == "config")

        def connect(model, path, *, login):
            # Called once under the runner lock. Consume the marker before any
            # journal or upload. A competing process can never start a second batch.
            if not login:
                return resolve_key(model, path, policy, login=False)
            marker = root / "waiting.json"
            if not marker.is_file() or marker.is_symlink() or (root / "request.json").exists():
                raise RuntimeError("请先核对原订单，不要重复提交。")
            if args.image and digest(args.image.read_bytes()) != spec["reference"]:
                raise RuntimeError("参考图内容已变化，未提交。")
            key = resolve_key(model, path, policy, login=True)
            if not key:
                reason = "指定模型的专用配置文件中没有生图凭据" if policy == "config" else "本机未找到该模型的已有生图凭据"
                raise RuntimeError(reason + "，未发起新授权，未上传、未提交。")
            write_atomic(root / "request.json", json.dumps(spec, sort_keys=True).encode(), force=False)
            marker.unlink()
            return key

        return batch_runner.execute(options, connect=connect, started_at=start,
                                    check_connection=check_connection if args.check else None)


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except (RuntimeError, OSError, ValueError) as exc:
        die(str(exc))
