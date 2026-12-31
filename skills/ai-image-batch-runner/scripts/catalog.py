"""One product per reference, one named look per catalog. Reuse the batch runner's orders."""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import json
from pathlib import Path
import re
import sys
import tempfile
import time
import uuid

import batch_runner
from batch_state import check_path, comparable, digest, journal_path, load_state, locked, write_atomic, write_json
from create import EXTENSIONS, resolve_key
from creative_plan import ROOT, local_input, local_path, options
from image_validation import image_dimensions, validate_image_bytes
from provider_config import die
import styles


def parse(argv):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    action = parser.add_mutually_exclusive_group(required=True)
    for mode in ("preview", "generate", "resume"):
        action.add_argument("--" + mode, action="store_true")
    parser.add_argument("--out-dir", type=Path, required=True)
    src = parser.add_mutually_exclusive_group()
    src.add_argument("--input-dir", type=Path)
    src.add_argument("--image", type=Path, help="Try one product first in the same project")
    parser.add_argument("--whole", action="store_true", default=None,
                        help="Frame the complete product with space on every side in a new catalog")
    style = parser.add_mutually_exclusive_group()
    style.add_argument("--style", help="Saved style name")
    style.add_argument("--look", help="One-off direction, stored only in this project")
    for option in ("model", "size", "quality", "aspect-ratio"):
        parser.add_argument("--" + option)
    for limit in ("max-images", "max-uploads"):
        parser.add_argument("--" + limit, type=int)
    auth = parser.add_mutually_exclusive_group()
    auth.add_argument("--config-only", dest="policy", action="store_const", const="config")
    auth.add_argument("--existing-only", dest="policy", action="store_const", const="existing")
    args, extra = parser.parse_known_args(argv)
    if extra:
        parser.error("有无法识别的参数，请核对用法。")
    if args.resume:
        if any(v is not None for k, v in vars(args).items() if k not in ("out_dir", "resume", "preview", "generate")):
            parser.error("恢复仅需 --resume --out-dir 原成品目录。")
    elif not (args.input_dir or args.image):
        parser.error("请指定商品原图目录或一张试拍原图。")
    if args.policy and not args.generate:
        parser.error("本机连接限制仅用于生成。预览不读取凭据。")
    if any(n is not None and n < 0 for n in (args.max_images, args.max_uploads)):
        parser.error("张数和上传上限不能为负。")
    return args


def directory(path):
    # Do not follow an input or output alias into an unexpected directory.
    expanded = path.expanduser().absolute()
    # macOS exposes its system temporary directories under /private.
    system_links = {Path("/var"), Path("/tmp")} if sys.platform == "darwin" else set()
    if any(p.is_symlink() or getattr(p, "is_junction", lambda: False)()
           for p in (expanded, *expanded.parents) if p not in system_links):
        raise ValueError("请指定实际目录，不要使用链接。")
    folder = local_path(path)
    if folder.is_relative_to(ROOT) or (folder.exists() and not folder.is_dir()):
        raise ValueError("请选择安装目录之外的商品目录。")
    return folder


def product_name(stem):
    if (not stem or stem.startswith(".") or stem.strip() != stem or stem.endswith(".")
            or not stem.isprintable() or re.search(r'[/\\:*?"<>|]', stem)
            or re.fullmatch(r"(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?", stem, re.I)):
        raise ValueError("请给商品原图使用可跨平台的文件名，避免特殊符号或保留名称。")
    return comparable(Path(stem))


def project_data(style, products, policy, version):
    # v1.7 must reject, not silently extend, a catalog with a different order prompt.
    return dict(version=version, style=style, products=products, policy=policy)


def checksum(project):
    return digest(json.dumps(project, sort_keys=True).encode())


def read_project(file):
    try:
        record = json.loads(file.read_bytes())
        project = record["project"]
        if (type(project["version"]) is not int or project["version"] not in (1, 2)
                or record["sha256"] != checksum(project)
                or project["policy"] not in (None, "existing", "config")
                or not isinstance(project["products"], dict)):
            raise ValueError
        if not project["products"] and project["style"] is None:
            return project  # Preserve connection limits until the first handoff.
        styles.prompt(project["style"], whole=project["version"] == 2)
        for fingerprint, row in project["products"].items():
            product_name(row["stem"])
            if not isinstance(row["names"], list) or row["stem"] not in row["names"]:
                raise ValueError
            for name in row["names"]:
                product_name(name)
            if not re.fullmatch("[0-9a-f]{64}", fingerprint) or not Path(row["source"]).is_absolute():
                raise ValueError
        return project
    except (TypeError, ValueError, KeyError, AttributeError, RecursionError):
        raise RuntimeError("商品项目记录损坏，请保留目录并核对原任务，未重新提交。") from None


