"""Validate complete image containers before publishing a downloaded file."""
import zlib


def valid_png(data: bytes) -> bool:
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return False
    offset = 8
    found_image_data = False
    view = memoryview(data)
    while offset + 12 <= len(data):
        length = int.from_bytes(view[offset:offset + 4], "big")
        kind = data[offset + 4:offset + 8]
        end = offset + 8 + length
        if end + 4 > len(data):
            return False
        if offset == 8 and (kind != b"IHDR" or length != 13):
            return False
        if zlib.crc32(view[offset + 4:end]) != int.from_bytes(view[end:end + 4], "big"):
            return False
        if kind == b"IDAT" and length:
            found_image_data = True
        if kind == b"IEND":
            return found_image_data and length == 0 and end + 4 == len(data)
        offset = end + 4
    return False


JPEG_FRAME_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def valid_jpeg(data: bytes) -> bool:
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return False
    offset = 2
    found_frame = False
    while offset + 4 < len(data) and data[offset] == 0xFF:
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset + 3 > len(data):
            return False
        marker = data[offset]
        length = int.from_bytes(data[offset + 1:offset + 3], "big")
        offset += 1
        if length < 2 or offset + length >= len(data) - 2:
            return False
        if marker in JPEG_FRAME_MARKERS and length >= 8:
            found_frame = True
        if marker == 0xDA:
            return found_frame and length >= 6
        offset += length
    return False


def valid_webp(data: bytes) -> bool:
    if not data.startswith(b"RIFF") or data[8:12] != b"WEBP":
        return False
    if int.from_bytes(data[4:8], "little") + 8 != len(data):
        return False
    offset = 12
    found_image_data = False
    while offset + 8 <= len(data):
        kind = data[offset:offset + 4]
        length = int.from_bytes(data[offset + 4:offset + 8], "little")
        start = offset + 8
        offset = start + length + length % 2
        if offset > len(data):
            return False
        if kind == b"VP8 " and length >= 10 and data[start + 3:start + 6] == b"\x9d\x01\x2a":
            found_image_data = True
        if kind == b"VP8L" and length >= 5 and data[start] == 0x2F:
            found_image_data = True
        if kind == b"ANMF" and length >= 24:
            found_image_data = True
    return found_image_data and offset == len(data)


IMAGE_VALIDATORS = {"png": valid_png, "jpeg": valid_jpeg, "webp": valid_webp}


def validate_image_bytes(data: bytes, output_format: str) -> None:
    if not IMAGE_VALIDATORS[output_format](data):
        raise RuntimeError(f"incomplete or invalid {output_format} image")
