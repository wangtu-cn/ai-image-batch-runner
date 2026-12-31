"""Check the small container readers used for whole-product orientation."""
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parents[1] / "skills/ai-image-batch-runner/scripts"))
from image_validation import image_dimensions


def webp_chunk(kind, payload):
    padding = b"\0" if len(payload) % 2 else b""
    size = 4 + 8 + len(payload) + len(padding)
    return (b"RIFF" + size.to_bytes(4, "little") + b"WEBP" + kind
            + len(payload).to_bytes(4, "little") + payload + padding)


def exif_jpeg(width=1600, height=900, orientation=6):
    tiff = (b"II" + struct.pack("<H", 42) + struct.pack("<I", 8)
            + struct.pack("<H", 1) + struct.pack("<HHI", 0x0112, 3, 1)
            + struct.pack("<H", orientation) + b"\0\0" + struct.pack("<I", 0))
    app1 = b"Exif\0\0" + tiff
    frame = (b"\x08" + height.to_bytes(2, "big") + width.to_bytes(2, "big")
             + b"\x01\x01\x11\0\0")
    sos = b"\x01\x01\0\0\x3f\0"
    return (b"\xff\xd8" + b"\xff\xe1" + (len(app1) + 2).to_bytes(2, "big") + app1
            + b"\xff\xc0" + (len(frame) + 2).to_bytes(2, "big") + frame
            + b"\xff\xda" + (len(sos) + 2).to_bytes(2, "big") + sos + b"\0\xff\xd9")


class ImageValidationTests(unittest.TestCase):
    def test_webp_lossy_and_lossless_dimensions(self):
        vp8 = b"\0\0\0\x9d\x01\x2a" + (1600).to_bytes(2, "little") + (900).to_bytes(2, "little")
        self.assertEqual(image_dimensions(webp_chunk(b"VP8 ", vp8), "webp"), (1600, 900))
        bits = (1600 - 1) | ((900 - 1) << 14)
        self.assertEqual(image_dimensions(webp_chunk(b"VP8L", b"\x2f" + bits.to_bytes(4, "little")), "webp"),
                         (1600, 900))

    def test_jpeg_exif_rotation_changes_display_direction(self):
        self.assertEqual(image_dimensions(exif_jpeg(), "jpeg"), (900, 1600))