def choose_style(args, saved):
    if args.style is not None:
        style = styles.load(args.style)
    elif args.look is not None:
        style = styles.make("本次拍法", args.look)
    elif saved:
        style = saved
    else:
        raise ValueError("首次使用请指定已保存的风格或本次拍法。")
    override = {k: v for k, v in vars(args).items()
                if k in ("model", "size", "quality", "aspect_ratio") and v is not None}
    if override.get("model", style["model"]) != style["model"]:
        style = dict(name=style["name"], look=style["look"])
    selected = styles.make(**{**style, **override})
    if saved and dict(selected, name=saved["name"]) != saved:
        raise RuntimeError("这个目录已绑定其他拍法或规格。请保留原项目，确认要另做一套再指定新目录。")
    return selected


def reference_orientation(products):
    """Return one reference orientation, rejecting mixed whole-product batches."""
    directions = set()
    first = None
    for product in products.values():
        path = Path(product["source"])
        data = path.read_bytes()
        dimensions = image_dimensions(data, batch_runner.normalize(path.suffix[1:]))
        if dimensions:
            direction = styles.whole_orientation(dimensions)
            directions.add(direction)
            first = first or dimensions
    if len(directions) > 1:
        raise RuntimeError("全貌批次中的商品横竖方向不一致，请拆成多个项目后再生成。")
    return first


def scan(args, folder, previous):
    if args.resume:
        # Only the original order set, never new files added since the last run.
        if not previous:
            raise RuntimeError("没有可恢复的商品订单。")
        return previous.copy(), [], 0
    if args.image:
        files, ignored = [args.image.expanduser()], 0
    else:
        children = sorted(folder.iterdir(), key=comparable)
        files = [p for p in children if not p.name.startswith(".") and p.suffix.lower() in EXTENSIONS]
        ignored = len(children) - len(files)
    if not files:
        raise ValueError("未找到商品原图。请将 PNG、JPEG 或 WebP 放在指定目录的第一层。")
    names = {product_name(name): k for k, v in previous.items() for name in v["names"]}
    selected, duplicates = {}, []
    for path in files:
        if path.is_symlink() or not path.is_file() or path.name.strip() != path.name:
            raise ValueError("商品原图必须是普通文件，不能使用链接或首尾空格。")
        path = local_input(path, EXTENSIONS)
        name = product_name(path.stem)
        data = path.read_bytes()
        validate_image_bytes(data, batch_runner.normalize(path.suffix[1:]))
        fingerprint = digest(data)
        if name in names and names[name] != fingerprint:
            raise RuntimeError(f"商品「{path.stem}」对应不同原片，已停止。请核对换图或同名文件。")
        names[name] = fingerprint
        if fingerprint in selected:
            if path.stem not in selected[fingerprint]["names"]:
                selected[fingerprint]["names"].append(path.stem)
            duplicates.append(dict(file=path.name, product=selected[fingerprint]["stem"]))
            continue
        stem = previous[fingerprint]["stem"] if fingerprint in previous else path.stem
        aliases = previous.get(fingerprint, {}).get("names", [])
        selected[fingerprint] = dict(source=str(path), stem=stem, names=list(dict.fromkeys([*aliases, path.stem])))
    return selected, duplicates, ignored


def suffix(style):
    return ".jpg" if style["model"] == styles.NANO else ".png"


def run(argv=None):
    started = time.monotonic()
    args = parse(argv)
    root = directory(args.out_dir)
    source = None
    if not args.resume:
        source = directory(args.input_dir or args.image.expanduser().parent)
        if source.is_relative_to(root) or (args.input_dir and root.is_relative_to(source)):
            raise ValueError("商品原图与成品目录请分开放置，不要互相嵌套。")
    meta = root / ".catalog"
    index = meta / "project.json"
    check_path(root, index)
    if args.resume and not index.is_file():
        raise RuntimeError("未找到原商品项目，请检查成品目录。")
    if any((p / ".commerce-shot").exists() for p in (root, root.parent)):
        raise RuntimeError("套图目录请用原套图入口恢复。")
    if not index.exists() and root.exists() and any(p != meta for p in root.iterdir()):
        raise RuntimeError("成品目录已有其他文件或项目记录丢失。请先核对原目录。")
    with (nullcontext() if args.preview else locked(meta)):
        project = read_project(index) if index.exists() else None
        if args.resume and (not project or not project["products"]):
            raise RuntimeError("未记录商品订单。请先核对上次是否停在连接或准备步骤。")
        # A guard written before plan validation only binds the connection policy.
        bound = project is not None and project["style"] is not None
        version = project["version"] if bound else (2 if args.whole else 1)
        if args.whole and version != 2:
            raise RuntimeError("原商品项目已绑定普通拍法，不能切换为全貌拍法。请保留原目录，未提交。")
        previous = project["products"] if project else {}
        products, duplicates, ignored = scan(args, source, previous)
        style = choose_style(args, project and project["style"])
        if (args.whole and not project and args.style is None and args.size is None
                and args.aspect_ratio is None and products):
            dimensions = reference_orientation(products)
            if dimensions:
                style = styles.orient_whole(style, dimensions)
        # A different source folder cannot bypass a lost or uncertain order.
        extension = suffix(style)
        for key in previous.keys() - products.keys():
            stem = previous[key]["stem"]
            path = root / stem / (stem + extension)
            check_path(root, path)
            state = load_state(journal_path(path))
            if (not state or state["phase"] != "complete" or not path.is_file()
                    or digest(path.read_bytes()) != state["sha256"]):
                raise RuntimeError(f"「{stem}」仍需核对原单，请先用 --resume 恢复。")
        policy = args.policy
        if project and (project["policy"] == "config" or policy is None):
            policy = project["policy"]
        spec = project_data(style, {**previous, **products}, policy, version)
        # A failed login or interrupted handoff must never relax an existing
        # connection restriction. Bind the actual look only after planning.
        if not args.preview and (not project or policy != project["policy"]):
            initial = project_data(project and project["style"], previous, policy, version if bound else 1)
            write_json(index, dict(project=initial, sha256=checksum(initial)))
        with (tempfile.TemporaryDirectory() if args.preview else nullcontext()) as temp:
            folder = Path(temp).resolve() if temp else meta / uuid.uuid4().hex
            return execute(args, root, folder, spec, products, previous, duplicates, ignored, started)


