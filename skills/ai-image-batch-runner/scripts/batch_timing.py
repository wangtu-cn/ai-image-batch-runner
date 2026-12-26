"""Per-attempt timing checkpoints. Retain only measured, numeric fields."""
from __future__ import annotations

import math
import sys
import time

SUBMISSION = ("request_bytes", "reference_bytes", "reference_upload_bytes", "reference_upload_seconds",
              "reference_wait_seconds", "submit_seconds")
METRICS = SUBMISSION + ("submit_attempt_seconds", "lookup_seconds", "poll_seconds", "polls",
                        "poll_retries", "poll_retry_wait_seconds",
                        "api_seconds", "download_seconds", "download_attempts", "save_seconds",
                        "upstream_ms", "process_ms", "resize_ms", "headers_seconds", "body_seconds",
                        "elapsed_seconds", "order_elapsed_seconds")


def measured(value):
    return type(value) in (float, int) and 0 <= value < 1e15 and math.isfinite(value)


def dominant_stage(row):
    # POST turnaround includes network, body transfer and acceptance. It isn't upload time alone.
    parts = ("reference_wait_seconds", "reference_upload_seconds", "submit_seconds",
             "lookup_seconds", "poll_seconds", "download_seconds", "save_seconds")
    values = {name: row[name] for name in parts if measured(row.get(name))}
    if not any(k in values for k in ("submit_seconds", "lookup_seconds", "poll_seconds")):
        if measured(row.get("api_seconds")):
            values["api_seconds"] = row["api_seconds"]
    return max(values, key=values.get) if values and max(values.values()) > 0 else "unknown"


def transfer_hint(row):
    # Heuristic for human investigation. No inference of network or provider fault.
    for name, size in (("reference_upload_seconds", "reference_upload_bytes"),
                       ("submit_seconds", "request_bytes"), ("download_seconds", "image_bytes")):
        duration = row.get(name)
        length = row.get(size)
        if (measured(duration) and measured(length) and duration >= 5 and length >= 65536
                and length / duration < 256 * 1024):
            yield name


def snapshot(row):
    return {k: row[k] for k in METRICS if measured(row.get(k))}


class Timing:
    def __init__(self, index, result):
        self.index = index
        self.result = result
        self.started = time.monotonic()
        self.wall_start = time.time()
        self.last = None
        self.last_display = self.started
        self.history = []

    def progress(self, stage):
        now = time.monotonic()
        if stage != self.last or now - self.last_display >= 10:
            self.last = stage
            self.last_display = now
            print(f"[{self.index} +{now - self.started:.1f}s] {stage}", file=sys.stderr, flush=True)

    def heartbeat(self):
        now = time.monotonic()
        if self.last and now - self.last_display >= 10:
            self.last_display = now
            print(f"[{self.index} +{now - self.started:.1f}s] {self.last}", file=sys.stderr, flush=True)

    def recover(self, state):
        if not state:
            return
        history = state.get("attempts", [])
        if isinstance(history, list):
            self.history = [snapshot(r) for r in history if isinstance(r, dict)]
        if self.history:
            self.result["previous_attempts"] = self.history
            self.result.update({k: self.history[0][k] for k in SUBMISSION if k in self.history[0]})
        if type(state.get("reference_reused")) is bool:
            self.result["reference_reused"] = state["reference_reused"]

    def checkpoint(self, state):
        # Only the original attempt measures submission. Never sum overlapping API and stage times.
        current = snapshot(self.result)
        if self.history:
            for name in SUBMISSION:
                current.pop(name, None)
        current["elapsed_seconds"] = round(time.monotonic() - self.started, 3)
        state["attempts"] = self.history + [current]
        if "reference_reused" in self.result:
            state["reference_reused"] = self.result["reference_reused"]
        start = state.get("order_started_at")
        if measured(start) and start <= time.time():
            self.result["order_elapsed_seconds"] = round(time.time() - start, 3)
            current["order_elapsed_seconds"] = self.result["order_elapsed_seconds"]
