"""Xingtu's native Gemini image transport. No OpenAI parameters or fallback."""
from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request

from image_validation import jpeg_dimensions

MODEL = "gemini-nano-banana-3"
MODEL_URL = "https://www.xingtudeep.cloud/v1beta/models/" + MODEL
ENDPOINT = MODEL_URL + ":generateContent"
SIZES = ("1K", "2K", "4K", "8K")
RATIOS = ("1:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9")


def configure(parser, args):
    if args.asynchronous or getattr(args, "reuse_references", False):
        parser.error(f"{MODEL} uses synchronous generateContent only. Remove --async and --reuse-references.")
    if args.quality is not None or args.response_format not in ("auto", "omit") or getattr(args, "image_field", None):
        parser.error(f"{MODEL} does not accept --quality, OpenAI delivery formats or --image-field")
    args.size = ("1K" if args.size is None else args.size).upper()
    if args.size not in SIZES:
        parser.error("Use --size 1K, 2K, 4K or 8K and optionally --aspect-ratio")
    args.aspect_ratio = args.aspect_ratio or "1:1"
    if args.output_format is not None and args.output_format.lower() not in ("jpg", "jpeg"):
        parser.error("Use JPEG outputs (.jpg or .jpeg) for Xingtu Nano Banana 3")
    args.output_format = "jpeg"


def payload(prompt, size, ratio, image, mime):
    parts = [{"text": prompt}]
    if image:
        parts.append({"inlineData": {"mimeType": mime, "data": base64.b64encode(image).decode("ascii")}})
    return {"contents": [{"role": "user", "parts": parts}],
            "generationConfig": {"responseModalities": ["TEXT", "IMAGE"],
                                 "imageConfig": {"imageSize": size, "aspectRatio": ratio}}}


def decode(body, result):
    try:
        doc = json.loads(body)
        feedback = doc.get("promptFeedback", doc.get("prompt_feedback")) or {}
        if "error" in doc or feedback.get("blockReason") or feedback.get("block_reason"):
            raise ValueError
        images = []
        for candidate in doc["candidates"]:
            if candidate.get("finishReason", candidate.get("finish_reason")) not in (None, "STOP"):
                raise ValueError
            for part in candidate["content"]["parts"]:
                if part.get("thought"):
                    continue
                inline = part.get("inlineData", part.get("inline_data"))
                if inline is not None:
                    images.append(inline)
        if len(images) != 1:
            raise ValueError
        image = images[0]
        if image.get("mimeType", image.get("mime_type")) not in ("image/jpeg", "image/jpg"):
            raise ValueError
        data = base64.b64decode(image["data"], validate=True)
    except (AttributeError, KeyError, TypeError, ValueError):
        raise RuntimeError("Expected one Gemini JPEG. Check the original request and billing before retrying.") from None
    dimensions = jpeg_dimensions(data)
    if not dimensions or not all(dimensions):
        raise RuntimeError("Incomplete or invalid Gemini JPEG. Check billing before retrying.")
    result["image_width"], result["image_height"] = dimensions
    result["delivery"] = "inlineData"
    return data


def check_model(key):
    request = urllib.request.Request(MODEL_URL)
    request.add_unredirected_header("x-goog-api-key", key)
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            doc = json.load(response)
        if not isinstance(doc, dict) or doc.get("name") not in (MODEL, "models/" + MODEL):
            raise ValueError
    except urllib.error.HTTPError as exc:
        exc.close()
        raise RuntimeError(f"Model check returned HTTP {exc.code}. Check the Xingtu Gemini image group and key.") from None
    except Exception:
        raise RuntimeError("Could not verify Gemini model metadata. No generation was submitted.") from None
