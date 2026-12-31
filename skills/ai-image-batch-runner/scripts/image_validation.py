"""Validate complete image containers before publishing a downloaded file."""
import struct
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


def png_dimensions(data: bytes):
    if not data.startswith(b"\x89PNG\r\n\x1a\n") or len(data) < 24:
        return None
    if data[12:16] != b"IHDR":
        return None
    width = int.from_bytes(data[16:20], "big")
    height = int.from_bytes(data[20:24], "big")
    return (width, height) if width and height else None


JPEG_FRAME_MARKERS = {0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF}


def jpeg_dimensions(data: bytes):
    """Return encoded frame width and height only after the JPEG container checks."""
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return None
    offset = 2
    dimensions = None
    while offset + 4 < len(data) and data[offset] == 0xFF:
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset + 3 > len(data):
            return None
        marker = data[offset]
        length = int.from_bytes(data[offset + 1:offset + 3], "big")
        offset += 1
        if length < 2 or offset + length >= len(data) - 2:
            return None
        if marker in JPEG_FRAME_MARKERS and length >= 8:
            height = int.from_bytes(data[offset + 3:offset + 5], "big")
            width = int.from_bytes(data[offset + 5:offset + 7], "big")
            dimensions = (width, height)
        if marker == 0xDA:
            return dimensions if length >= 6 else None
        offset += length
    return None


def jpeg_orientation(data: bytes):
    """Return the EXIF display orientation when the JPEG carries one."""
    if not data.startswith(b"\xff\xd8") or not data.endswith(b"\xff\xd9"):
        return None
    offset = 2
    while offset + 4 < len(data) and data[offset] == 0xFF:
        while offset < len(data) and data[offset] == 0xFF:
            offset += 1
        if offset + 3 > len(data):
            return None
        marker = data[offset]
        length = int.from_bytes(data[offset + 1:offset + 3], "big")
        offset += 1
        if length < 2 or offset + length >= len(data) - 2:
            return None
        payload = data[offset + 2:offset + length]
        if marker == 0xE1 and payload.startswith(b"Exif\x00\x00"):
            tiff = payload[6:]
            if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
                return None
            endian = "<" if tiff[:2] == b"II" else ">"
            if struct.unpack_from(endian + "H", tiff, 2)[0] != 42:
                return None
            ifd = struct.unpack_from(endian + "I", tiff, 4)[0]
            if ifd + 2 > len(tiff):
                return None
            count = struct.unpack_from(endian + "H", tiff, ifd)[0]
            for index in range(count):
                entry = ifd + 2 + index * 12
                if entry + 12 > len(tiff):
                    return None
                tag, kind, size = struct.unpack_from(endian + "HHI", tiff, entry)
                if tag != 0x0112:
                    continue
                if kind != 3 or size < 1:
                    return None
                value = struct.unpack_from(endian + "H", tiff, entry + 8)[0]
                return value if 1 <= value <= 8 else None
            return None
        offset += length
    return None


def valid_jpeg(data: bytes) -> bool:
    return jpeg_dimensions(data) is not None


def valid_webp(data: bytes, *, static: bool = False) -> bool:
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
        if static and (kind in (b"ANIM", b"ANMF") or
                       (kind == b"VP8X" and (length != 10 or data[start] & 2))):
            return False
        if kind == b"VP8 " and length >= 10 and data[start + 3:start + 6] == b"\x9d\x01\x2a":
            found_image_data = True
        if kind == b"VP8L" and length >= 5 and data[start] == 0x2F:
            found_image_data = True
        if kind == b"ANMF" and length >= 24:
            found_image_data = True
    return found_image_data and offset == len(data)


def webp_dimensions(data: bytes):
    if not data.startswith(b"RIFF") or data[8:12] != b"WEBP" or len(data) < 20:
        return None
    kind = data[12:16]
    size = int.from_bytes(data[16:20], "little")
    if size > len(data) - 20:
        return None
    payload = data[20:20 + size]
    if kind == b"VP8X" and size >= 10:
        width = 1 + int.from_bytes(payload[4:7], "little")
        height = 1 + int.from_bytes(payload[7:10], "little")
        return width, height
    if kind == b"VP8 " and size >= 10 and payload[3:6] == b"\x9d\x01\x2a":
        width = int.from_bytes(payload[6:8], "little") & 0x3FFF
        height = int.from_bytes(payload[8:10], "little") & 0x3FFF
        return (width, height) if width and height else None
    if kind == b"VP8L" and size >= 5 and payload[0] == 0x2F:
        bits = int.from_bytes(payload[1:5], "little")
        width = 1 + (bits & 0x3FFF)
        height = 1 + ((bits >> 14) & 0x3FFF)
        return width, height
    return None


def image_dimensions(data: bytes, output_format: str):
    if output_format == "png":
        return png_dimensions(data)
    if output_format == "jpeg":
        dimensions = jpeg_dimensions(data)
        orientation = jpeg_orientation(data)
        if dimensions and orientation in (5, 6, 7, 8):
            return dimensions[1], dimensions[0]
        return dimensions
    if output_format == "webp":
        return webp_dimensions(data)
    raise ValueError("unsupported image format")


IMAGE_VALIDATORS = {"png": valid_png, "jpeg": valid_jpeg, "webp": valid_webp}


def validate_image_bytes(data: bytes, output_format: str) -> None:
    if not IMAGE_VALIDATORS[output_format](data):
        raise RuntimeError(f"incomplete or invalid {output_format} image")
