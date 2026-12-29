"""Connect this device once, directly to the official Xingtu image authorization page."""
from __future__ import annotations

import argparse
import base64
import hashlib
import http.client
import json
import os
from pathlib import Path
import platform
import re
import secrets
import time
import urllib.error
import urllib.request
import webbrowser

from batch_state import locked
from gemini_image import MODEL as NANO
import image_vault
from provider_config import (GEMINI_KEY, XINGTU_KEY, default_env_file, die, read_private_config)

SUN = "gpt-image-2.6-sunburst"
PREFIX = {SUN: "sk-xtimg1-s-", NANO: "sk-xtimg1-n-"}
ORIGIN = image_vault.ORIGIN
MANAGE = ORIGIN + "/keys"
GRANT = "urn:ietf:params:oauth:grant-type:device_code"
UNCERTAIN = "连接结果未确认，未提交生图。请先在 " + MANAGE + " 按短码核对本次连接，勿重复授权。"


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise RuntimeError("授权地址发生跳转，已停止。请从星途官网重新连接。")


def post(route, body, timeout=12):
    request = urllib.request.Request(ORIGIN + "/api/v1/image-skill/" + route,
                                     data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
    try:
        try:
            response = urllib.request.build_opener(NoRedirect()).open(request, timeout=timeout)
        except urllib.error.HTTPError as exc:
            if exc.code != 400:
                exc.close()
                raise RuntimeError(UNCERTAIN if route == "token" else "暂时无法打开星途生图授权，请稍后再试。") from None
            response = exc
        with response:
            raw = response.read(8193)
            data = json.loads(raw) if len(raw) <= 8192 else None
            if isinstance(data, dict):
                if response.status == 200 and "error" not in data:
                    return data
                if response.status == 400 and data.get("error"):
                    return {"error": data["error"]}
    except (OSError, ValueError, EOFError, http.client.HTTPException):
        pass
    raise RuntimeError(UNCERTAIN if route == "token" else "星途授权服务暂时不可用。")


LOCAL_MISMATCH = "本机生图凭据格式异常或与所选模型不匹配，请检查该模型的专用配置。"


def configured(model, path, *, config_only=False):
    """Use the selected model's dedicated setting, never a generic API key."""
    name = GEMINI_KEY if model == NANO else XINGTU_KEY
    key = None if config_only else os.environ.get(name)
    source = "environment" if key else "config_file"
    key = key or read_private_config(path).get(name)
    if not key:
        return None, None
    # Legacy keys do not identify a model. Enforce device format only for known prefixes.
    if not re.fullmatch(r"[!-~]+", key):
        raise RuntimeError(LOCAL_MISMATCH)
    if key.startswith(tuple(PREFIX.values())):
        check_key(model, key, error=LOCAL_MISMATCH)
    return source, key


def manual(model, path):
    return configured(model, path)[1]


def local_source(model, path, *, config_only=False):
    """Local inspection only. Do not acquire a persistent login lock or start consent."""
    source, _ = configured(model, path, config_only=config_only)
    if source or config_only:
        return source
    return "device" if saved_key(model) else None


def check_key(model, value, *, error=UNCERTAIN):
    if not isinstance(value, str) or not re.fullmatch(PREFIX[model] + r"[0-9a-f]{64}", value):
        raise RuntimeError(error)
    return value


def authorize(model):
    device = platform.system()
    if device not in ("Windows", "macOS", "Darwin", "Linux"):
        raise RuntimeError("当前系统不支持设备登录。")
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    start = time.monotonic()
    reply = post("device", dict(model=model, device_name="macOS" if device == "Darwin" else device,
                                code_challenge=challenge, code_challenge_method="S256"))
    code, opaque = reply.get("user_code"), reply.get("device_code")
    ttl, interval = reply.get("expires_in"), reply.get("interval")
    if (not re.fullmatch(r"[A-HJ-NP-Z2-9]{4}-[A-HJ-NP-Z2-9]{4}", str(code))
            or not re.fullmatch(r"img_[a-zA-Z0-9_-]{43}", str(opaque))
            or type(ttl) is not int or not 1 <= ttl <= 600
            or type(interval) is not int or not 1 <= interval <= 30):
        raise RuntimeError("授权请求无效，未提交图片。")
    url = ORIGIN + "/oauth/image-skill/authorize?user_code=" + code
    print(f"请在星途网页核对本机短码 {code} 并授权 {model}。完成后自动继续。\n{url}", flush=True)
    try:
        webbrowser.open(url, new=2)
    except (webbrowser.Error, OSError):
        pass  # The same safe URL is available above on desktops without a default browser.
    deadline = start + ttl
    while deadline - time.monotonic() > interval:
        time.sleep(interval)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        data = post("token", dict(user_code=code, device_code=opaque, grant_type=GRANT,
                                  code_verifier=verifier), timeout=min(remaining, 12))
        error = data.get("error")
        if error == "authorization_pending":
            continue
        if error == "slow_down":
            interval += 5
            continue
        if error == "access_denied":
            raise RuntimeError("本次连接已拒绝或权限已变化，未提交生图。")
        if error == "expired_token":
            break
        if (error or data.get("scope") != "image-skill" or data.get("model") != model
                or data.get("token_type") != "Bearer" or type(data.get("key_id")) is not int
                or data["key_id"] <= 0):
            raise RuntimeError(UNCERTAIN)
        key = check_key(model, data.get("access_token"))
        try:
            image_vault.access(model, "set", key)
            if image_vault.access(model, "read") != key:
                raise RuntimeError()
        except (OSError, RuntimeError):
            raise RuntimeError("系统凭据库保存失败，未提交生图。请在 " + MANAGE + " 撤销本次连接后再试。") from None
        print("已连接星途生图。", flush=True)
        return key
    raise RuntimeError("网页授权超时，未提交图片。请核对原连接后再试。")


def directory(model):
    return Path.home() / ".config" / "ai-image-batch-runner" / model


def saved_key(model):
    key = image_vault.access(model, "read")
    return check_key(model, key, error=LOCAL_MISMATCH) if key else None


def connect(model, path, *, login=True):
    if model not in PREFIX:
        raise RuntimeError("请选择支持的星途生图模型。")
    key = manual(model, path)
    if key:
        return key
    # Never read dyops, Codex or a generic OPENAI_API_KEY for this workflow.
    with locked(directory(model)):
        saved = saved_key(model)
        if saved:
            return saved
        if login:
            return authorize(model)
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("action", choices=("login", "status", "logout", "reconnect"))
    parser.add_argument("--model", choices=PREFIX, default=SUN)
    args = parser.parse_args()
    path = default_env_file(args.model == NANO)
    if args.action == "reconnect":
        if manual(args.model, path):
            raise RuntimeError("本机已有优先使用的手动配置，未替换。请先检查该配置。")
        with locked(directory(args.model)):
            authorize(args.model)
        print("新连接已保存，未重投任何订单。请在 " + MANAGE + " 核对并撤销不再使用的连接。")
        return
    if args.action == "logout":
        with locked(directory(args.model)):
            image_vault.access(args.model, "clear")
        print("已移除本机网页授权缓存。手动配置保留。彻底撤销请在 " + MANAGE + " 删除对应生图条目。")
        return
    key = connect(args.model, path, login=args.action == "login")
    print("本机已有生图凭据，未联网校验有效性。" if key else "本机尚未连接。首次请求生图时自动打开授权页。")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError) as exc:
        die(str(exc))
