"""Build and validate a local product identity card. No image recognition or upload."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from batch_state import digest
import creative_plan as creative

SHA256 = re.compile(r"[0-9a-f]{64}\Z")
MAX_DECLARATIONS = 16
MAX_TEXT = 240
CARD_KEYS = {
    "version", "product", "sku", "category", "identity_statement",
    "locked_features", "locked_text", "forbidden_changes", "references",
    "style", "sha256",
}
CATEGORIES = {"garment", "digital", "beauty", "food", "accessory", "home"}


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


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or "\0" in value or not value.isprintable():
        raise ValueError(f"{label} must be a printable single-line string.")
    value = value.strip()
    if (len(value) > MAX_TEXT or any(pattern.search(value) for pattern in creative.SECRET_PATTERNS)
            or re.search(r"密钥|密码|账户|账号|订单|授权码|权限", value, re.I)):
        raise ValueError(f"{label} contains private data or is too long.")
    if re.search(r"https?://", value, re.I):
        raise ValueError(f"{label} must not contain a URL.")
    return value


def _declarations(value, label):
    if value is None:
        return []
    if not isinstance(value, list) or len(value) > MAX_DECLARATIONS:
        raise ValueError(f"{label} must contain at most {MAX_DECLARATIONS} items.")
    result = []
    seen = set()
    for item in value:
        text = _text(item, label)
        key = text.casefold()
        if key in seen:
            raise ValueError(f"{label} must not contain duplicates.")
        seen.add(key)
        result.append(text)
    return result


def declarations(value, label):
    """Validate a merchant declaration list without exposing private data."""
    return _declarations(value, label)


def _features(value):
    if value is None:
        return []
    if not isinstance(value, list) or not 1 <= len(value) <= 8:
        raise ValueError("locked_features must contain 1 to 8 items when provided.")
    result = []
    seen = set()
    for item in value:
        if not isinstance(item, dict) or set(item) != {"name", "keep"}:
            raise ValueError("Each locked feature needs name and keep.")
        name = _text(item["name"], "feature name")
        keep = _text(item["keep"], "feature description")
        if len(name) > 24 or name.casefold() in seen:
            raise ValueError("Feature names must be short and unique.")
        seen.add(name.casefold())
        result.append({"name": name, "keep": keep})
    return result


def _references(assets):
    if not isinstance(assets, dict) or not assets:
        raise ValueError("At least one reference is required for an identity card.")
    result = []
    for role, asset in sorted(assets.items()):
        if not isinstance(role, str) or not re.fullmatch(r"[a-z][a-z0-9_-]{0,31}", role):
            raise ValueError("Reference roles must use short lowercase names.")
        if not isinstance(asset, dict) or set(asset) != {"sha256", "sku"}:
            raise ValueError("Reference bindings must contain sha256 and sku.")
        sha = asset["sha256"]
        if (not isinstance(sha, str) or not SHA256.fullmatch(sha) or not isinstance(asset["sku"], str)
                or asset["sku"] != asset["sku"].strip()):
            raise ValueError("Reference bindings contain an invalid digest or SKU.")
        result.append({"role": role, "sku": _text(asset["sku"], "reference SKU"), "sha256": sha})
    return result


def _style(value):
    if value in (None, ""):
        return None
    value = _text(value, "style")
    return {"look": value, "sha256": digest(value.encode())}


def _without_digest(card):
    return {key: card[key] for key in CARD_KEYS if key != "sha256"}


def _record(card):
    return digest(json.dumps(_without_digest(card), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def build(product, assets):
    """Build a card from a validated commerce brief and local reference hashes."""
    if not isinstance(product, dict):
        raise ValueError("Product brief must be an object.")
    for key in ("product", "sku", "category", "identity"):
        if key not in product:
            raise ValueError(f"Product brief is missing {key}.")
    category = product["category"]
    if not isinstance(category, str) or category not in CATEGORIES:
        raise ValueError("Unsupported product category.")
    card = {
        "version": 1,
        "product": _text(product["product"], "product"),
        "sku": _text(product["sku"], "sku"),
        "category": category,
        "identity_statement": _text(product["identity"], "identity"),
        "locked_features": _features(product.get("features")),
        "locked_text": _declarations(product.get("locked_text"), "locked_text"),
        "forbidden_changes": _declarations(product.get("forbidden_changes"), "forbidden_changes"),
        "references": _references(assets),
        "style": _style(product.get("style")),
    }
    card["sha256"] = _record(card)
    return card


def validate(card):
    if not isinstance(card, dict) or set(card) != CARD_KEYS or card.get("version") != 1:
        raise ValueError("Identity card fields or version are invalid.")
    _text(card["product"], "product")
    _text(card["sku"], "sku")
    if not isinstance(card["category"], str) or card["category"] not in CATEGORIES:
        raise ValueError("Identity card category is invalid.")
    _text(card["identity_statement"], "identity")
    _features(card["locked_features"] or None)
    _declarations(card["locked_text"], "locked_text")
    _declarations(card["forbidden_changes"], "forbidden_changes")
    _references({item["role"]: {"sku": item["sku"], "sha256": item["sha256"]}
                 for item in card["references"]})
    style = card["style"]
    if style is not None:
        if not isinstance(style, dict) or set(style) != {"look", "sha256"} or _style(style["look"]) != style:
            raise ValueError("Identity card style binding is invalid.")
    if not isinstance(card["sha256"], str) or not SHA256.fullmatch(card["sha256"]) or card["sha256"] != _record(card):
        raise ValueError("Identity card digest does not match its contents.")
    return card


def bind(card, assets):
    """Require the current local asset hashes to be exactly the card's references."""
    validate(card)
    expected = {(item["role"], item["sku"], item["sha256"]) for item in card["references"]}
    actual = {(role, asset.get("sku"), asset.get("sha256")) for role, asset in assets.items()}
    if expected != actual:
        raise ValueError("Current references do not match the identity card.")
    return True


def lock_prompt(card):
    validate(card)
    lines = [
        "商品身份锁定。仅以已绑定参考图为准，不替换 SKU，不镜像，不重设计。",
        f"身份声明 · {card['identity_statement']}",
    ]
    lines.extend(f"锁定特征 · {item['name']} · {item['keep']}" for item in card["locked_features"])
    lines.extend(f"必须逐字后合成 · {text}" for text in card["locked_text"])
    lines.extend(f"禁止改变 · {text}" for text in card["forbidden_changes"])
    lines.append("模型结果只作候选，文字、Logo、二维码和 SKU 仍需人工或本机后合成核验。")
    return "\n".join(lines)


def load(path):
    path = _local_path(path, "Identity card")
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 65536:
        raise ValueError("Identity card file is unavailable or unsafe.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(data, dict) and "identity_card" in data:
            data = data["identity_card"]
        return validate(data)
    except (OSError, json.JSONDecodeError, TypeError, KeyError, ValueError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith("Identity card"):
            raise
        raise ValueError("Invalid identity card JSON.") from None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("card", type=Path)
    args = parser.parse_args(argv)
    try:
        card = load(args.card)
    except (OSError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print(json.dumps({"valid": True, "sha256": card["sha256"], "references": len(card["references"])},
                     ensure_ascii=sys.stdout.encoding != "utf-8", indent=2))


if __name__ == "__main__":
    main()
