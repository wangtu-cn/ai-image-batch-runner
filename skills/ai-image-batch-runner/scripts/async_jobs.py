"""Xingtu async protocol. Only the initial submission can issue a POST."""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

from image_delivery import download_image, interruption_kind

JOB_ID = re.compile(r"imgjob_[0-9a-f]{32}")
STATUSES = ("queued", "running", "succeeded", "failed", "unknown", "expired")
POLL_RETRY_DELAYS = (1, 2)


class NoPollRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def open_poll(req, timeout):
    return urllib.request.build_opener(NoPollRedirect()).open(req, timeout=timeout)


class TransientPollError(RuntimeError):
    def __init__(self, reason):
        self.reason = reason
        super().__init__(f"Original job poll interrupted ({reason}). Continue with --resume.")


def read_job(req, timeout, result, *, poll=False):
    result.pop("http_status", None)  # A previous successful poll says nothing about this attempt.
    transport = open_poll if poll else urllib.request.urlopen
    try:
        with transport(req, timeout=timeout) as response:
            result["http_status"] = getattr(response, "status", None)
            body = response.read()
            result["api_response_bytes"] = result.get("api_response_bytes", 0) + len(body)
            job = json.loads(body)
    except urllib.error.HTTPError as error:
        error.close()
        result["http_status"] = error.code
        # Never override a server-directed wait with a shorter local backoff.
        if poll and error.code in (502, 503, 504) and not (error.headers or {}).get("Retry-After"):
            raise TransientPollError(f"http_{error.code}") from None
        raise RuntimeError(f"Job API HTTP {error.code}. Verify original job and billing, do not resubmit.") from None
    except Exception as exc:
        kind = interruption_kind(exc)
        if poll and kind in ("timeout", "connection", "incomplete_read"):
            raise TransientPollError(kind) from None
        raise RuntimeError("Job API response interrupted or invalid. Use --resume to check the original job.") from None
    if (not isinstance(job, dict) or not isinstance(job.get("id"), str)
            or not JOB_ID.fullmatch(job["id"]) or job.get("status") not in STATUSES):
        raise RuntimeError("Invalid job receipt. Check original job with --resume.")
    return job


def poll_job(base, key, job_id, deadline, result, progress):
    """The retry budget is per invocation and job, including nonconsecutive failures."""
    if not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id):
        raise RuntimeError("Invalid job ID. Verify the original order.")
    retry_reason = None
    while True:
        # Proxy handlers can mutate requests. Always rebuild a GET from the trusted job ID.
        req = urllib.request.Request(base + "/images/jobs/" + job_id)
        req.add_unredirected_header("Authorization", "Bearer " + key)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RuntimeError("Job wait timed out. Continue with --resume.")
        if retry_reason:
            result["poll_retries"] += 1
            result["poll_retry_reasons"].append(retry_reason)
        result["polls"] += 1
        try:
            return read_job(req, remaining, result, poll=True)
        except TransientPollError as error:
            used = result["poll_retries"]
            if used >= len(POLL_RETRY_DELAYS):
                raise
            delay = POLL_RETRY_DELAYS[used]
            if deadline - time.monotonic() <= delay:
                raise
            retry_reason = error.reason
            progress(f"retrying original job poll {used + 1}/{len(POLL_RETRY_DELAYS)} ({retry_reason})")
            start = time.monotonic()
            time.sleep(min(delay, max(0, deadline - start)))
            result["poll_retry_wait_seconds"] += round(time.monotonic() - start, 3)


def fetch_image(base, key, submission, timeout, fmt, result, state, persist, progress):
    """Resume with a trusted URL derived locally, never a response-provided status URL."""
    started = time.monotonic()
    deadline = started + timeout
    poll_start = None
    result.update(stage="api", download_attempts=0, polls=0, poll_retries=0, poll_retry_wait_seconds=0.0,
                  poll_retry_reasons=[])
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
                phase = "poll" if "job_id" in state else "lookup"
                if phase == "lookup":
                    progress("looking up original order")
                    req = urllib.request.Request(base + "/images/jobs/lookup")
                    req.add_unredirected_header("Authorization", "Bearer " + key)
                    req.add_unredirected_header("Idempotency-Key", state["order"])
                    result["polls"] += 1
                elif poll_start is None:
                    progress("checking original job")
                    poll_start = time.monotonic()
                result["stage"] = phase
            sent = time.monotonic()
            try:
                if phase == "poll":
                    job = poll_job(base, key, state["job_id"], deadline, result, progress)
                else:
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
