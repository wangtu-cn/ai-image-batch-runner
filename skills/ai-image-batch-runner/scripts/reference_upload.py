"""One in-memory reference cache per Xingtu async edit invocation."""
from __future__ import annotations

from datetime import datetime
import json
import re
import threading
import time
import urllib.error
import urllib.request

MAX_REFERENCE = 8 * 1024 * 1024


class ReferenceCache:
    def __init__(self, base, key, timeout):
        self.url = base + "/images/uploads"
        self.key = key
        self.timeout = timeout
        self.lock = threading.Lock()  # The gateway only accepts one upload at a time.
        self.entries = {}
        self.failures = {}
        self.stop_status = None

    def get(self, fingerprint, image, mime, result, progress):
        result.update(stage="reference_upload", not_submitted=True)
        progress("waiting for reference")
        start = time.monotonic()
        with self.lock:
            result["reference_wait_seconds"] = round(time.monotonic() - start, 3)
            if self.stop_status:
                result["http_status"] = self.stop_status
                raise RuntimeError("Reference uploads paused after an access or capacity error.")
            if fingerprint in self.failures:
                raise RuntimeError(self.failures[fingerprint])
            if fingerprint in self.entries:
                ref, expiry = self.entries[fingerprint]
                if expiry <= time.time() + 60:
                    raise RuntimeError("Reference expired or expiring. Edit not submitted.")
                result["reference_reused"] = True
                progress("using uploaded reference")
                return ref
            progress("uploading reference")
            result.update(reference_reused=False, reference_upload_bytes=len(image))
            started = time.monotonic()
            try:
                ref, expiry = self.upload(image, mime)
                self.entries[fingerprint] = ref, expiry
                return ref
            except urllib.error.HTTPError as exc:
                exc.close()
                result["http_status"] = exc.code
                if exc.code in (401, 403, 429, 503):
                    self.stop_status = exc.code
                reason = f"Reference upload HTTP {exc.code}. Edit not submitted."
                delay = (exc.headers or {}).get("Retry-After", "")
                if re.fullmatch(r"[0-9]{1,6}", delay):
                    result["retry_after_seconds"] = int(delay)
            except Exception:
                reason = "Reference upload interrupted or invalid receipt. Edit not submitted."
            finally:
                result["reference_upload_seconds"] = round(time.monotonic() - started, 3)
            self.failures[fingerprint] = reason
            raise RuntimeError(reason) from None

    def upload(self, image, mime):
        req = urllib.request.Request(self.url, data=image, headers={"Content-Type": mime}, method="POST")
        req.add_unredirected_header("Authorization", "Bearer " + self.key)
        with urllib.request.urlopen(req, timeout=self.timeout) as response:
            if response.status != 200:
                raise ValueError
            receipt = json.loads(response.read(8192))
        ref = receipt["image_ref"]
        expiry = datetime.fromisoformat(receipt["expires_at"].replace("Z", "+00:00"))
        if (not re.fullmatch(r"ref_[a-zA-Z0-9_.-]{1,252}", ref) or expiry.tzinfo is None
                or expiry.timestamp() <= time.time() + 60 or type(receipt["bytes"]) is not int
                or not 0 < receipt["bytes"] <= MAX_REFERENCE):
            raise ValueError
        return ref, expiry.timestamp()
