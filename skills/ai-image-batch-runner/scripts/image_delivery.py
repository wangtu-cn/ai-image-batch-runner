"""One paid request per item. Only the separate image GET can be retried."""
from __future__ import annotations

import argparse
import base64
from http.client import IncompleteRead
import ipaddress
import json
import re
import socket
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request

from image_validation import validate_image_bytes
from provider_config import XINGTU_BASE_URL

XINGTU_BASES = {XINGTU_BASE_URL, "https://xingtudeep.cloud/v1"}
RETRY_DELAYS = (1, 2, 4)


def add_response_format(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--response-format", choices=("auto", "url", "b64_json", "omit"), default="auto",
        help="auto requests URL delivery on Xingtu and omits the field elsewhere. "
             "Use omit for the original provider default.",
    )


def response_fields(base_url: str, mode: str) -> dict[str, str]:
    if mode == "auto":
        mode = "url" if base_url.rstrip("/").lower() in XINGTU_BASES else "omit"
    return {} if mode == "omit" else {"response_format": mode}


def check_download_url(url: str) -> None:
    parsed = urllib.parse.urlsplit(url)
    if (parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
            or "\\" in parsed.netloc or any(ord(c) < 33 for c in url)):
        raise ValueError("invalid image URL")
    host = parsed.hostname.rstrip(".").lower()
    if host == "localhost" or host.endswith((".localhost", ".local")):
        raise ValueError("local image hostname")
    addresses = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("unresolved image hostname")
    for *_, addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or ip.is_reserved:
            raise ValueError("non-public image address")


class DownloadRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_download_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_download(url: str, timeout: int):
    check_download_url(url)
    # Never reuse the API request or its Authorization header.
    return urllib.request.build_opener(DownloadRedirect()).open(url, timeout=timeout)


def download_image(url: str, output_format: str, result: dict) -> bytes:
    # Errors from urllib may contain the full signed URL. Report only safe categories.
    for attempt in range(1, len(RETRY_DELAYS) + 2):
        result["download_attempts"] = attempt
        try:
            with open_download(url, timeout=180) as response:
                data = response.read()
            validate_image_bytes(data, output_format)
            return data
        except urllib.error.HTTPError as exc:
            exc.close()
            reason = f"HTTP {exc.code}"
            if exc.code not in (408, 429, 500, 502, 503, 504):
                break
        except (ssl.SSLError, ValueError):
            reason = "invalid or unsafe HTTPS URL or certificate"
            break
        except (OSError, IncompleteRead) as exc:
            if isinstance(getattr(exc, "reason", None), ssl.SSLError):
                reason = "TLS verification failed"
                break
            reason = "connection interrupted or unavailable"
        except RuntimeError:
            reason = "invalid or incomplete image"
        except Exception:
            reason = "unexpected download failure"
            break
        if attempt <= len(RETRY_DELAYS):
            time.sleep(RETRY_DELAYS[attempt - 1])
    raise RuntimeError(f"Image download failed ({reason}). Generation may already be billed.") from None


def interruption_kind(exc):
    # Exception messages can contain credentials, response fragments or private URLs.
    if isinstance(exc, urllib.error.URLError):
        exc = exc.reason
    for error, label in ((socket.gaierror, "dns"), (ssl.SSLError, "tls"),
                         ((TimeoutError, socket.timeout), "timeout"), (IncompleteRead, "incomplete_read"),
                         (ConnectionError, "connection")):
        if isinstance(exc, error):
            return label
    return "unknown"


def request_image(request: urllib.request.Request, timeout: int, output_format: str, result: dict, progress=None, *, gemini=False) -> bytes:
    result.update(download_attempts=0, download_seconds=0.0, stage="api")
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            header_time = time.monotonic()
            result["headers_seconds"] = round(header_time - started, 3)
            headers = getattr(response, "headers", {})
            result["http_status"] = getattr(response, "status", None)
            for stage, ms in re.findall(r"(?:^|,)[ ]*(upstream|resize|process);dur=([0-9]+(?:[.][0-9]+)?)",
                                        headers.get("Server-Timing", "")):
                if len(ms) < 16:
                    result[stage + "_ms"] = float(ms)
            if headers.get("X-Image-Delivery") == "cos":
                result["cos_delivery"] = True
            request_id = headers.get("X-Image-Gateway-Request-ID", "")
            if re.fullmatch(r"igw_[0-9a-f]{32}", request_id):
                result["gateway_request_id"] = request_id
            body = response.read()
            result["body_seconds"] = round(time.monotonic() - header_time, 3)
            result["api_response_bytes"] = len(body)
    except urllib.error.HTTPError as exc:
        exc.close()
        result["http_status"] = exc.code
        if exc.code == 424:
            raise RuntimeError("HTTP 424: image delivery failed. Generation may already be billed.") from None
        raise RuntimeError(f"Image API returned HTTP {exc.code}") from None
    except Exception as exc:
        phase = "response_body" if "headers_seconds" in result else "before_headers"
        kind = interruption_kind(exc)
        result.update(interruption_phase=phase, interruption_kind=kind)
        raise RuntimeError(f"Image API request interrupted ({phase}, {kind}). Check billing before resubmitting.") from None
    finally:
        result["api_seconds"] = round(time.monotonic() - started, 3)

    result["stage"] = "response"
    if gemini:
        from gemini_image import decode
        return decode(body, result)
    try:
        item = json.loads(body)["data"][0]
    except (ValueError, KeyError, IndexError, TypeError):
        raise RuntimeError("Invalid image API response") from None
    if not isinstance(item, dict):
        raise RuntimeError("Invalid image data item")
    if item.get("b64_json"):
        result["delivery"] = "b64_json"
        data = base64.b64decode(item["b64_json"])
        validate_image_bytes(data, output_format)
        return data
    if not isinstance(item.get("url"), str) or not item["url"]:
        raise RuntimeError("Image response did not contain b64_json or url")

    result.update(delivery="url", stage="download")
    if progress:
        progress("downloading")
    started = time.monotonic()
    try:
        return download_image(item["url"], output_format, result)
    finally:
        result["download_seconds"] = round(time.monotonic() - started, 3)