def execute(args, root, folder, spec, products, previous, duplicates, ignored, started):
    style = spec["style"]
    extension = suffix(style)
    whole = spec["version"] == 2
    prompt = styles.prompt(style, whole=whole)
    manifest = folder / "images.tsv"
    rows = []
    for row in products.values():
        stem = row["stem"]
        path = Path(row["source"])
        if (path.is_symlink() or local_path(path) != path or path.suffix.lower() not in EXTENSIONS
                or str(path).splitlines() != [str(path)]):
            raise ValueError("原片路径发生变化或含特殊字符，请核对商品原片。")
        rows.append(f'look.txt\t{path}\t{stem}/{stem}{extension}\n')
    write_atomic(folder / "look.txt", prompt.encode(), force=False)
    write_atomic(manifest, "".join(rows).encode(), force=False)
    flags = ["--manifest", str(manifest), "--out-dir", str(root), *options(argparse.Namespace(**style))]
    if args.preview:
        flags.append("--preview")
    else:
        flags.extend(["--progress-page", "--results", str(folder.relative_to(root) / "results.json")])
    flags.append("--resume" if args.resume else "--skip-existing")
    settings = batch_runner.parse_args(True, flags)

    def inspect(items):
        if len(items) != len(products) or (folder / "look.txt").read_text(encoding="utf-8") != prompt:
            raise RuntimeError("商品清单与原片数量不符。")
        for item, (fingerprint, product) in zip(items, products.items()):
            stem = product["stem"]
            if (item.output != root / stem / (stem + extension) or item.reference != Path(product["source"])
                    or item.prompt != folder / "look.txt"):
                raise RuntimeError("商品清单或拍法已变更，已停止。")
            if item.action == "blocked" and args.resume:
                continue
            if item.reference_digest != fingerprint:
                raise RuntimeError("原片在准备时发生变化，未提交。")
            if fingerprint in previous and not item.state:
                reason = f"「{stem}」原单记录缺失，请核对，未重新提交。"
                if not args.resume:
                    raise RuntimeError(reason)
                item.action, item.reason = "blocked", reason
            # A crash can leave a validated, matching planned journal before
            # the index was persisted. The runner verified its signature.
            unknown = item.state and item.state["phase"] != "planned"
            if fingerprint not in previous and (item.output.exists() or unknown):
                raise RuntimeError(f"「{stem}」已有未归档的文件或订单，未覆盖。")
        count = sum(item.action == "submit" for item in items)
        if any(limit is not None and count > limit for limit in (args.max_images, args.max_uploads)):
            raise RuntimeError(f"新增 {count} 张，需传输 {count} 次原片，超出限定范围，未提交。")
        finished = sum(item.action == "skip" for item in items)
        message = (f"本批 {len(items)} 款，已完成 {finished} 款。"
                   f"另有 {len(duplicates)} 份重复原图合并，忽略 {ignored} 个目录或其他条目。")
        if not args.preview:
            print(message, flush=True)
        return {"catalog": dict(style=style, whole=whole, prompt=prompt, message=message, duplicates=duplicates, ignored=ignored,
                                new_submissions=count, reference_transfers=count,
                                products=[dict(file=Path(r["source"]).name, product=r["stem"])
                                          for r in products.values()])}

    index = root / ".catalog/project.json"
    initial = index.read_bytes() if not args.preview else None

    def check_project():
        check_path(root, index)
        if root.resolve() != root or index.read_bytes() != initial:
            raise RuntimeError("商品目录或项目记录已变更，已停止。")

    def planned(items):
        if not args.resume:
            check_project()
            write_json(index, dict(project=spec, sha256=checksum(spec)))

    def connect(model, path, *, login):
        key = resolve_key(model, path, spec["policy"], login=login)
        check_project()
        if not key:
            raise RuntimeError("缺少符合要求的本机连接，未上传、未提交。")
        return key

    return batch_runner.execute(settings, inspect_plan=inspect, on_planned=planned,
                                connect=connect, started_at=started)


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except (OSError, ValueError, RuntimeError) as error:
        die(str(error))
