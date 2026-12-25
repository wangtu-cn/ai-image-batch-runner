"""Offline installation and timing diagnostics. No credentials or API requests."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys

VERSION = "1.4.0"
SCRIPTS = Path(__file__).resolve().parent


def installation():
    info = {"version": VERSION, "scripts": str(SCRIPTS), "python": sys.version.split()[0],
            "python_supported": sys.version_info >= (3, 9), "mismatched": []}
    manifest = SCRIPTS / "checksums.json"
    try:
        files = json.loads(manifest.read_text(encoding="utf-8"))
        if not isinstance(files, dict) or "runner_info.py" not in files:
            raise ValueError
        for name, expected in files.items():
            path = SCRIPTS / name
            if (Path(name).name != name or not name.endswith(".py") or not path.is_file()
                    or hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest() != expected):
                info["mismatched"].append(name)
    except (OSError, TypeError, ValueError):
        info["mismatched"].append("checksums.json")
    if not info["mismatched"]:
        try:
            from update import verify_package
            release, info["package_sha256"] = verify_package(SCRIPTS.parent)
            if release != VERSION:
                raise ValueError
        except (ImportError, OSError, ValueError, TypeError, KeyError):
            info["mismatched"].append("package.json")
    info["ok"] = not info["mismatched"] and info["python_supported"]
    return info


def diagnose(rows):
    from batch_timing import METRICS, dominant_stage, measured as is_measurement, transfer_hint

    measured = [r for r in rows if r.get("ok") and not r.get("skipped")]
    stats = {}
    for field in METRICS:
        values = sorted(r[field] for r in measured if is_measurement(r.get(field)))
        if values:
            stats[field] = {"n": len(values), "median": round(statistics.median(values), 3),
                            "p95": values[math.ceil(len(values) * .95) - 1]}
    stages = [s for s in ("api_seconds", "download_seconds", "save_seconds") if s in stats]
    return {"dominant_stage_counts": dict(Counter(dominant_stage(r) for r in measured)),
            "possible_slow_transfers": dict(Counter(h for r in measured for h in transfer_hint(r))),
            "reference_reuses": sum(r.get("reference_reused") is True for r in measured),
            "measured": len(measured), "skipped": sum(bool(r.get("skipped")) for r in rows),
            "failure_stages": dict(Counter(r.get("stage", "unknown") for r in rows if not r.get("ok"))),
            "largest_median_stage": max(stages, key=lambda s: stats[s]["median"]) if stages else None,
            "timings": stats}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--diagnose", type=Path, help="Read an existing batch-results.json")
    args = parser.parse_args()
    if args.diagnose:
        try:
            report = json.loads(args.diagnose.read_text(encoding="utf-8"))
            data = diagnose(report["results"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, ImportError):
            parser.error("Cannot read batch results")
    else:
        data = installation()
    print(json.dumps(data, indent=2, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8"))
    sys.exit(0 if data.get("ok", True) else 1)
