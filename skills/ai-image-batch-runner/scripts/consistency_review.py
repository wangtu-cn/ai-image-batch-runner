"""Validate a manual cross-image consistency review bound to an identity card."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

from batch_state import digest, write_atomic
import creative_plan as creative
import product_identity

DECISIONS = {"approve", "review", "redo"}
VERDICTS = {"match", "diff", "unknown"}
DIMENSIONS = ("silhouette", "color", "label", "components", "material", "lighting", "composition")
REVIEW_KEYS = {
    "version", "identity_card_sha256", "style_sha256", "shots", "consistency_score",
    "dimensions", "features", "decision", "note", "manual_only", "sha256",
}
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


def _text(value, label):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or "\0" in value:
        raise ValueError(f"{label} must be printable text.")
    if len(value.strip()) > 2000:
        raise ValueError(f"{label} is too long.")
    if (any(pattern.search(value) for pattern in creative.SECRET_PATTERNS)
            or re.search(r"https?://|[/\\]Users[/\\]|密钥|密码|账户|账号|订单|授权码|权限", value, re.I)):
        raise ValueError(f"{label} contains a URL, path or private data.")
    return value.strip()


def _without_digest(review):
    return {key: review[key] for key in REVIEW_KEYS if key != "sha256"}


def _record(review):
    return digest(json.dumps(_without_digest(review), ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode())


def _locked_names(card):
    return [feature["name"] for feature in card["locked_features"]]


def build(card, shots, consistency_score, dimensions, features, decision, note, style_sha256=None):
    """Create a review. All visual judgements remain explicit human inputs."""
    product_identity.validate(card)
    if not isinstance(shots, list) or not shots:
        raise ValueError("At least one output shot is required.")
    normalized_shots = []
    seen, sha_seen = set(), set()
    for shot in shots:
        if not isinstance(shot, dict) or set(shot) != {"id", "sha256"}:
            raise ValueError("Each shot needs id and sha256.")
        shot_id, sha = shot["id"], shot["sha256"]
        if not isinstance(shot_id, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", shot_id):
            raise ValueError("Shot IDs must be short stable names.")
        if (shot_id in seen or not isinstance(sha, str) or not SHA256.fullmatch(sha)
                or sha in sha_seen):
            raise ValueError("Shot IDs and hashes must be unique and valid.")
        seen.add(shot_id)
        sha_seen.add(sha)
        normalized_shots.append({"id": shot_id, "sha256": sha})
    if type(consistency_score) is not int or not 0 <= consistency_score <= 7:
        raise ValueError("consistency_score must be an integer from 0 to 7.")
    if not isinstance(dimensions, dict) or set(dimensions) != set(DIMENSIONS) or any(v not in VERDICTS for v in dimensions.values()):
        raise ValueError("Provide one match, diff or unknown verdict for each consistency dimension.")
    names = _locked_names(card)
    if not isinstance(features, dict) or set(features) != set(names) or any(v not in VERDICTS for v in features.values()):
        raise ValueError("Provide one verdict for every locked feature.")
    if not isinstance(decision, str) or decision not in DECISIONS:
        raise ValueError("Decision must be approve, review or redo.")
    if style_sha256 is not None and (not isinstance(style_sha256, str) or not SHA256.fullmatch(style_sha256)):
        raise ValueError("style_sha256 must be a valid digest when provided.")
    if (card["style"] and style_sha256 != card["style"]["sha256"]) or (not card["style"] and style_sha256 is not None):
        raise ValueError("Style binding does not match the identity card.")
    review = {
        "version": 1,
        "identity_card_sha256": card["sha256"],
        "style_sha256": style_sha256,
        "shots": normalized_shots,
        "consistency_score": consistency_score,
        "dimensions": {key: dimensions[key] for key in DIMENSIONS},
        "features": {name: features[name] for name in names},
        "decision": decision,
        "note": _text(note, "note"),
        "manual_only": True,
    }
    review["sha256"] = _record(review)
    validate(card, review)
    return review


def validate(card, review):
    product_identity.validate(card)
    if not isinstance(review, dict) or set(review) != REVIEW_KEYS or review.get("version") != 1:
        raise ValueError("Consistency review fields or version are invalid.")
    if review["identity_card_sha256"] != card["sha256"]:
        raise ValueError("Consistency review is bound to a different identity card.")
    if (review["style_sha256"] is not None
            and (not isinstance(review["style_sha256"], str) or not SHA256.fullmatch(review["style_sha256"]))):
        raise ValueError("Consistency review style hash is invalid.")
    if ((card["style"] and review["style_sha256"] != card["style"]["sha256"])
            or (not card["style"] and review["style_sha256"] is not None)):
        raise ValueError("Consistency review style binding does not match the card.")
    shots = review["shots"]
    if not isinstance(shots, list) or not shots:
        raise ValueError("Consistency review has no bound output shots.")
    seen, sha_seen = set(), set()
    for shot in shots:
        if not isinstance(shot, dict) or set(shot) != {"id", "sha256"}:
            raise ValueError("Consistency review shot binding is invalid.")
        if (not isinstance(shot["id"], str) or shot["id"] in seen
                or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,31}", shot["id"])):
            raise ValueError("Consistency review shot IDs are invalid or duplicated.")
        if (not isinstance(shot["sha256"], str) or not SHA256.fullmatch(shot["sha256"])
                or shot["sha256"] in sha_seen):
            raise ValueError("Consistency review shot hash is invalid.")
        seen.add(shot["id"])
        sha_seen.add(shot["sha256"])
    if type(review["consistency_score"]) is not int or not 0 <= review["consistency_score"] <= 7:
        raise ValueError("Consistency score must be an integer from 0 to 7.")
    if not isinstance(review["dimensions"], dict) or set(review["dimensions"]) != set(DIMENSIONS) or any(v not in VERDICTS for v in review["dimensions"].values()):
        raise ValueError("Consistency dimensions are incomplete or invalid.")
    names = _locked_names(card)
    if not isinstance(review["features"], dict) or set(review["features"]) != set(names) or any(v not in VERDICTS for v in review["features"].values()):
        raise ValueError("Locked feature verdicts are incomplete or invalid.")
    if (not isinstance(review["decision"], str) or review["decision"] not in DECISIONS
            or not isinstance(review["manual_only"], bool) or not review["manual_only"]):
        raise ValueError("Consistency review decision or manual-only marker is invalid.")
    _text(review["note"], "note")
    if review["decision"] == "approve":
        if review["consistency_score"] < 6:
            raise ValueError("Approval requires a consistency score of at least 6.")
        if any(value != "match" for value in review["dimensions"].values()) or any(value != "match" for value in review["features"].values()):
            raise ValueError("Approval requires every manual consistency and feature verdict to match.")
    if not isinstance(review["sha256"], str) or not SHA256.fullmatch(review["sha256"]) or review["sha256"] != _record(review):
        raise ValueError("Consistency review digest does not match its contents.")
    return review


def load(card_path, review_path):
    review_path = _local_path(review_path, "Review input")
    return validate(product_identity.load(card_path), json.loads(review_path.read_text(encoding="utf-8-sig")))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--card", type=Path, required=True, help="identity card JSON or a commerce plan JSON")
    parser.add_argument("--review", type=Path, help="existing review JSON to validate")
    parser.add_argument("--create-input", type=Path, help="JSON object with build() arguments except card")
    parser.add_argument("--output", type=Path, help="where to write a newly created review JSON")
    args = parser.parse_args(argv)
    try:
        card = product_identity.load(args.card)
        if bool(args.review) == bool(args.create_input):
            raise ValueError("Use exactly one of --review or --create-input.")
        if args.create_input:
            if not args.output:
                raise ValueError("--output is required with --create-input.")
            input_path = _local_path(args.create_input, "Review creation input")
            data = json.loads(input_path.read_text(encoding="utf-8-sig"))
            if not isinstance(data, dict):
                raise ValueError("--create-input must contain a JSON object.")
            review = build(card, **data)
            if args.output.is_symlink() or (args.output.exists() and not args.output.is_file()):
                raise ValueError("Review output is redirected or not a regular file.")
            output = _local_path(args.output, "Review output")
            output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            write_atomic(output, (json.dumps(review, ensure_ascii=False, indent=2) + "\n").encode(), force=True)
        else:
            review_path = _local_path(args.review, "Review input")
            review = validate(card, json.loads(review_path.read_text(encoding="utf-8-sig")))
    except (OSError, TypeError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    print(json.dumps({"valid": True, "decision": review["decision"], "consistency_score": review["consistency_score"], "shots": len(review["shots"])}, ensure_ascii=sys.stdout.encoding != "utf-8", indent=2))


if __name__ == "__main__":
    main()
