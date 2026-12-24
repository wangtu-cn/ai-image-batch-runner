"""Check official stable releases and replace a standalone Skill installation."""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import unicodedata
import urllib.parse
import urllib.request
import uuid
import zipfile

NAME = "ai-image-batch-runner"
REPO = "wangtu-cn/" + NAME
LATEST = f"https://api.github.com/repos/{REPO}/releases/latest"
HOSTS = {"github.com", "api.github.com", "release-assets.githubusercontent.com",
         "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
ROOT = Path(__file__).absolute().parents[1]
MAX_BYTES = 64 * 1024 * 1024


class UpdateError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise UpdateError(message)


def version(value):
    require(isinstance(value, str) and re.fullmatch(r"v?(?:0|[1-9]\d{0,7})(?:\.(?:0|[1-9]\d{0,7})){2}", value, re.ASCII),
            "Expected a stable version such as 1.2.1.")
    return value.lstrip("v")


def number(value):
    return tuple(map(int, version(value).split(".")))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def safe_node(path):
    # st_file_attributes also detects Windows junctions on Python 3.9.
    info = path.lstat()
    require(not stat.S_ISLNK(info.st_mode) and not (getattr(info, "st_file_attributes", 0) & 1024),
            "Refusing a link or reparse point.")
    return info


def verify_package(root: Path) -> tuple[str, str]:
    """Verify an installed tree as data. No imports from the target or network access."""
    safe_node(root)
    hashes = {}
    total = 0
    for folder, dirs, files in os.walk(root, onerror=raise_walk_error):
        for name in dirs + files:
            path = Path(folder) / name
            info = safe_node(path)
            if stat.S_ISDIR(info.st_mode):
                continue
            require(stat.S_ISREG(info.st_mode), "Unexpected special file.")
            relative = path.relative_to(root).as_posix()
            if name == ".DS_Store" or re.fullmatch(r"scripts/__pycache__/[^/]+\.pyc", relative):
                continue
            total += info.st_size
            require(total <= MAX_BYTES, "Installation exceeds package size limit.")
            hashes[relative] = path
    must = {"package.json", "SKILL.md", "scripts/runner_info.py", "scripts/checksums.json",
            "scripts/update.py", "scripts/run_image_batch.py", "scripts/run_image_edit_batch.py"}
    require(must <= hashes.keys(), "Incomplete installation. Restore a complete release.")
    manifest = hashes.pop("package.json").read_bytes().replace(b"\r\n", b"\n")
    doc = json.loads(manifest)
    require(isinstance(doc, dict) and isinstance(doc.get("files"), dict), "Invalid package manifest.")
    release = version(doc.get("version"))
    require(doc["files"].keys() == hashes.keys(), "Local files differ from the package. Preserve them before upgrading.")
    scripts = {}
    for key, path in hashes.items():
        data = path.read_bytes()
        if path.suffix.lower() not in (".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".woff", ".woff2"):
            data = data.replace(b"\r\n", b"\n")
        require(sha(data) == doc["files"][key], "Local changes or corrupt package detected.")
        if key.startswith("scripts/") and key.endswith(".py"):
            scripts[path.name] = sha(data)
    require(scripts == json.loads(hashes["scripts/checksums.json"].read_bytes()), "Script checksums disagree.")
    code = hashes["scripts/runner_info.py"].read_text(encoding="utf-8")
    require(re.findall(r'^VERSION = "([^"]+)"$', code, re.M) == [release], "Package versions disagree.")
    return release, sha(manifest)


def raise_walk_error(exc):
    raise exc


def trusted(url):
    p = urllib.parse.urlsplit(url)
    require(p.scheme == "https" and p.netloc in HOSTS, "Unexpected download host.")


class GithubRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, url):
        trusted(url)
        return super().redirect_request(req, fp, code, msg, headers, url)


def fetch(url, limit):
    trusted(url)
    req = urllib.request.Request(url, headers={"User-Agent": NAME + "-updater"})
    with urllib.request.build_opener(GithubRedirect()).open(req, timeout=35) as response:
        data = response.read(limit + 1)
    require(0 < len(data) <= limit, "Unexpected download length.")
    return data


def latest():
    doc = json.loads(fetch(LATEST, 512 * 1024))
    target = version(doc["tag_name"])
    require(doc["tag_name"] == "v" + target and doc["draft"] is False and doc["prerelease"] is False,
            "Expected a published stable release.")
    name = f"{NAME}-v{target}.zip"
    url = f"https://github.com/{REPO}/releases/download/v{target}/{name}"
    assets = [a for a in doc["assets"] if a.get("name") == name]
    require(len(assets) == 1 and assets[0]["browser_download_url"] == url and assets[0]["state"] == "uploaded",
            "Official installation ZIP unavailable.")
    digest = assets[0].get("digest")
    candidates = set(re.findall(r"(?i)\b[a-f0-9]{64}\b", doc.get("body") or ""))
    if digest is not None:
        require(re.fullmatch(r"sha256:[0-9a-f]{64}", digest), "Invalid release checksum.")
        candidates.add(digest[7:])
    require(len(candidates) == 1, "Release checksum missing or inconsistent.")
    return target, candidates.pop().lower(), url


def unpack(data, stage):
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        entries = archive.infolist()
        require(len(entries) <= 512 and sum(e.file_size for e in entries) <= MAX_BYTES, "Package too large.")
        names = set()
        for e in entries:
            name = e.filename.removesuffix("/")
            parts = name.split("/")
            canonical = unicodedata.normalize("NFC", name).casefold()
            kind = stat.S_IFMT(e.external_attr >> 16)
            require(parts[0] == NAME and canonical not in names and e.orig_filename == e.filename
                    and not any(p in ("", ".", "..", "__pycache__") or p.endswith((" ", ".")) or
                                re.search(r'[\\:\x00-\x1f]', p) or re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", p)
                                for p in parts)
                    and kind in (0, stat.S_IFDIR if e.is_dir() else stat.S_IFREG), "Unsafe release entry.")
            names.add(canonical)
            if not e.is_dir():
                path = stage.joinpath(*parts)
                path.parent.mkdir(parents=True, exist_ok=True)
                with path.open("xb") as f:
                    f.write(archive.read(e))
    return stage / NAME


def check_destination(root):
    require(root.name == NAME, "Run the updater inside the named Skill installation.")
    for folder in (root, *root.parents):
        safe_node(folder)
        require(not (folder / ".git").exists(), "Update the source checkout with Git instead.")


def swap(root, target, backup, expected, replacement):
    require(not os.path.lexists(backup), "Backup already exists. Nothing was overwritten.")
    require(verify_package(root) == expected and verify_package(target) == replacement,
            "Installation changed during the operation.")
    try:
        root.rename(backup)
        target.rename(root)
        require(verify_package(root) == replacement, "Post-install verification failed.")
    except BaseException:
        # A signal can arrive after either rename has succeeded, before it returns.
        if not os.path.lexists(backup):
            raise
        try:
            if os.path.lexists(root):
                require(not os.path.lexists(target), "Unexpected installation conflict.")
                # A visible install may already contain user-created files. Never
                # put it back into the disposable extraction directory.
                failed = target if target.parent == backup.parent else backup.parent / ("failed-" + uuid.uuid4().hex)
                require(not os.path.lexists(failed), "Unexpected backup conflict.")
                root.rename(failed)
            backup.rename(root)
        except (OSError, ValueError):
            raise UpdateError("Restore interrupted. Preserve both directories and inspect the sibling backups.") from None
        raise


def run(root, action, target=None, checksum=None, yes=False):
    current = verify_package(root)
    history = root.parent / ("." + NAME + "-backups")
    previous = history / current[0]
    if target is not None:
        target = version(target)
    if action == "rollback":
        if os.path.lexists(history):
            safe_node(history)
        if not os.path.lexists(previous):
            require(not yes and target is None, "No matching backup.")
            return dict(current=current[0], available=False, changed=False)
        candidate = verify_package(previous)
        require(number(candidate[0]) < number(current[0]), "Unexpected rollback version.")
        desired, fingerprint = candidate
    else:
        desired, fingerprint, url = latest()
    available = action == "rollback" or number(desired) > number(current[0])
    summary = dict(current=current[0], target=desired, sha256=fingerprint, available=available, changed=False)
    if action == "check":
        return summary
    require(available and (action != "apply" or target) and (target is None or target == desired),
            "Target unavailable, changed or not newer. Check the release again.")
    check_destination(root)
    if os.path.lexists(history):
        safe_node(history)
    backup = history / (desired if action == "apply" else "restored-from-" + uuid.uuid4().hex)
    require(not os.path.lexists(backup), "Backup already exists. Nothing was overwritten.")
    if not yes:
        return summary
    require(target == desired and checksum == fingerprint, "Confirm the exact preview version and SHA-256.")
    history.mkdir(mode=0o700, exist_ok=True)
    lock = history / "updating"
    require(not os.path.lexists(lock), "Update already active or interrupted. Inspect backups first.")
    lock.mkdir()
    try:
        if action == "apply":
            data = fetch(url, MAX_BYTES)
            require(sha(data) == fingerprint, "Downloaded ZIP checksum mismatch.")
            with tempfile.TemporaryDirectory(dir=history) as stage:
                package = unpack(data, Path(stage))
                replacement = verify_package(package)
                require(replacement[0] == desired, "ZIP version mismatch.")
                swap(root, package, backup, current, replacement)
        else:
            swap(root, previous, backup, current, candidate)
    finally:
        lock.rmdir()
    return dict(summary, changed=True, installed=desired, backup=str(backup))


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parsers = parser.add_subparsers(dest="action", required=True)
    parsers.add_parser("check")
    for action in ("apply", "rollback"):
        sub = parsers.add_parser(action, allow_abbrev=False)
        sub.add_argument("--target", required=action == "apply")
        sub.add_argument("--sha256", dest="checksum")
        sub.add_argument("--yes", action="store_true")
    try:
        result = run(ROOT, **vars(parser.parse_args()))
    except UpdateError as error:
        print(json.dumps(dict(ok=False, error=str(error))))
        return 1
    except (OSError, ValueError, KeyError, TypeError, AttributeError, zipfile.BadZipFile) as error:
        print(json.dumps(dict(ok=False, kind=type(error).__name__,
                              error="Check network, package integrity, directory conflicts and backups.")))
        return 1
    print(json.dumps(dict(ok=True, **result)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
