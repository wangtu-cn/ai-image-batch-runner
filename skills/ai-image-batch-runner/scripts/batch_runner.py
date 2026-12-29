"""Shared execution and recovery for TSV generation and reference edits."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from contextlib import ExitStack
from dataclasses import dataclass
from itertools import islice
import json
from pathlib import Path
import sys
import time
import urllib.request
import uuid

import async_jobs
import gemini_image
from batch_preview import add_preview, plan_id, preview, validate_preview
from batch_progress import ProgressPage
from batch_state import (PRIVATE_DIR, check_path, comparable, digest, journal_path, load_state,
                         locked, new_state, safe_path, write_atomic, write_json)
from image_delivery import XINGTU_BASES, add_response_format, request_image, response_fields
from image_validation import validate_image_bytes
from provider_config import XINGTU_BASE_URL, default_env_file, die, gemini_credentials, provider_credentials, redact
from runner_info import VERSION, diagnose
from batch_timing import Timing, dominant_stage, transfer_hint
from reference_upload import MAX_REFERENCE, ReferenceCache


@dataclass
class Item:
    prompt: Path
    reference: Path | None
    output: Path
    index: int = 0
    timing: Timing | None = None
    reference_digest: str = ""
    reference_size: int = 0
    signature: str = ""
    state: dict | None = None
    action: str = "submit"
    reason: str = ""
    replace_digest: str | None = None

    def result(self):
        row = dict(prompt=str(self.prompt), output=str(self.output), ok=False, stage="preflight",
                   elapsed_seconds=None, error="")
        if self.reference:
            row["reference_image"] = str(self.reference)
        return row


def parse_args(edit, argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--prompt-dir", type=Path)
    if edit:
        parser.add_argument("--reuse-references", action="store_true",
                            help="Allow temporary Xingtu uploads for identical references in this async batch")
        parser.add_argument("--image-dir", type=Path)
        parser.add_argument("--image-field", choices=("image", "image[]"))
    parser.add_argument("--env-file", type=Path)
    parser.add_argument("--model", default="gpt-image-2.6-sunburst", help="Default Sunburst or gemini-nano-banana-3 for Xingtu Gemini")
    parser.add_argument("--size", help="Pixel size for GPT images or 1K / 2K / 4K / 8K for Nano Banana 3")
    parser.add_argument("--aspect-ratio", choices=gemini_image.RATIOS, help="Nano Banana 3 only (default 1:1)")
    parser.add_argument("--quality")
    parser.add_argument("--output-format")
    add_response_format(parser)
    parser.add_argument("--concurrency", type=int, default=2)
    parser.add_argument("--timeout", type=int, default=600)
    parser.add_argument("--results")
    parser.add_argument("--progress-page", action="store_true",
                        help="Publish validated images as they finish on a local HTML page")
    parser.add_argument("--async", dest="asynchronous", action="store_true",
                        help="Use recoverable Xingtu jobs with URL delivery")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--resume", action="store_true", help="Recover only, never submit a POST")
    group.add_argument("--submit-pending", action="store_true",
                       help="Billable: submit only matching jobs previously recorded as planned")
    group.add_argument("--force", action="store_true", help="Replace verified outputs with new paid requests")
    group.add_argument("--skip-existing", action="store_true", help="Skip valid matching images")
    add_preview(parser)
    args = parser.parse_args(argv)
    validate_preview(parser, args)
    if not 1 <= args.concurrency <= 8 or args.timeout < 1:
        parser.error("Concurrency must be 1-8, timeout must be positive")
    args.gemini = args.model.strip().lower().removeprefix("models/") == gemini_image.MODEL
    if args.gemini:
        args.model = gemini_image.MODEL
        gemini_image.configure(parser, args)
    else:
        if args.aspect_ratio:
            parser.error("--aspect-ratio requires " + gemini_image.MODEL)
        if args.size is None:
            args.size = "2048x3072" if edit else "1024x1536"
        if args.quality is None:
            args.quality = "high" if edit else "low"
        if edit and args.image_field is None:
            args.image_field = "image"
        args.output_format = normalize("png" if args.output_format is None else args.output_format)
    args.manifest = args.manifest.resolve()
    args.out_dir = args.out_dir.resolve()
    args.env_file = (args.env_file or default_env_file(args.gemini)).expanduser()
    args.edit = edit
    if edit and args.reuse_references and (not args.asynchronous or not args.model.startswith("gpt-image-")):
        parser.error("--reuse-references requires Xingtu --async and a gpt-image- model")
    return args


def normalize(fmt):
    fmt = fmt.lower().strip()
    if fmt == "jpg":
        return "jpeg"
    if fmt not in ("png", "jpeg", "webp"):
        raise RuntimeError("Expected png, jpeg, jpg or webp")
    return fmt


def plan(args):
    root = args.out_dir
    default_report = "pending-results.json" if args.submit_pending else "batch-results.json"
    report = safe_path(root, args.results or default_report)
    if report.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
        raise RuntimeError("Results path cannot replace an image")
    configs = {args.env_file.resolve(), default_env_file().resolve(), default_env_file(True).resolve()}

    def is_config(path):
        return path in configs or (path.is_file() and any(c.is_file() and c.samefile(path) for c in configs))

    if is_config(args.manifest):
        raise RuntimeError("Private configuration cannot be a manifest")
    inputs = {args.manifest}
    items = []
    for number, line in enumerate(args.manifest.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = [s.strip() for s in line.split("\t")]
        if len(parts) != (3 if args.edit else 2) or not all(parts):
            raise RuntimeError(f"Invalid manifest row {number}")
        output = safe_path(root, parts[-1])
        if args.gemini and output.suffix.lower() not in (".jpg", ".jpeg"):
            raise RuntimeError(f"Nano Banana 3 requires a .jpg or .jpeg manifest output at row {number}")
        if normalize(output.suffix[1:]) != args.output_format:
            raise RuntimeError(f"Output extension mismatch at row {number}")
        prompt = ((args.prompt_dir or args.manifest.parent) / parts[0]).resolve()
        inputs.add(prompt)
        ref = None
        if args.edit:
            ref = ((args.image_dir or args.manifest.parent) / parts[1]).resolve()
            inputs.add(ref)
        items.append(Item(prompt, ref, output, index=len(items) + 1))
    if not items:
        raise RuntimeError("Empty manifest")
    if (any(is_config(path) for path in inputs)
            or any(is_config(i.output) or is_config(journal_path(i.output)) for i in items)):
        raise RuntimeError("Private configuration cannot be batch input")
    inputs.update(configs)
    # Compare case-insensitively, including file vs directory conflicts.
    paths = sorted(comparable(p) for p in [report, *inputs, *(i.output for i in items)])
    for first, second in zip(paths, paths[1:]):
        if second[:len(first)] == first:
            raise RuntimeError("Duplicate or conflicting batch input, output or results path")
    return items, report


def content(item, args, endpoint, fields):
    prompt = item.prompt.read_text(encoding="utf-8").strip()
    if not prompt:
        raise RuntimeError(f"Empty prompt: {item.prompt}")
    image = b""
    if item.reference:
        image = item.reference.read_bytes()
        validate_image_bytes(image, normalize(item.reference.suffix[1:]))
    if args.gemini:
        mime = "image/" + normalize(item.reference.suffix[1:]) if item.reference else None
        payload = gemini_image.payload(prompt, args.size, args.aspect_ratio, image, mime)
    else:
        payload = dict(model=args.model, size=args.size, quality=args.quality, output_format=args.output_format,
                       prompt=prompt, n=1, **fields)
    fingerprint = digest(image)
    if image:
        item.reference_digest = fingerprint
    identity = [endpoint, payload, getattr(args, "image_field", None), fingerprint]
    signature = digest(json.dumps(identity, sort_keys=True).encode())
    return signature, payload, image


def prepare(item, args, endpoint, fields):
    item.signature, _, image = content(item, args, endpoint, fields)
    if image and args.reuse_references:
        item.reference_size = len(image)
    old = item.state = load_state(journal_path(item.output))
    exists = item.output.exists()
    if old and old["mode"] != ("async" if args.asynchronous else "sync"):
        raise RuntimeError("Mode changed. Use the original submission mode to reconcile this output.")
    if args.submit_pending:
        if not old and exists:
            # Valid legacy files can be mixed with a new plan, but are never pending.
            validate_image_bytes(item.output.read_bytes(), args.output_format)
            item.action = "excluded"
            return
        if not old or old["signature"] != item.signature:
            raise RuntimeError(f"No matching original plan for {item.output.name}")
        if old["phase"] != "planned":
            item.action = "excluded"
            return
        if exists:
            raise RuntimeError(f"Planned output now exists: {item.output.name}")
    if old:
        if old["signature"] != item.signature and not (args.force and old["phase"] == "complete" and exists):
            raise RuntimeError(f"Inputs or mode changed for {item.output.name}. Verify the original task.")
        if old["phase"] == "planned":
            if exists and not args.force:
                raise RuntimeError(f"Unverified file appeared after planning: {item.output.name}")
            if args.resume:
                item.action = "pending"
                return
        elif not args.resume and (old["phase"] != "complete" or not exists):
            raise RuntimeError(f"Unresolved task for {item.output.name}. Use --resume, never resubmit.")
    if exists:
        if not args.force and not args.skip_existing and not args.resume:
            raise RuntimeError(f"Output exists: {item.output.name}. Use --skip-existing or --resume.")
        data = item.output.read_bytes()
        checksum = digest(data)
        if args.force:
            item.replace_digest = checksum
            return
        if old and old["phase"] != "planned" and old.get("sha256") != checksum:
            if (args.resume and old["phase"] != "complete" and old["mode"] == "async"
                    and old.get("previous_sha256") == checksum):
                item.action = "recover"
                item.replace_digest = checksum
                return
            raise RuntimeError(f"Existing file differs from task record: {item.output.name}")
        validate_image_bytes(data, args.output_format)
        item.action = "skip"
    elif args.resume:
        item.action = "recover" if old and old["mode"] == "async" else "verify"


def build_request(endpoint, key, payload, image, item, args):
    if item.reference and not args.gemini and "image_refs" not in payload:
        boundary = "codex-image-edit-" + uuid.uuid4().hex
        mime = "image/" + normalize(item.reference.suffix[1:])
        chunks = [f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode()
                  for name, value in payload.items()]
        chunks.extend([f'--{boundary}\r\nContent-Disposition: form-data; name="{args.image_field}"; '
                       f'filename="reference{item.reference.suffix}"\r\nContent-Type: {mime}\r\n\r\n'.encode(),
                       image, f"\r\n--{boundary}--\r\n".encode()])
        body = b"".join(chunks)
        mime = "multipart/form-data; boundary=" + boundary
    else:
        body = json.dumps(payload, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8").encode()
        mime = "application/json"
    req = urllib.request.Request(endpoint, data=body, headers={"Content-Type": mime}, method="POST")
    if args.gemini:
        req.add_unredirected_header("x-goog-api-key", key)
    else:
        req.add_unredirected_header("Authorization", "Bearer " + key)
    return req


def process(item, args, base, key, endpoint, fields, references=None):
    result = item.result()
    item.timing = timing = Timing(item.index, result)
    if item.action in ("recover", "skip", "verify"):
        timing.recover(item.state)
    state = item.state
    path = journal_path(item.output)

    def persist():
        if item.action in ("submit", "recover"):
            timing.checkpoint(state)
        try:
            check_path(args.out_dir, path)
            write_json(path, state)
        except OSError as exc:
            result["journal_error"] = True
            raise RuntimeError("Cannot save task record. Check storage and reconcile the original job.") from exc
        except RuntimeError:
            result["journal_error"] = True
            raise

    try:
        check_path(args.out_dir, item.output)
        if item.action == "blocked":
            raise RuntimeError(item.reason)
        if item.action == "pending":
            result.update(stage="not_started", not_submitted=True, error="Planned only. No submission recorded.")
            return result
        if item.action == "skip":
            if state and state["phase"] == "saving":
                state["phase"] = "complete"
                persist()
            result.update(ok=True, skipped=True, stage="skipped")
            return result
        if item.action == "verify":
            result["stage"] = "verify"
            raise RuntimeError("No recoverable async record. Verify the original submission before creating a new order.")
        request = None
        if item.action == "submit":
            signature, payload, image = content(item, args, endpoint, fields)
            if signature != item.signature:
                raise RuntimeError("Input changed after preflight")
            if image:
                result["reference_bytes"] = len(image)
            if references is not None:
                mime = "image/" + normalize(item.reference.suffix[1:])
                handle = references.get(item.reference_digest, image, mime, result, timing.progress)
                payload["image_refs"] = [handle]
            request = build_request(endpoint, key, payload, image, item, args)
            result["request_bytes"] = len(request.data)
            if references is not None and len(request.data) > 1024 * 1024:
                raise RuntimeError("Reference edit JSON exceeds 1 MiB. Edit not submitted.")
            state["order_started_at"] = timing.wall_start
            state["phase"] = "submitted_or_unknown"
            if item.replace_digest:
                state["previous_sha256"] = item.replace_digest
            persist()  # Includes the order UUID before the only billable call.
            result.pop("not_submitted", None)
            if hasattr(args, "direct_start"):
                result["submit_start_seconds"] = round(time.monotonic() - args.direct_start, 4)
            timing.progress("sending edit with image" if image and references is None else "submitting job")
        if args.asynchronous:
            data = async_jobs.fetch_image(base, key, request, args.timeout, args.output_format,
                                          result, state, persist, timing.progress)
        else:
            data = request_image(request, args.timeout, args.output_format, result, timing.progress,
                                 gemini=args.gemini)
        timing.progress("saving")
        result.update(stage="save", image_bytes=len(data))
        save_start = time.monotonic()
        check_path(args.out_dir, item.output)
        state.update(phase="saving", sha256=digest(data))
        persist()
        if item.replace_digest and digest(item.output.read_bytes()) != item.replace_digest:
            raise RuntimeError("Existing output changed during execution. Preserved both task and local file.")
        write_atomic(item.output, data, force=bool(item.replace_digest))
        state["phase"] = "complete"
        result["save_seconds"] = round(time.monotonic() - save_start, 3)
        persist()
        result.update(ok=True, stage="complete", dominant_stage=dominant_stage(result),
                      possible_slow_transfers=list(transfer_hint(result)))
    except Exception as exc:
        result["error"] = redact(exc, key)
        if (state and not result.get("journal_error") and item.action in ("submit", "recover")
                and state["phase"] != "planned" and result["stage"] in ("api", "poll", "lookup", "response", "download")):
            try:
                persist()
            except RuntimeError as journal_error:
                result["error"] += " " + redact(journal_error, key)
    finally:
        result["elapsed_seconds"] = round(time.monotonic() - timing.started, 3)
    return result


def schedule(items, concurrency, worker):
    remaining = iter(items)
    stop_reason = ""
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        active = {pool.submit(worker, item): item for item in islice(remaining, concurrency)}
        while active:
            done, _ = wait(active, timeout=5, return_when=FIRST_COMPLETED)
            rows = []
            for future in done:
                active.pop(future)
                rows.append(future.result())
            for item in active.values():
                if item.timing:
                    item.timing.heartbeat()
            if any(row.get("journal_error") for row in rows):
                stop_reason = "Stopped after a task record write failed."
            elif any(row.get("http_status") in (401, 403) for row in rows):
                stop_reason = "Stopped after an API authentication or permission error."
            yield from rows
            if not stop_reason:
                for item in islice(remaining, len(done)):
                    active[pool.submit(worker, item)] = item
    for item in remaining:
        row = item.result()
        row.update(stage="not_started", not_submitted=item.action == "submit",
                   error=stop_reason)
        yield row


def execute(args, *, inspect_plan=None, on_planned=None, connect=None, started_at=None, check_connection=None):
    started = time.monotonic() if started_at is None else started_at
    if not args.preview and on_planned is None and any(
            (base / ".commerce-shot").exists() for base in (args.manifest.parent, args.out_dir.parent)):
        raise RuntimeError("套图项目请用 commerce_run.py 在原工作区审核、提交或恢复。")
    items, report = plan(args)
    credentials = gemini_credentials if args.gemini else provider_credentials
    if args.preview:
        base, key = args.preview_base_url, None
    elif connect is not None:
        # The device flow is pinned to Xingtu. Validate and lock the plan before browser consent.
        base, key = XINGTU_BASE_URL, None
    elif args.gemini and args.resume:
        # A synchronous Gemini receipt can only be checked against local files.
        base, key = XINGTU_BASE_URL, None
    else:
        base, key = credentials(args.env_file)
    base = base.rstrip("/")
    if args.gemini:
        if base != XINGTU_BASE_URL:
            raise RuntimeError("Nano Banana 3 requires the official Xingtu www endpoint")
        endpoint, fields = gemini_image.ENDPOINT, {}
    else:
        fields = response_fields(base, args.response_format)
        endpoint = base + ("/images/edits" if args.edit else "/images/generations")
    if args.asynchronous:
        if base.lower() not in XINGTU_BASES or fields.get("response_format") != "url":
            raise RuntimeError("--async requires Xingtu and auto or url delivery")
        endpoint += "/async"
    results = []
    with ExitStack() as stack:
        # Lock the report directory and every output folder, including nested paths.
        for folder in sorted({args.out_dir, report.parent, *(i.output.parent for i in items)}, key=comparable):
            check_path(args.out_dir, folder)
            if not args.preview:
                stack.enter_context(locked(folder / PRIVATE_DIR))
        for item in items:
            try:
                prepare(item, args, endpoint, fields)
            except (OSError, ValueError, RuntimeError) as error:
                if not args.resume:
                    raise
                item.action = "blocked"
                item.reason = str(error)
        # A catalog can bind its product index and limits to the exact inputs
        # read above. Do this under the output locks, before login or uploads.
        extra = inspect_plan(items) if inspect_plan else {}
        counts = Counter(i.reference_digest for i in items
                         if i.reference_digest and args.reuse_references and i.action == "submit")
        shared = {k for k, n in counts.items() if n > 1}
        if any(i.reference_digest in shared and i.reference_size > MAX_REFERENCE for i in items):
            raise RuntimeError("Repeated reference exceeds 8 MiB. Remove --reuse-references for multipart.")
        if connect is not None:
            uploads = len(shared) + sum(bool(i.reference) and i.reference_digest not in shared
                                        for i in items if i.action == "submit")
        if args.preview:
            data = preview(args, base, items, report, shared)
            data.update(extra)
            if "catalog" in extra:
                data["message"] += extra["catalog"]["message"]
            if connect is not None:
                # Quick previews use disposable input paths and cannot be executed by plan ID.
                data.pop("plan_id")
                data["reference_transfers"] = uploads
                if uploads:
                    data["message"] += f"正式执行时原图传输 {uploads} 次。"
                if check_connection is not None:
                    source = check_connection(args.model, args.env_file)
                    data.update(credential_source=source, has_local_credential=bool(source), online_verified=False)
                    data["message"] += ("已找到本机生图凭据，未联网验证有效性。" if source else "本机未找到符合条件的生图凭据。")
                for row in data["items"]:
                    row.pop("signature")
            print(json.dumps(data, ensure_ascii=getattr(sys.stdout, "encoding", None) != "utf-8", indent=2))
            return 0
        if args.expect_plan and args.expect_plan != plan_id(args, items, report):
            raise RuntimeError("Plan changed. Run --preview again before authorizing any submissions.")
        if args.submit_pending:
            items = [item for item in items if item.action != "excluded"]
            if not items:
                raise RuntimeError("No planned items to submit. No new requests sent.")
        if connect is not None:
            validated = time.monotonic()
            args.direct_start = started
            pending = sum(i.action == "submit" for i in items)
            if pending:
                note = f"，原片传输 {uploads} 次" if uploads else ""
                print(f"准备生成 {pending} 张 · {args.model} · {args.size} · {args.quality or args.aspect_ratio}{note}，按星途账户计费。", flush=True)
            if pending or any(i.action == "recover" for i in items):
                key = connect(args.model, args.env_file, login=bool(pending))
                if not key:
                    raise RuntimeError("恢复需要原订单的生图凭据，未重新授权或提交。")
            connected = time.monotonic()
        references = ReferenceCache(base, key, args.timeout) if shared else None
        for item in items:
            if item.action != "submit":
                continue
            # Keep a completed receipt until its replacement actually starts.
            previous = item.state
            if not item.replace_digest:
                # Consent may have waited for a browser. Never replace a receipt
                # or bill again if a different writer restored a task meanwhile.
                check_path(args.out_dir, item.output)
                check_path(args.out_dir, journal_path(item.output))
                if item.output.exists() or load_state(journal_path(item.output)) != previous:
                    raise RuntimeError("Output or task changed while connecting. Check the original order.")
            item.state = new_state(item.signature, "async" if args.asynchronous else "sync")
            if previous is None and not item.replace_digest:
                write_json(journal_path(item.output), item.state)

        if on_planned is not None:
            on_planned(items)  # Durable parent handoff before a worker can send a POST.

        page = ProgressPage(args.out_dir, items) if args.progress_page else None

        def worker(item):
            row = process(item, args, base, key, endpoint, fields,
                          references if item.reference_digest in shared else None)
            if row["ok"] and row["stage"] == "complete":
                row["ready_seconds"] = round(time.monotonic() - started, 3)
            return row

        for row in schedule(items, args.concurrency, worker):
            results.append(row)
            name = Path(row["output"]).name
            print(f"[{row['stage']}] {name} {row['error']}", file=sys.stderr, flush=True)
            if page:
                page.update(row)
        failures = sum(not row["ok"] for row in results)
        summary = dict(version=VERSION, manifest=str(args.manifest), out_dir=str(args.out_dir),
                       model=args.model, size=args.size, quality=args.quality, output_format=args.output_format,
                       response_format=fields.get("response_format", "omit"), count=len(results),
                       asynchronous=args.asynchronous, resume=args.resume, pending_only=args.submit_pending,
                       failures=failures,
                       wall_seconds=round(time.monotonic() - started, 3), diagnostics=diagnose(results),
                       results=sorted(results, key=lambda r: r["output"]))
        if connect is not None:
            summary.update(preflight_seconds=round(validated - started, 4),
                           connection_seconds=round(connected - validated, 4))
            first = [r["submit_start_seconds"] for r in results if "submit_start_seconds" in r]
            if first:
                summary["first_submit_seconds"] = min(first)
            if any(r.get("http_status") in (401, 403) for r in results):
                print("请在星途网页核对生图授权或额度，未自动重投。https://www.xingtudeep.cloud/keys", file=sys.stderr)
            elif any(r.get("http_status") == 429 and not r["ok"] for r in results):
                print("星途返回 429，可能遇到限流或设备额度已用完。请先核对原任务和额度，未自动重投。"
                      "https://www.xingtudeep.cloud/keys", file=sys.stderr)
        ready = [r["ready_seconds"] for r in results if "ready_seconds" in r]
        if ready:
            summary["first_ready_seconds"] = min(ready)
        if page:
            if page.failed:
                summary["progress_page_error"] = True
            else:
                summary["progress_page"] = str(page.path)
        if args.gemini:
            summary.update(aspect_ratio=args.aspect_ratio, protocol="generateContent")
        check_path(args.out_dir, report)
        summary.update(extra)
        write_json(report, summary)
        print(report)
    return 1 if failures else 0


def run(*, edit):
    try:
        raise SystemExit(execute(parse_args(edit)))
    except (OSError, RuntimeError, ValueError) as error:
        die(str(error))
