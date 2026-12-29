"""Rebuild release checksums for the tracked Skill. Stage intended new files first."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1] / "skills" / "ai-image-batch-runner"
SCRIPTS = ROOT / "scripts"


def checksum(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected regular file: {path}")
    data = path.read_bytes()
    if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2"):
        data = data.replace(b"\r\n", b"\n")
    return hashlib.sha256(data).hexdigest()


def save(path, data):
    if path.is_symlink():
        raise ValueError(f"Refusing symlink: {path}")
    path.write_bytes((json.dumps(data, sort_keys=True, indent=2) + "\n").encode())


if __name__ == "__main__":
    sys.path.insert(0, str(SCRIPTS))
    import promo

    # File URLs cannot fetch neighboring prompt files. Ship a derived offline copy.
    catalog = json.dumps([shot.card() for shot in promo.SHOTS], ensure_ascii=False, indent=2)
    (promo.ROOT / "shots.js").write_text("window.promoShots = " + catalog + ";\n", encoding="utf-8")
    version, = re.findall(r'^VERSION = "([^"]+)"$', (SCRIPTS / "runner_info.py").read_text(), re.M)
    files = subprocess.check_output(["git", "ls-files", "-z", "."], cwd=ROOT).decode().strip("\0").split("\0")
    save(SCRIPTS / "checksums.json", {Path(k).name: checksum(ROOT / k)
                                    for k in files if k.startswith("scripts/") and k.endswith(".py")})
    save(ROOT / "package.json", dict(version=version,
                                    files={k: checksum(ROOT / k) for k in files if k != "package.json"}))
    subprocess.run([sys.executable, "-B", str(SCRIPTS / "runner_info.py")], check=True)
