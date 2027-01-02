"""Shared apparel constraints for model-shot prompts."""
from __future__ import annotations

import re


GARMENT_GENDERS = ("male", "female", "unisex", "unknown")
_ALIASES = {
    "male": "male", "m": "male", "man": "male", "men": "male",
    "男": "male", "男士": "male", "男装": "male", "男款": "male", "男性": "male",
    "female": "female", "f": "female", "woman": "female", "women": "female",
    "女": "female", "女士": "female", "女装": "female", "女款": "female", "女性": "female",
    "unisex": "unisex", "男女同款": "unisex", "中性": "unisex",
    "unknown": "unknown", "未知": "unknown",
}


def normalize_garment_gender(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise ValueError("服装性别须为 male、female、unisex 或 unknown。")
    normalized = _ALIASES.get(value.strip().casefold())
    if normalized is None:
        raise ValueError("服装性别须为 male、female、unisex 或 unknown。")
    return normalized


def infer_explicit_garment_gender(text: str | None) -> str | None:
    """Read only an explicit gender word from a short garment brief."""
    text = text or ""
    male = bool(re.search(r"男士|男装|男款|男性|男模|男", text))
    female = bool(re.search(r"女士|女装|女款|女性|女模|女", text))
    if male and female:
        raise ValueError("服装描述同时包含男性和女性定位，请明确本次套图的服装性别。")
    return "male" if male else "female" if female else None


def resolve_garment_gender(brief: str | None, declared: str | None = None) -> str | None:
    explicit = normalize_garment_gender(declared)
    inferred = infer_explicit_garment_gender(brief) if explicit is None else None
    if explicit is not None and inferred is not None and explicit != inferred:
        raise ValueError("服装性别参数与服装描述冲突，请只保留一个明确定位。")
    return explicit or inferred


def model_subject(gender: str | None) -> str:
    return {"male": "成年男性模特", "female": "成年女性模特"}.get(gender, "成年模特")


def model_constraint(gender: str | None) -> str:
    if gender in ("male", "female"):
        return f"模特限定：使用{model_subject(gender)}，整套图保持该性别，不要改成另一性别。"
    if gender == "unisex":
        return "模特限定：使用成年模特，整套图保持同一性别和同一人物类型。"
    return ""


def require_model_gender(gender: str | None) -> str:
    """Require a declared audience before generating apparel model shots."""
    if gender not in ("male", "female", "unisex"):
        raise ValueError("服装套图包含上身和生活场景，必须明确 --garment-gender male、female 或 unisex，不能让模型猜测。")
    return gender


def single_frame_constraint() -> str:
    return "单张、单一连续画面，禁止四格、分屏、拼贴、网格、白色分隔线和边框。"
