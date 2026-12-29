"""Local per-output journal. Never persist image URLs, inputs or credentials."""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import time
import unicodedata
import uuid

from async_jobs import JOB_ID, STATUSES

PRIVATE_DIR = ".image-batch"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def comparable(path):
    return tuple(unicodedata.normalize("NFC", s).casefold() for s in path.parts)


def check_path(root, path):
    if root.is_symlink() or getattr(root, "is_junction", lambda: False)():
        raise RuntimeError("Task root was redirected")
    current = root
    for part in path.relative_to(root).parts:
        current /= part
        if current.is_symlink() or getattr(current, "is_junction", lambda: False)():
            raise RuntimeError(f"Refusing symlink: {current}")
        if current != path and current.exists() and not current.is_dir():
            raise RuntimeError(f"Parent is not a directory: {current}")


def safe_path(root, name):
    raw = Path(name)
    if (raw.anchor or not raw.parts or ".." in raw.parts or PRIVATE_DIR in comparable(raw)
            or any(s.endswith((" ", ".")) or ":" in s for s in raw.parts)):
        raise RuntimeError(f"Invalid or reserved output path: {name}")
    path = root / raw
    check_path(root, path)
    if path.exists() and not path.is_file():
        raise RuntimeError(f"Expected a file path: {name}")
    return path


def write_atomic(path, data, *, force=True):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / (".tmp-" + uuid.uuid4().hex)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if force:
            os.replace(tmp, path)
        else:
            os.link(tmp, path)
            tmp.unlink()
        if os.name == "posix":
            dfd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(dfd)
            finally:
                os.close(dfd)
    finally:
        tmp.unlink(missing_ok=True)


def write_json(path, value):
    write_atomic(path, (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode())


@contextmanager
def locked(directory):
    """OS locks release automatically when the runner exits, even on interruption."""
    lock = directory / "run.lock"
    if directory.is_symlink() or lock.is_symlink():
        raise RuntimeError("Unsafe task directory or lock")
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with open(lock, "a+b") as f:
        try:
            if os.name == "nt":
                import msvcrt
                f.seek(0)
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise RuntimeError("Output directory already in use or cannot be locked") from None
        yield


def journal_path(output):
    name = comparable(output)[-1]
    return output.parent / PRIVATE_DIR / (digest(name.encode()) + ".json")


def new_state(signature, mode):
    return dict(version=1, signature=signature, mode=mode, order=str(uuid.uuid4()),
                started_at=int(time.time()), phase="planned")


def load_state(path):
    if path.is_symlink() or path.parent.is_symlink():
        raise RuntimeError("Unsafe journal path")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    try:
        state = json.loads(raw)
        if (state["version"] != 1 or state["phase"] not in ("planned", "submitted_or_unknown", "saving", "complete")
                or state["mode"] not in ("sync", "async")
                or str(uuid.UUID(state["order"])) != state["order"]
                or not re.fullmatch("[0-9a-f]{64}", state["signature"])
                or (state["phase"] == "planned" and
                    set(state) != {"phase", "mode", "version", "order", "started_at", "signature"})
                or ("job_id" in state and (state["mode"] != "async" or not JOB_ID.fullmatch(state["job_id"])
                                           or state.get("job_status") not in STATUSES))
                or ("job_status" in state and "job_id" not in state)
                or ("previous_sha256" in state and not re.fullmatch("[0-9a-f]{64}", state["previous_sha256"]))
                or (state["phase"] in ("saving", "complete") and not re.fullmatch("[0-9a-f]{64}", state["sha256"]))):
            raise ValueError
        return state
    except (ValueError, TypeError, KeyError, AttributeError):
        raise RuntimeError("Invalid task record. Preserve the original directory and check billing.") from None
