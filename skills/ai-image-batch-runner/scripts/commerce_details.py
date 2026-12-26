"""Local, per-image detail annotations. No upload, generation, or order state."""
from __future__ import annotations

from html import escape
import io
import json
from pathlib import Path

from batch_state import digest, safe_path, write_json
from creative_plan import local_input
from commerce_quality import VERDICTS, Image


def boxes(values, count):
    if not isinstance(values, list) or len(values) != count:
        raise ValueError("请按本款核对项顺序逐项标出位置，看不清用 null。")
    for box in values:
        if box is None:
            continue
        if (not isinstance(box, list) or len(box) != 4
                or not all(type(v) is int and 0 <= v <= 1000 for v in box)
                or box[0] >= box[2] or box[1] >= box[3]):
            raise ValueError("细节框须为 0–1000 的左、上、右、下四个整数，且有实际面积。")
    return values


def targets(current):
    for shot in current.values():
        if "image" not in shot:
            continue
        yield shot, shot, "校正版" if shot.get("corrected") else "原稿"
        if "candidate" in shot:
            yield shot, shot["candidate"], "校正版 · 待选"
        if "original" in shot:
            yield shot, shot["original"], "校正前"


def area_path(shot, image):
    return safe_path(Path(shot["workspace"]), "areas-" + image["sha256"] + ".json")


def binding(shot, image, reference, names):
    return dict(id=shot["id"], revision=shot["revision"], reference_sha256=reference,
                sha256=image["sha256"], names=list(names))


def load_areas(path, identity):
    if not path.exists():
        return {}
    data = json.loads(path.read_bytes())
    if (not isinstance(data, dict) or data.get("binding") != identity
            or set(data) != {"binding", "reference", "boxes"}):
        raise ValueError("细节框与本款、原片或成片不符。")
    for field in ("reference", "boxes"):
        boxes(data[field], len(identity["names"]))
    return data


def annotate(path, current, reference, names):
    data = json.loads(local_input(path, {".json"}).read_text(encoding="utf-8-sig"))
    if (not names or not isinstance(data, dict) or set(data) != {"reference_sha256", "reference", "images"}
            or data["reference_sha256"] != reference or not isinstance(data["images"], list) or not data["images"]):
        raise ValueError("请核对原片摘要、核对项和成片列表。")
    ref = boxes(data["reference"], len(names))
    available = {(s["id"], i["sha256"]): (s, i) for s, i, _ in targets(current)}
    updates = {}
    for entry in data["images"]:
        if not isinstance(entry, dict) or set(entry) != {"id", "sha256", "boxes"}:
            raise ValueError("每张成片须提供编号、文件摘要和细节框。")
        key = entry["id"], entry["sha256"]
        if key not in available:
            raise ValueError("请核对当前成片编号和摘要。原稿和校正版应分别定位。")
        shot, image = available[key]
        target = area_path(shot, image)
        if target in updates:
            raise ValueError("同一张图不能重复定位。")
        identity = binding(shot, image, reference, names)
        load_areas(target, identity)
        updates[target] = dict(binding=identity, reference=ref, boxes=boxes(entry["boxes"], len(names)))
    for target, content in updates.items():
        write_json(target, content)


def patches(path, sha, regions):
    """Small registered views only. Do not compare invisible pixels or unbound files."""
    if Image is None or not hasattr(Image, "Resampling"):
        return None
    try:
        raw = Path(path).read_bytes()
        if digest(raw) != sha:
            return None
        with Image.open(io.BytesIO(raw), formats=["PNG", "JPEG", "WEBP"]) as im:
            if (im.width * im.height > 50_000_000 or max(im.size) > 16384
                    or getattr(im, "is_animated", False) or im.getexif().get(274, 1) != 1):
                return None
            result = []
            for box in regions:
                patch = None
                if box:
                    l, t, r, b = (round(v*n/1000) for v, n in zip(box, im.size*2))
                    if min(r-l, b-t) >= 24:
                        patch = im.crop((l, t, r, b)).convert("RGBA").resize((64, 64), Image.Resampling.BILINEAR)
                result.append(patch)
            return result
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def spot(left, right):
    """Find a local change, not a product match. Each grid cell covers 1/16 of the detail."""
    if left is None or right is None:
        return None
    from PIL import ImageChops, ImageStat
    alpha = ImageChops.darker(left.getchannel("A"), right.getchannel("A"))
    visible = alpha.point(lambda a: 255 if a >= 224 else 0)
    if visible.histogram()[255] < 1024:
        return None
    a, b = left.convert("RGB"), right.convert("RGB")
    # Compensate for a uniform exposure change. Ignore mostly transparent cells.
    shift = (sum(ImageStat.Stat(b, visible).mean) - sum(ImageStat.Stat(a, visible).mean)) / 3
    adjusted = a.point(lambda v: v + max(-24, min(24, round(shift))))
    delta = ImageChops.difference(adjusted, b)
    peak, cell = -1, None
    for y in range(4):
        for x in range(4):
            tile = (x*16, y*16, (x+1)*16, (y+1)*16)
            mask = visible.crop(tile)
            if mask.histogram()[255] < 160:
                continue
            score = sum(ImageStat.Stat(delta.crop(tile), mask).mean) / 3
            if score > peak:
                peak, cell = score, [x, y]
    if cell is None:
        return None
    return dict(status="focus", cell=cell) if peak >= 28 else dict(status="quiet")


def comparison(current, reference, names, features, photo):
    views = []
    cache = {}
    for shot, image, label in targets(current):
        identity = binding(shot, image, reference, names)
        try:
            areas = load_areas(area_path(shot, image), identity)
        except (ValueError, RuntimeError, OSError):
            areas = {"error": "标注损坏或不匹配，已回到全图。"}
        hints = {}
        if "reference" in areas:
            key = json.dumps(areas["reference"])
            if key not in cache:
                cache[key] = patches(photo, reference, areas["reference"])
            left = cache[key]
            right = patches(image["image"], image["sha256"], areas["boxes"]) if left else None
            if right:
                for name, a, b in zip(names, left, right):
                    hint = spot(a, b)
                    if hint:
                        hints[name] = hint
                if hints:
                    # Ephemeral report only. Never change order state, reviews or approvals.
                    image["detail_hints"] = hints
        # Never transfer the review of an original to a new local alternative.
        checks = shot.get("checks", {}) if image is shot else {}
        if image is shot.get("original"):
            checks = shot.get("original_review", {}).get("checks", {})
        views.append(dict(title=f'{shot["id"]} · {shot["title"]} · {label}',
                          image=Path(image["image"]).as_uri(), areas=areas,
                          hints=[hints.get(n) for n in names],
                          verdicts=[VERDICTS[checks.get(n, "unknown")] for n in names]))
    data = dict(names=names, expected=[f["keep"] for f in features], views=views)
    return escape(json.dumps(data, ensure_ascii=False)) if views and names else ""
