#!/usr/bin/env python3
from __future__ import annotations

import argparse
import getpass
import os
from pathlib import Path
import re
import shlex
import stat
import sys
import warnings


XINGTU_BASE_URL = "https://www.xingtudeep.cloud/v1"
XINGTU_KEY = "XINGTU_IMAGE_API_KEY"
CONFIG_KEYS = {XINGTU_KEY, "OPENAI_BASE_URL", "OPENAI_API_KEY"}
SECRET_PATTERNS = [
    re.compile(r"Bearer\s+[A-Za-z0-9._~+/=-]+", re.IGNORECASE),
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(
        r"(?i)(api[_-]?key|access[_-]?token|secret|password|authorization)\s*[:=]\s*['\"]?[^'\"\s,}]{8,}"
    ),
]


def die(message: str) -> None:
    print(f"Error: {message}", file=sys.stderr)
    raise SystemExit(1)


def default_env_file() -> Path:
    return Path.home() / ".config" / "ai-image-batch-runner.env"


def read_private_config(path: Path) -> dict[str, str]:
    try:
        file_info = path.lstat()
    except FileNotFoundError:
        return {}
    except OSError:
        die(f"Cannot inspect private config: {path}")
    if not stat.S_ISREG(file_info.st_mode):
        die(f"Private config must be a regular file, without symlinks: {path}")
    if os.name == "posix" and file_info.st_mode & 0o077:
        die(f"Private config must be accessible only to you: {path}")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError):
        die(f"Cannot read private config: {path}")

    settings: dict[str, str] = {}
    for number, line in enumerate(lines, start=1):
        assignment = line.strip()
        if not assignment or assignment.startswith("#"):
            continue
        name, separator, value = re.sub(r"^export\s+", "", assignment).partition("=")
        if not separator or name not in CONFIG_KEYS:
            die(f"Invalid private configuration assignment at {path}:{number}")
        try:
            parts = shlex.split(value)
        except ValueError:
            die(f"Invalid private configuration value at {path}:{number}")
        if len(parts) != 1 or not parts[0]:
            die(f"Expected one non-empty value at {path}:{number}")
        settings.setdefault(name, parts[0])
    return settings


def provider_credentials(path: Path) -> tuple[str, str]:
    xingtu_key = os.environ.get(XINGTU_KEY)
    if xingtu_key:
        return XINGTU_BASE_URL, xingtu_key

    settings = read_private_config(path)
    if settings.get(XINGTU_KEY):
        return XINGTU_BASE_URL, settings[XINGTU_KEY]

    for source in (os.environ, settings):
        base_url = source.get("OPENAI_BASE_URL")
        api_key = source.get("OPENAI_API_KEY")
        if base_url and api_key:
            return base_url, api_key
    die("No image API credentials configured. Run scripts/provider_config.py in your own terminal to set up Xingtu.")


def redact(text: object, api_key: str = "") -> str:
    value = str(text)
    if api_key:
        value = value.replace(api_key, "[REDACTED]")
    for pattern in SECRET_PATTERNS:
        value = pattern.sub("[REDACTED]", value)
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Set up a Xingtu image API key locally.")
    parser.add_argument("--check", action="store_true", help="Check the local Xingtu configuration without contacting the API.")
    args = parser.parse_args()
    path = default_env_file()

    if args.check:
        if not (os.environ.get(XINGTU_KEY) or read_private_config(path).get(XINGTU_KEY)):
            die("No Xingtu image key is configured. Run this script in your own terminal to set it up.")
        print("Xingtu image API credentials are configured locally.")
        return
    if path.exists() or path.is_symlink():
        die(f"Private config already exists at {path}. It was left intact.")
    if os.name != "posix":
        die(f"Set {XINGTU_KEY} in your user environment on this platform.")
    if not sys.stdin.isatty():
        die("Open your own terminal and run this script there so the key can be entered without echo.")

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            api_key = getpass.getpass("Xingtu image API key (hidden): ").strip()
    except (EOFError, KeyboardInterrupt, getpass.GetPassWarning):
        die("Key entry cancelled or hidden input unavailable.")
    if not re.fullmatch(r"[!-~]+", api_key):
        die("Enter a non-empty API key with no spaces.")

    try:
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as config:
            config.write(f"{XINGTU_KEY}={shlex.quote(api_key)}\n")
    except FileExistsError:
        die(f"Private config already exists at {path}. It was left intact.")
    except OSError:
        die(f"Could not save private config at {path}.")
    print(f"Xingtu image API key saved locally to {path}.")


if __name__ == "__main__":
    main()
