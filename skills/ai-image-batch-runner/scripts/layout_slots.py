"""Validate deterministic brand slots and optionally composite local assets."""
from __future__ import annotations

import argparse
import os
import tempfile
import json
from pathlib import Path
import re
import sys

from batch_state import digest

try:
    from PIL import Image, ImageDraw, ImageFont
except (ImportError, OSError):
    Image = ImageDraw = ImageFont = None

TYPES = {"logo", "text", "qr"}
MAX_SLOTS = 32
SLOT_KEYS = {"id", "type", "x", "y", "w", "h", "copy", "asset_sha256"}
SHA256 = re.compile(r"[0-9a-f]{64}\Z")


def _local_path(path, label):
    path = Path(path).expanduser()
    if ".." in path.parts:
        raise ValueError(f"{label} path may not contain parent traversal.")
    absolute = path if path.is_absolute() else Path.cwd() / path
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current /= part
        if current.is_symlink():
            target = current.resolve()
            if str(current) in ("/var", "/tmp") and str(target) in ("/private/var", "/private/tmp"):
                current = target
            else:
                raise ValueError(f"{label} path contains a redirected component.")
    return absolute


def _number(value, label):
    if type(value) not in (int, float) or not 0 <= value <= 1000:
        raise ValueError(f"{label} must be between 0 and 1000.")
    return float(value)


def _overlap(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]


