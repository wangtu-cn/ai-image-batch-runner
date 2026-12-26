"""Build a local, repeatable selection ZIP without workspace metadata."""
from __future__ import annotations

import io
from pathlib import Path
import zipfile

from batch_state import check_path, digest, safe_path, write_atomic


def deliver(folder, latest, rows, sources, *, create=False, partial=False):
    selected = [s for s in latest.values() if s["state"] == "approve"]
    if not selected:
        raise ValueError("没有已选用的成片，未打包。")
    omitted = [k for k, s in latest.items() if s["state"] != "approve"]
    if omitted and not partial:
        raise ValueError("还有未选用项。仅交付已选成片请用 pack --selected-only。")
    hashes = {shot["sha256"] for shot in selected}
    originals = [s.get("original", s)["sha256"] for s in selected]
    if set(originals) & sources or len(set(originals)) != len(selected):
        raise ValueError("选图存在原始素材或重复原稿，请先核对。")
    if hashes & sources or len(hashes) != len(selected):
        raise ValueError("选图含原始素材或重复成片，请先人工核对。")
    names = []
    buffer = io.BytesIO()
    # ZIP_STORED and fixed entry metadata keep the bytes stable across repeated exports.
    with zipfile.ZipFile(buffer, "w") as archive:
        for index, shot in enumerate(selected, 1):
            key = shot["id"]
            path = Path(shot["image"])
            check_path(folder, path)
            raw = path.read_bytes()
            if digest(raw) != shot["sha256"]:
                raise ValueError("选用后成片发生变化，请核对原文件。")
            variant = "-contact" if shot.get("contact_adjusted") else "-reframed" if shot.get("corrected") else ""
            if shot.get("sample_only"):
                variant += "-sample"
            name = f'{index:02d}-{key}-{rows[key]["view"]}-v{shot["revision"]}{variant}{path.suffix}'
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            archive.writestr(entry, raw)
            names.append(name)
    data = buffer.getvalue()
    sha = digest(data)
    prefix = "partial" if omitted else "selected"
    path = safe_path(folder, f"delivery/{prefix}-{sha[:16]}.zip")
    if not path.exists():
        if not create:
            return None
        write_atomic(path, data, force=False)
    if digest(path.read_bytes()) != sha:
        raise ValueError("同名交付包与选图不符，请移走异常包再执行 pack，不要重新生图。")
    return dict(path=str(path), sha256=sha, files=names, omitted=omitted)
