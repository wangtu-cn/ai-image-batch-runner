"""Browse the offline scene guide or prepare two one-row manifests. Never submit."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import stat
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "examples"
CATALOG = EXAMPLES / "scenes" / "catalog.json"


def prepare(name, scene, workspace):
    """Create input manifests outside the installation, then preview through the public CLI."""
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
    parser.add_argument("--scene", choices=catalog)
    parser.add_argument("--prepare", type=Path, help="Write sample manifests to a workspace and preview both models")
    args = parser.parse_args()
    if args.prepare and not args.scene:
        parser.error("--prepare requires --scene")
    doc = dict(submitted=0, scenes=catalog if not args.scene else {args.scene: catalog[args.scene]})
    if args.prepare:
        try:
            doc["variants"] = prepare(args.scene, catalog[args.scene], args.prepare)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        doc["new_submissions"] = sum(v["plan"]["new_submissions"] for v in doc["variants"])
    print(json.dumps(doc, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8", indent=2))


if __name__ == "__main__":
    main()
