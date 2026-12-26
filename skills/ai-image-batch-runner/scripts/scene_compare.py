"""Browse offline scenes and prompt cases or preview two one-row manifests. Never submit."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CATALOG = EXAMPLES / "scenes" / "catalog.json"
LIBRARY = EXAMPLES / "scenes" / "library.json"
CATEGORIES = ("product", "food", "poster", "fashion", "ad", "atlas")
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
PROMPT_PATH = rf"(?:gallery/prompts|scenes|scenes/prompts)/{SLUG}\.txt"


def browse_library(category=None, case=None):
    """Keep the original guide independent of the text-only library."""
    if LIBRARY.resolve() != LIBRARY or not LIBRARY.is_file():
        raise ValueError("Prompt library unavailable. Check the installation.")
    library = json.loads(LIBRARY.read_text(encoding="utf-8"))
    if not isinstance(library, dict):
        raise ValueError("Invalid prompt library.")
    categories, cases = library.get("categories"), library.get("cases")
    if (not isinstance(categories, dict) or set(categories) != set(CATEGORIES)
            or not isinstance(cases, dict) or not cases):
        raise ValueError("Invalid prompt library index.")
    for slug, item in cases.items():
        if (not re.fullmatch(SLUG, slug) or not isinstance(item, dict) or "reference" in item
                or item.get("category") not in CATEGORIES or not isinstance(item.get("landscape", False), bool)
                or not isinstance(item.get("evidence"), dict)
                or item["evidence"].get("status") not in ("tested", "preview")):
            raise ValueError("Invalid text-only prompt case.")
        prompt = item.get("prompt")
        if not isinstance(prompt, str) or not re.fullmatch(PROMPT_PATH, prompt):
            raise ValueError(f"Invalid prompt path for {slug}.")
        path = EXAMPLES / prompt
        if path.resolve() != path or not path.is_file():
            raise ValueError(f"Prompt unavailable for {slug}. Check the installation.")
        text = path.read_text(encoding="utf-8").strip()
        if not text or "\0" in text:
            raise ValueError(f"Invalid prompt text for {slug}.")

    if case is not None:
        if case not in cases:
            raise ValueError("Unknown case. Use --library to list available cases.")
        cases = {case: cases[case]}
        category = cases[case]["category"]
    if category:
        categories = {category: categories[category]}
        cases = {slug: item for slug, item in cases.items() if item["category"] == category}
    return dict(submitted=0, categories=categories, cases=cases)


def prepare(name, scene, workspace):
    """Create input manifests outside the installation, then preview through the public CLI."""
    if not re.fullmatch(SLUG, name):
        raise ValueError("Invalid scene or case name.")
    workspace = workspace.expanduser().resolve()
    if workspace == ROOT or ROOT in workspace.parents:
        raise ValueError("Choose a workspace outside the skill directory.")
    inputs = [(EXAMPLES / scene[field]).resolve() for field in ("prompt", "reference") if field in scene]
    if any(EXAMPLES not in path.parents or not path.is_file() or
           any(c in str(path) for c in "\t\r\n") for path in inputs):
        raise ValueError("Bundled example unavailable. Check the installation.")
    script = ROOT / "scripts" / ("run_image_edit_batch.py" if len(inputs) == 2 else "run_image_batch.py")
    wide = scene.get("landscape", False)
    variants = [
        ("sunburst", "png", ["--model", "gpt-image-2.6-sunburst", "--async", "--quality", "max",
                             "--size", "3456x2400" if wide else "2400x3456"]),
        ("nano", "jpg", ["--model", "gemini-nano-banana-3", "--size", "4K",
                         "--aspect-ratio", "3:2" if wide else "2:3"]),
    ]
    folder = workspace / name
    if folder.is_symlink():
        raise ValueError("Refusing a symlinked scene directory.")
    folder.mkdir(parents=True, exist_ok=True)
    pending = []
    commands = []
    for model, ext, flags in variants:
        manifest = folder / (model + ".tsv")
        row = "\t".join([str(p) for p in inputs] + [name + "." + ext]) + "\n"
        data = row.encode("utf-8")
        try:
            info = manifest.lstat()
        except FileNotFoundError:
            pending.append((manifest, data))
        else:
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != len(data)
                    or manifest.read_bytes() != data):
                raise ValueError("Manifest changed. Preserve it and reconcile existing orders.")
        output = folder / model
        if output.is_symlink():
            raise ValueError("Refusing a symlinked output directory.")
        command = [str(script), "--manifest", str(manifest), "--out-dir", str(output),
                   "--concurrency", "1", "--timeout", "900", *flags, "--preview"]
        commands.append((model, command))

    # Validate both destinations first. Never replace a conflicting manifest.
    for manifest, data in pending:
        with manifest.open("xb") as stream:
            stream.write(data)
    plans = []
    for model, command in commands:
        check = subprocess.run([sys.executable, "-B", "-X", "utf8", *command], capture_output=True)
        if check.returncode:
            raise ValueError(f"{name}/{model} preview failed. Review the original output and task records.")
        plans.append(dict(preview_args=command, plan=json.loads(check.stdout)))
    return plans


def main():
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    select = parser.add_mutually_exclusive_group()
    select.add_argument("--scene", choices=catalog)
    select.add_argument("--recommend", action="store_true", help="Read one Codex visual brief as UTF-8 JSON from stdin")
    select.add_argument("--recommend-batch", action="store_true", help="Review 1-32 independent briefs from a UTF-8 JSON array")
    select.add_argument("--library", action="store_true", help="List all text-only prompt cases")
    select.add_argument("--category", choices=CATEGORIES, help="List prompt cases for one category")
    select.add_argument("--case", action="append", metavar="SLUG", help="Show one case from --library")
    parser.add_argument("--prepare", type=Path, help="Write sample manifests to a workspace and preview both models")
    parser.add_argument("--preview-dir", type=Path, help="Write reviewed new prompts and preview each group in a fresh directory")
    args = parser.parse_args()
    if args.preview_dir and not (args.recommend or args.recommend_batch):
        parser.error("--preview-dir requires --recommend or --recommend-batch")
    if args.case and len(args.case) != 1:
        parser.error("Choose only one --case")
    if args.prepare and not (args.scene or args.case):
        parser.error("--prepare requires --scene or --case")
    try:
        if args.recommend or args.recommend_batch:
            from recommend import prepare_previews, recommend
            try:
                doc = recommend(sys.stdin.buffer, browse_library(), EXAMPLES, batch=args.recommend_batch)
                if args.preview_dir:
                    prepare_previews(doc, args.preview_dir, ROOT)
            except (KeyError, AttributeError, TypeError):
                raise ValueError("Invalid recommendation guide or evidence. Check the installation.") from None
        elif args.library or args.category or args.case:
            name = args.case[0] if args.case else None
            doc = browse_library(args.category, name)
            entries = doc["cases"]
        else:
            name = args.scene
            entries = catalog if not name else {name: catalog[name]}
            doc = dict(submitted=0, scenes=entries)
        if args.prepare:
            doc["variants"] = prepare(name, entries[name], args.prepare)
            doc["new_submissions"] = sum(v["plan"]["new_submissions"] for v in doc["variants"])
    except (OSError, ValueError, RuntimeError) as exc:
        parser.error(str(exc))
    print(json.dumps(doc, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8", indent=2))


if __name__ == "__main__":
    main()
