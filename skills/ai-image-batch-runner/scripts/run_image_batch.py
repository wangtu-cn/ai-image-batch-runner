#!/usr/bin/env python3
from __future__ import annotations

import argparse
import base64
import concurrent.futures
import ipaddress
import json
import os
from pathlib import Path
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

from provider_config import default_env_file, die, provider_credentials, redact


def endpoint_from_base(base_url: str) -> str:
    return base_url.rstrip("/") + "/images/generations"


def normalize_format(raw: str) -> str:
    value = raw.lower().strip()
    if value == "jpg":
        value = "jpeg"
    if value not in {"png", "jpeg", "webp"}:
        die("--output-format must be png, jpeg, or webp")
    return value


def validate_extension(path: Path, output_format: str) -> None:
    allowed = {
        "png": {".png"},
        "jpeg": {".jpg", ".jpeg"},
        "webp": {".webp"},
    }
    if path.suffix.lower() not in allowed[output_format]:
        die(f"Output extension does not match --output-format={output_format}: {path}")


def read_manifest(path: Path, prompt_dir: Path | None) -> list[tuple[Path, Path]]:
    rows: list[tuple[Path, Path]] = []
    base = prompt_dir or path.parent
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        parts = stripped.split("\t")
        if len(parts) != 2:
            die(f"Invalid manifest row {line_no}: expected prompt<TAB>output")
        prompt_name, out_name = parts
        rows.append((base / prompt_name, Path(out_name)))
    if not rows:
        die(f"Manifest has no rows: {path}")
    return rows


def ensure_safe_download_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme.lower() != "https":
        raise RuntimeError("image URL response must use https")
    if not parsed.hostname:
        raise RuntimeError("image URL response did not include a hostname")
    host = parsed.hostname.lower()
    if host in {"localhost"} or host.endswith(".localhost") or host.endswith(".local"):
        raise RuntimeError("image URL response points to a local hostname")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return url
    if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
        raise RuntimeError("image URL response points to a non-public IP address")
    return url


def decode_image_item(item: dict) -> bytes:
    if item.get("b64_json"):
        return base64.b64decode(item["b64_json"])
    if item.get("url"):
        with urllib.request.urlopen(ensure_safe_download_url(item["url"]), timeout=180) as response:
            return response.read()
    raise RuntimeError("image response did not contain b64_json or url")


def validate_image_bytes(data: bytes, output_format: str) -> None:
    signatures = {
        "png": lambda raw: raw.startswith(b"\x89PNG\r\n\x1a\n"),
        "jpeg": lambda raw: raw.startswith(b"\xff\xd8"),
        "webp": lambda raw: raw.startswith(b"RIFF") and len(raw) >= 12 and raw[8:12] == b"WEBP",
    }
    if not signatures[output_format](data):
        raise RuntimeError(f"response bytes do not look like a {output_format} image")


def safe_output_path(out_dir: Path, raw_name: Path) -> Path:
    if raw_name.is_absolute():
        die(f"Manifest output path must be relative: {raw_name}")
    if any(part in {"", ".", ".."} for part in raw_name.parts):
        die(f"Manifest output path cannot contain empty, '.', or '..' parts: {raw_name}")
    out_root = out_dir.resolve()
    candidate = (out_root / raw_name).resolve()
    try:
        candidate.relative_to(out_root)
    except ValueError:
        die(f"Manifest output path escapes output directory: {raw_name}")
    return candidate


def assert_no_symlink_path(out_file: Path, out_dir: Path) -> None:
    out_root = out_dir.resolve()
    current = out_root
    for part in out_file.relative_to(out_root).parts:
        current = current / part
        if current.exists() and current.is_symlink():
            raise RuntimeError(f"refusing to write through symlink: {current}")


def preflight_rows(rows: list[tuple[Path, Path]], out_dir: Path, output_format: str) -> list[tuple[Path, Path]]:
    resolved: list[tuple[Path, Path]] = []
    seen: dict[Path, Path] = {}
    for prompt_file, raw_out in rows:
        out_file = safe_output_path(out_dir, raw_out)
        validate_extension(out_file, output_format)
        if out_file in seen:
            die(f"Duplicate manifest output path: {raw_out} also used by {seen[out_file]}")
        seen[out_file] = raw_out
        resolved.append((prompt_file.resolve(), out_file))
    return resolved


def write_atomic(path: Path, data: bytes, *, force: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}-{time.time_ns()}")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(tmp, flags, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        if force:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
            tmp.unlink()
    finally:
        if tmp.exists():
            tmp.unlink()


