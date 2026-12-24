"""Xingtu async protocol. Only the initial submission can issue a POST."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

from image_delivery import download_image

JOB_ID = re.compile(r"imgjob_[0-9a-f]{32}")
STATUSES = ("queued", "running", "succeeded", "failed", "unknown", "expired")


def read_job(req, timeout, result):
    try:
        with urllib.request.urlopen(req, timeout=timeout) as response:
            body = response.read()
            result["api_response_bytes"] = result.get("api_response_bytes", 0) + len(body)
            result["http_status"] = getattr(response, "status", None)
            job = json.loads(body)
    except urllib.error.HTTPError as error:
        error.close()
        result["http_status"] = error.code
        raise RuntimeError(f"Job API HTTP {error.code}. Verify original job and billing, do not resubmit.") from None
    except Exception:
        raise RuntimeError("Job API response interrupted or invalid. Use --resume to check the original job.") from None
    if (not isinstance(job, dict) or not isinstance(job.get("id"), str)
            or not JOB_ID.fullmatch(job["id"]) or job.get("status") not in STATUSES):
        raise RuntimeError("Invalid job receipt. Check original job with --resume.")
    return job


def fetch_image(base, key, submission, timeout, fmt, result, state, persist, progress):
    """Resume with a trusted URL derived locally, never a response-provided status URL."""
    started = time.monotonic()
    deadline = started + timeout
    poll_start = None
    result.update(stage="api", download_attempts=0, polls=0)
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise RuntimeError("Job wait timed out. Continue with --resume.")
            if submission is not None:
                phase = "submit"
                req = submission
                req.add_unredirected_header("Idempotency-Key", state["order"])
                submission = None
            else:
                phase = "poll" if state.get("job_id") else "lookup"
                if phase == "lookup":
                    progress("looking up original order")
                elif poll_start is None:
                    progress("checking original job")
                    poll_start = time.monotonic()
                result["stage"] = phase
                req = urllib.request.Request(base + "/images/jobs/" + state.get("job_id", "lookup"))
                req.add_unredirected_header("Authorization", "Bearer " + key)
                if not state.get("job_id"):
                    req.add_unredirected_header("Idempotency-Key", state["order"])
                result["polls"] += 1
            sent = time.monotonic()
            try:
                job = read_job(req, remaining, result)
            finally:
                duration = round(time.monotonic() - sent, 3)
                if phase == "lookup":
                    result["lookup_seconds"] = duration
                elif phase == "submit":
                    result["submit_attempt_seconds"] = duration
            if phase == "submit":
                result["submit_seconds"] = result.pop("submit_attempt_seconds")
            if poll_start is not None:
                result["poll_seconds"] = round(time.monotonic() - poll_start, 3)
            if state.get("job_id", job["id"]) != job["id"]:
                raise RuntimeError("Job ID mismatch. Stopped before download.")
            status = job["status"]
            receipt = {"job_id": job["id"], "job_status": status}
            if job.get("charge_state") in ("not_charged", "charged_or_possible"):
                receipt["charge_state"] = job["charge_state"]
            if re.fullmatch(r"igw_[0-9a-f]{32}", str(job.get("request_id"))):
                receipt["gateway_request_id"] = job["request_id"]
            result.update(receipt)
            if any(state.get(k) != v for k, v in receipt.items()):
                state.update(receipt)
                persist()
            if phase == "submit":
                progress("accepted")
            progress(status)
            if status == "succeeded":
                break
            if status not in ("queued", "running"):
                error = job.get("error")
                if isinstance(error, dict) and error.get("status") in (401, 403):
                    result["http_status"] = error["status"]
                raise RuntimeError(f"Job {status}. Verify original job and billing before any new order.")
            if poll_start is None:
                poll_start = time.monotonic()
            time.sleep(min(2, max(0, deadline - time.monotonic())))
    finally:
        if poll_start is not None:
            result["poll_seconds"] = round(time.monotonic() - poll_start, 3)
        result["api_seconds"] = round(time.monotonic() - started, 3)

    result["stage"] = "response"
    timing = job.get("server_timing")
    if isinstance(timing, dict):
        for name in ("upstream_ms", "process_ms"):
            value = timing.get(name)
            if type(value) in (float, int) and 0 <= value < 1e10:
                result[name] = value
    data = job.get("data")
    if not isinstance(data, list) or not data or not isinstance(data[0], dict) or not isinstance(data[0].get("url"), str):
        raise RuntimeError("Missing job image. Check original job with --resume.")
    result.update(delivery="url", stage="download")
    persist()
    progress("downloading")
    started = time.monotonic()
    try:
        return download_image(data[0]["url"], fmt, result)
    finally:
        result["download_seconds"] = round(time.monotonic() - started, 3)