def validate(slots, *, safe_margin=24):
    if not isinstance(slots, list) or not 1 <= len(slots) <= MAX_SLOTS:
        raise ValueError(f"Provide 1 to {MAX_SLOTS} layout slots.")
    if type(safe_margin) not in (int, float) or not 0 <= safe_margin <= 100:
        raise ValueError("safe_margin must be between 0 and 100 percent of the normalized grid.")
    result, seen = [], set()
    for raw in slots:
        if not isinstance(raw, dict) or set(raw) - SLOT_KEYS or not {"id", "type", "x", "y", "w", "h"} <= set(raw):
            raise ValueError("Each slot needs id, type, x, y, w and h.")
        slot = {key: raw[key] for key in raw if key in SLOT_KEYS}
        if not isinstance(slot["id"], str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", slot["id"]) or slot["id"] in seen:
            raise ValueError("Slot IDs must be unique lowercase names.")
        if not isinstance(slot["type"], str) or slot["type"] not in TYPES:
            raise ValueError("Slot type must be logo, text or qr.")
        seen.add(slot["id"])
        for key in ("x", "y", "w", "h"):
            slot[key] = _number(slot[key], key)
        if slot["w"] <= 0 or slot["h"] <= 0 or slot["x"] + slot["w"] > 1000 or slot["y"] + slot["h"] > 1000:
            raise ValueError("Slots must be positive and remain inside the normalized canvas.")
        if min(slot["x"], slot["y"], 1000 - slot["x"] - slot["w"], 1000 - slot["y"] - slot["h"]) < safe_margin:
            raise ValueError("Slots must stay inside the configured safe margin.")
        if slot["type"] == "text":
            if not isinstance(slot.get("copy"), str) or not slot["copy"].strip() or "\n" in slot["copy"] or not slot["copy"].isprintable() or len(slot["copy"]) > 240:
                raise ValueError("Text slots require short single-line copy.")
            if "asset_sha256" in slot:
                raise ValueError("Text slots cannot carry an asset digest.")
        else:
            if "copy" in slot:
                raise ValueError("Logo and QR slots cannot carry model copy.")
            if not isinstance(slot.get("asset_sha256"), str) or not SHA256.fullmatch(slot["asset_sha256"]):
                raise ValueError("Logo and QR slots require an asset SHA-256 digest.")
        result.append(slot)
    for index, left in enumerate(result):
        for right in result[index + 1:]:
            if _overlap(left, right):
                raise ValueError(f"Slots {left['id']} and {right['id']} overlap.")
    return result


def slot_hash(slots, *, safe_margin=24):
    normalized = validate(slots, safe_margin=safe_margin)
    return digest(json.dumps(normalized, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def _asset(path, expected):
    path = _local_path(path, "Overlay asset")
    if path.is_symlink() or not path.is_file():
        raise ValueError("Overlay asset is missing or redirected.")
    data = path.read_bytes()
    if digest(data) != expected:
        raise ValueError("Overlay asset digest does not match its reserved slot.")
    return data


def render_overlay(source, output, slots, assets=None, *, safe_margin=24):
    """Render reserved copy and supplied assets locally. No network call is made."""
    if Image is None:
        raise RuntimeError("Pillow is required for local overlay rendering.")
    normalized = validate(slots, safe_margin=safe_margin)
    assets = assets or {}
    source = _local_path(source, "Overlay source")
    if source.is_symlink() or not source.is_file():
        raise ValueError("Overlay source is missing or redirected.")
    with Image.open(source) as original:
        canvas = original.convert("RGBA")
        draw = ImageDraw.Draw(canvas)
        for slot in normalized:
            box = tuple(round(value * size / 1000) for value, size in zip(
                (slot["x"], slot["y"], slot["x"] + slot["w"], slot["y"] + slot["h"]),
                (canvas.width, canvas.height, canvas.width, canvas.height)))
            if slot["type"] == "text":
                font = ImageFont.load_default()
                bounds = draw.textbbox((0, 0), slot["copy"], font=font)
                if bounds[2] - bounds[0] > box[2] - box[0] or bounds[3] - bounds[1] > box[3] - box[1]:
                    raise ValueError(f"Text does not fit reserved slot {slot['id']}.")
                draw.text((box[0] - bounds[0], box[1] - bounds[1]), slot["copy"], fill=(0, 0, 0, 255), font=font)
            else:
                if slot["id"] not in assets:
                    raise ValueError(f"Missing local asset for slot {slot['id']}.")
                with Image.open(_local_path(assets[slot["id"]], "Overlay asset")) as asset:
                    _asset(assets[slot["id"]], slot["asset_sha256"])
                    layer = asset.convert("RGBA")
                    resampling = getattr(Image, "Resampling", Image)
                    layer.thumbnail((max(1, box[2] - box[0]), max(1, box[3] - box[1])), resampling.LANCZOS)
                    x = box[0] + (box[2] - box[0] - layer.width) // 2
                    y = box[1] + (box[3] - box[1] - layer.height) // 2
                    canvas.alpha_composite(layer, (x, y))
        output = _local_path(output, "Overlay output")
        if output.is_symlink() or (output.exists() and not output.is_file()):
            raise ValueError("Overlay output is redirected or not a regular file.")
        output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd, temporary = tempfile.mkstemp(prefix=".overlay-", suffix=output.suffix, dir=output.parent)
        os.close(fd)
        temporary = Path(temporary)
        try:
            if output.suffix.lower() in (".jpg", ".jpeg"):
                canvas.convert("RGB").save(temporary, format="JPEG", quality=95, optimize=False, progressive=False)
            else:
                canvas.save(temporary, format="PNG", optimize=False)
            os.replace(temporary, output)
        finally:
            temporary.unlink(missing_ok=True)
    return {"output": str(output), "sha256": digest(output.read_bytes()), "slot_sha256": slot_hash(normalized, safe_margin=safe_margin)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--slots", type=Path, required=True)
    parser.add_argument("--safe-margin", type=float, default=24)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--asset", action="append", default=[], metavar="SLOT=PATH",
                        help="local Logo or QR asset, repeated per reserved slot")
    args = parser.parse_args(argv)
    try:
        slots_path = _local_path(args.slots, "Slots input")
        slots = json.loads(slots_path.read_text(encoding="utf-8-sig"))
        result = {"valid": True, "slot_sha256": slot_hash(slots, safe_margin=args.safe_margin), "count": len(slots)}
        if args.source or args.output:
            if not args.source or not args.output:
                raise ValueError("--source and --output must be used together.")
            assets = {}
            for item in args.asset:
                if "=" not in item:
                    raise ValueError("Each --asset must use SLOT=PATH.")
                slot_id, path = item.split("=", 1)
                if not slot_id or not path or slot_id in assets:
                    raise ValueError("Each asset slot must be unique and non-empty.")
                assets[slot_id] = path
            result.update(render_overlay(args.source, args.output, slots, assets=assets, safe_margin=args.safe_margin))
    except (OSError, TypeError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=sys.stdout.encoding != "utf-8", indent=2))


if __name__ == "__main__":
    main()
