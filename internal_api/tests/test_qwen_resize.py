import io
import unittest
from unittest.mock import patch

from PIL import Image

from internal_api import app


def image_bytes(width, height):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (80, 120, 160)).save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()


class QwenResizeTests(unittest.TestCase):
    def test_longest_side_is_limited_and_aspect_ratio_is_preserved(self):
        with patch.object(app, "QWEN_MAX_IMAGE_SIDE", 1024), patch.object(app, "QWEN_TRAY_CROP", ""):
            result = app.prepare_qwen_image(image_bytes(2048, 1024), "image/jpeg")
        prepared, mime, original, resized, before, after, elapsed = result
        self.assertEqual(mime, "image/jpeg")
        self.assertEqual(original, (2048, 1024))
        self.assertEqual(resized, (1024, 512))
        self.assertLess(after, before)
        self.assertGreaterEqual(elapsed, 0)
        with Image.open(io.BytesIO(prepared)) as image:
            self.assertEqual(image.size, (1024, 512))
            self.assertEqual(image.format, "JPEG")

    def test_small_image_is_not_upscaled(self):
        with patch.object(app, "QWEN_MAX_IMAGE_SIDE", 1024), patch.object(app, "QWEN_TRAY_CROP", ""):
            result = app.prepare_qwen_image(image_bytes(640, 480), "image/jpeg")
        self.assertEqual(result[2], (640, 480))
        self.assertEqual(result[3], (640, 480))

    def test_configured_tray_crop_is_optional_and_not_hardcoded(self):
        with patch.object(app, "QWEN_MAX_IMAGE_SIDE", 1024), patch.object(app, "QWEN_TRAY_CROP", "100,50,900,650"):
            result = app.prepare_qwen_image(image_bytes(1200, 800), "image/jpeg")
        self.assertEqual(result[2], (1200, 800))
        self.assertEqual(result[3], (800, 600))


if __name__ == "__main__":
    unittest.main()