def generate_one(
    prompt_file: Path,
    out_file: Path,
    *,
    out_dir: Path,
    endpoint: str,
    api_key: str,
    model: str,
    size: str,
    quality: str,
    output_format: str,
    timeout: int,
    force: bool,
    skip_existing: bool,
) -> dict[str, object]:
    started = time.time()
    result: dict[str, object] = {
        "prompt": str(prompt_file),
        "output": str(out_file),
        "ok": False,
        "elapsed_seconds": None,
        "error": "",
    }
    try:
        validate_extension(out_file, output_format)
        if not prompt_file.exists():
            raise RuntimeError(f"prompt not found: {prompt_file}")
        assert_no_symlink_path(out_file, out_dir)
        if out_file.exists() and skip_existing:
            if out_file.is_symlink():
                raise RuntimeError(f"refusing to skip symlink output: {out_file}")
            result["ok"] = True
            result["skipped"] = True
            result["elapsed_seconds"] = 0
            return result
        if out_file.exists() and out_file.is_symlink():
            raise RuntimeError(f"refusing to overwrite symlink output: {out_file}")
        if out_file.exists() and not force:
            raise RuntimeError(f"output exists: {out_file} (use --force or --skip-existing)")
        prompt = prompt_file.read_text(encoding="utf-8").strip()
        if not prompt:
            raise RuntimeError(f"prompt is empty: {prompt_file}")

        payload = {
            "model": model,
            "prompt": prompt,
            "n": 1,
            "size": size,
            "quality": quality,
            "output_format": output_format,
        }
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
            },
            method="POST",
        )
        request.add_unredirected_header("Authorization", f"Bearer {api_key}")
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read().decode("utf-8")
        parsed = json.loads(body)
        data = parsed.get("data")
        if not isinstance(data, list) or not data:
            raise RuntimeError("response JSON did not include data[0]")
        image_bytes = decode_image_item(data[0])
        validate_image_bytes(image_bytes, output_format)
        write_atomic(out_file, image_bytes, force=force)
        result["ok"] = True
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        result["error"] = f"HTTP {exc.code}: {redact(body, api_key)[-1000:]}"
    except Exception as exc:  # noqa: BLE001 - CLI should report item-level failures.
        result["error"] = redact(exc, api_key)
    finally:
        result["elapsed_seconds"] = round(time.time() - started, 2)
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an OpenAI-compatible image generation batch from a manifest.")
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--prompt-dir", default="")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--env-file", default=str(default_env_file()))
    parser.add_argument("--model", default="gpt-image-2.6-sunburst")
    parser.add_argument("--size", default="1024x1536")
    parser.add_argument("--quality", default="low")
    parser.add_argument("--output-format", default="png")
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--force", action="store_true")
    parser.add_argument("--skip-existing", action="store_true")
    parser.add_argument("--results", default="")
    args = parser.parse_args()

    base_url, api_key = provider_credentials(Path(args.env_file).expanduser())
    if args.concurrency < 1:
        die("--concurrency must be at least 1")
    if args.concurrency > 8:
        die("--concurrency must be 8 or lower")
    if args.force and args.skip_existing:
        die("--force and --skip-existing are mutually exclusive")

    manifest_path = Path(args.manifest).resolve()
    prompt_dir = Path(args.prompt_dir).resolve() if args.prompt_dir else None
    out_dir = Path(args.out_dir).resolve()
    output_format = normalize_format(args.output_format)
    rows = read_manifest(manifest_path, prompt_dir)
    resolved_rows = preflight_rows(rows, out_dir, output_format)
    endpoint = endpoint_from_base(base_url)

    print(f"Generating {len(resolved_rows)} images with concurrency={args.concurrency}", file=sys.stderr)
    results: list[dict[str, object]] = []
    failures = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        future_map = {
            pool.submit(
                generate_one,
                prompt_file.resolve(),
                out_name,
                out_dir=out_dir,
                endpoint=endpoint,
                api_key=api_key,
                model=args.model,
                size=args.size,
                quality=args.quality,
                output_format=output_format,
                timeout=args.timeout,
                force=args.force,
                skip_existing=args.skip_existing,
            ): out_name
            for prompt_file, out_name in resolved_rows
        }
        for future in concurrent.futures.as_completed(future_map):
            item = future.result()
            results.append(item)
            name = Path(str(item["output"])).name
            if item["ok"]:
                suffix = "skipped" if item.get("skipped") else "ok"
                print(f"[{suffix}] {name}", file=sys.stderr)
            else:
                failures += 1
                print(f"[fail] {name}: {redact(str(item['error']))}", file=sys.stderr)

    summary = {
        "manifest": str(manifest_path),
        "out_dir": str(out_dir),
        "model": args.model,
        "size": args.size,
        "quality": args.quality,
        "output_format": output_format,
        "count": len(results),
        "failures": failures,
        "results": sorted(results, key=lambda row: str(row["output"])),
    }
    results_path = safe_output_path(out_dir, Path(args.results)) if args.results else out_dir / "batch-results.json"
    assert_no_symlink_path(results_path, out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_atomic(results_path, (json.dumps(summary, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), force=True)
    print(results_path)
    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    main()
