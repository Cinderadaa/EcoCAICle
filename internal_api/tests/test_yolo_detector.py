"""Mocked tests for the optional YOLO crop step. No network, Torch, or Ultralytics."""
import io
import json
import socket
import subprocess
import sys
import unittest
import urllib.error
from pathlib import Path

from PIL import Image

from internal_api.yolo_detector import DetectorSettings, prepare_qwen_image

ROOT = Path(__file__).resolve().parents[2]
ON = DetectorSettings(enabled=True, mode="crop", url="http://127.0.0.1:8002/detect", padding=0.10, timeout_seconds=2.0)
SHADOW = DetectorSettings(enabled=True, mode="shadow", url="http://127.0.0.1:8002/detect", padding=0.10, timeout_seconds=2.0)


def jpeg_bytes(width=200, height=100, fmt="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), (10, 200, 30)).save(buffer, format=fmt)
    return buffer.getvalue()


class FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self, _limit=-1):
        return self._body

    def close(self):
        pass


def detector_opener(payload=None, *, raw=None, error=None):
    calls = []

    def opener(request, timeout):
        calls.append({"url": request.full_url, "timeout": timeout, "content_type": request.get_header("Content-type"),
                      "body": request.data})
        if error is not None:
            raise error
        body = raw if raw is not None else json.dumps(payload).encode()
        return FakeResponse(body)

    opener.calls = calls
    return opener


def payload(detections, width=200, height=100):
    return {
        "detection_count": len(detections),
        "highest_confidence": detections[0]["confidence"] if detections else None,
        "selected_box_xyxy": detections[0]["box_xyxy"] if detections else None,
        "one_object_eligible": len(detections) == 1 and detections[0]["confidence"] >= 0.5,
        "detections": detections,
        "image_width": width,
        "image_height": height,
    }


def det(confidence=0.9, box=(50.0, 20.0, 150.0, 80.0)):
    return {"confidence": confidence, "box_xyxy": list(box)}


class DisabledTest(unittest.TestCase):
    def test_disabled_sends_original_without_calling_detector(self):
        opener = detector_opener(payload([det()]))
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", DetectorSettings(enabled=False), opener=opener)
        self.assertEqual(result.status, "disabled")
        self.assertIs(result.image_bytes, original)
        self.assertEqual(opener.calls, [])

    def test_default_settings_are_off_and_shadow(self):
        settings = DetectorSettings.from_env({})
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.mode, "shadow")
        self.assertEqual(settings.url, "http://127.0.0.1:8002/detect")
        self.assertEqual(settings.padding, 0.10)

    def test_env_flags_parse_and_invalid_values_fail_safe(self):
        settings = DetectorSettings.from_env({
            "YOLO_DETECTOR_ENABLED": "1", "YOLO_DETECTOR_MODE": "CROP", "YOLO_CROP_PADDING": "0.25",
        })
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.mode, "crop")
        self.assertEqual(settings.padding, 0.25)

        fallback = DetectorSettings.from_env({
            "YOLO_DETECTOR_ENABLED": "1", "YOLO_DETECTOR_MODE": "aggressive",
            "YOLO_CROP_PADDING": "nan", "YOLO_DETECTOR_TIMEOUT_SECONDS": "-1",
        })
        self.assertEqual(fallback.mode, "shadow")
        self.assertEqual(fallback.padding, 0.10)
        self.assertEqual(fallback.timeout_seconds, 2.0)


class ShadowModeTest(unittest.TestCase):
    def test_shadow_calls_detector_but_always_sends_original(self):
        opener = detector_opener(payload([det(0.9)]))
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", SHADOW, opener=opener)
        self.assertEqual(result.status, "shadow")
        self.assertEqual(result.reason, "shadow_mode")
        self.assertIs(result.image_bytes, original)
        self.assertEqual(len(opener.calls), 1)
        self.assertEqual(opener.calls[0]["content_type"], "image/jpeg")
        self.assertEqual(opener.calls[0]["timeout"], 2.0)


class CropModeTest(unittest.TestCase):
    def test_single_eligible_detection_produces_padded_png_crop(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det(0.9, (50.0, 20.0, 150.0, 80.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)

        self.assertEqual(result.status, "crop")
        self.assertTrue(result.cropped)
        self.assertEqual(result.mime_type, "image/png")
        # Padding is 10% of box width (100px) and height (60px), clamped to the image.
        self.assertEqual(result.crop_box, (40, 14, 160, 86))
        with Image.open(io.BytesIO(result.image_bytes)) as cropped:
            self.assertEqual(cropped.size, (120, 72))
            self.assertEqual(cropped.format, "PNG")
        # The original bytes are untouched.
        self.assertEqual(Image.open(io.BytesIO(original)).size, (200, 100))

    def test_padding_is_clamped_at_image_edges(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det(0.95, (0.0, 0.0, 40.0, 30.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.crop_box[0:2], (0, 0))

    def test_png_original_is_supported(self):
        original = jpeg_bytes(200, 100, fmt="PNG")
        opener = detector_opener(payload([det(0.8)]))
        result = prepare_qwen_image(original, "image/png", ON, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(opener.calls[0]["content_type"], "image/png")

    def test_size_mismatch_falls_back_to_original(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det()], width=300, height=100))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "fallback")
        self.assertEqual(result.reason, "size_mismatch")
        self.assertIs(result.image_bytes, original)


class FallbackTest(unittest.TestCase):
    def assert_fallback(self, result, reason, original):
        self.assertEqual(result.status, "fallback")
        self.assertEqual(result.reason, reason)
        self.assertIs(result.image_bytes, original)
        self.assertEqual(result.mime_type, "image/jpeg")

    def test_zero_detections_sends_original(self):
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(payload([])))
        self.assert_fallback(result, "zero_detections", original)

    def test_multiple_detections_send_original(self):
        original = jpeg_bytes()
        opener = detector_opener(payload([det(0.9), det(0.8, (10.0, 10.0, 30.0, 30.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assert_fallback(result, "multiple_detections", original)

    def test_single_detection_below_threshold_is_ineligible(self):
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(payload([det(0.49)])))
        self.assert_fallback(result, "ineligible_detection", original)

    def test_confidence_exactly_at_threshold_is_eligible(self):
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(payload([det(0.50)])))
        self.assertEqual(result.status, "crop")

    def test_timeout_sends_original(self):
        original = jpeg_bytes()
        error = urllib.error.URLError(socket.timeout("timed out"))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(error=error))
        self.assert_fallback(result, "timeout", original)

    def test_connection_refused_is_detector_error(self):
        original = jpeg_bytes()
        error = urllib.error.URLError(ConnectionRefusedError("refused"))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(error=error))
        self.assert_fallback(result, "detector_error", original)

    def test_http_error_status_is_detector_error(self):
        original = jpeg_bytes()
        error = urllib.error.HTTPError("http://127.0.0.1:8002/detect", 503, "unavailable", None, None)
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(error=error))
        self.assert_fallback(result, "detector_error", original)

    def test_invalid_json_is_invalid_response(self):
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(raw=b"not json"))
        self.assert_fallback(result, "invalid_response", original)

    def test_inconsistent_detection_count_is_invalid_response(self):
        original = jpeg_bytes()
        bad = payload([det()])
        bad["detection_count"] = 2
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(bad))
        self.assert_fallback(result, "invalid_response", original)

    def test_out_of_bounds_box_is_invalid_response(self):
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", ON,
                                    opener=detector_opener(payload([det(0.9, (10.0, 10.0, 500.0, 50.0))])))
        self.assert_fallback(result, "invalid_response", original)

    def test_webp_is_never_sent_to_detector(self):
        original = b"RIFF0000WEBPVP8 "
        opener = detector_opener(payload([det()]))
        result = prepare_qwen_image(original, "image/webp", ON, opener=opener)
        self.assertEqual(result.status, "fallback")
        self.assertEqual(result.reason, "unsupported_mime_type")
        self.assertIs(result.image_bytes, original)
        self.assertEqual(opener.calls, [])

    def test_unexpected_exception_still_returns_original(self):
        original = jpeg_bytes()

        def broken(request, timeout):
            raise RuntimeError("boom")

        result = prepare_qwen_image(original, "image/jpeg", ON, opener=broken)
        self.assert_fallback(result, "detector_error", original)


class DownscaleTest(unittest.TestCase):
    """Oversized images are downscaled for detection only; boxes map back to original pixels."""

    MAX_PIXELS = 10_000  # 200x100 = 20,000 px, so the detector sees a smaller JPEG

    def settings(self):
        return DetectorSettings(enabled=True, mode="crop", url="http://127.0.0.1:8002/detect",
                                padding=0.10, timeout_seconds=2.0, detect_max_pixels=self.MAX_PIXELS)

    def test_default_and_env_max_pixels(self):
        self.assertEqual(DetectorSettings.from_env({}).detect_max_pixels, 12_000_000)
        self.assertEqual(DetectorSettings.from_env({"YOLO_DETECT_MAX_PIXELS": "5000"}).detect_max_pixels, 5000)
        self.assertEqual(DetectorSettings.from_env({"YOLO_DETECT_MAX_PIXELS": "999999999"}).detect_max_pixels,
                         16_000_000)
        self.assertEqual(DetectorSettings.from_env({"YOLO_DETECT_MAX_PIXELS": "-3"}).detect_max_pixels, 12_000_000)

    def test_oversized_image_is_sent_downscaled_and_box_maps_to_original(self):
        from internal_api import yolo_detector as yd

        dw, dh = yd._scaled_dims(200, 100, self.MAX_PIXELS)
        self.assertLessEqual(dw * dh, self.MAX_PIXELS)
        original = jpeg_bytes(200, 100)
        # Box is given in detector (downscaled) coordinates.
        opener = detector_opener(payload([det(0.9, (30.0, 10.0, 100.0, 50.0))], width=dw, height=dh))
        result = prepare_qwen_image(original, "image/jpeg", self.settings(), opener=opener)

        sent = Image.open(io.BytesIO(opener.calls[0]["body"]))
        self.assertEqual(sent.size, (dw, dh))
        self.assertEqual(sent.format, "JPEG")
        self.assertEqual(result.status, "crop")

        sx, sy = 200 / dw, 100 / dh
        expected_box = yd._padded_box((30 * sx, 10 * sy, 100 * sx, 50 * sy), 200, 100, 0.10)
        self.assertEqual(result.crop_box, expected_box)
        with Image.open(io.BytesIO(result.image_bytes)) as cropped:
            self.assertEqual(cropped.size, (expected_box[2] - expected_box[0], expected_box[3] - expected_box[1]))

    def test_detector_size_not_matching_downscale_is_rejected(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det()], width=200, height=100))
        result = prepare_qwen_image(original, "image/jpeg", self.settings(), opener=opener)
        self.assertEqual(result.status, "fallback")
        self.assertEqual(result.reason, "size_mismatch")
        self.assertIs(result.image_bytes, original)

    def test_small_image_is_sent_unchanged(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det()]))
        prepare_qwen_image(original, "image/jpeg", DetectorSettings(
            enabled=True, mode="shadow", detect_max_pixels=10**9), opener=opener)
        self.assertEqual(opener.calls[0]["body"], original)

    def test_413_from_detector_is_labelled_image_too_large(self):
        original = jpeg_bytes(200, 100)
        error = urllib.error.HTTPError("http://127.0.0.1:8002/detect", 413, "too large", None, None)
        result = prepare_qwen_image(original, "image/jpeg", self.settings(),
                                    opener=detector_opener(error=error))
        self.assertEqual(result.reason, "image_too_large")
        self.assertIs(result.image_bytes, original)


class OverlayTest(unittest.TestCase):
    def test_detections_are_returned_in_original_pixels(self):
        from internal_api import yolo_detector as yd

        dw, dh = yd._scaled_dims(200, 100, 10_000)
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det(0.9, (30.0, 10.0, 100.0, 50.0))], width=dw, height=dh))
        settings = DetectorSettings(enabled=True, mode="shadow", detect_max_pixels=10_000)
        result = prepare_qwen_image(original, "image/jpeg", settings, opener=opener)

        sx, sy = 200 / dw, 100 / dh
        self.assertEqual(len(result.detections), 1)
        self.assertEqual(result.detections[0]["box_xyxy"], (30 * sx, 10 * sy, 100 * sx, 50 * sy))

    def test_fallback_still_reports_detections_for_overlay(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det(0.9, (10.0, 10.0, 60.0, 60.0)), det(0.8, (100.0, 10.0, 150.0, 60.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.reason, "multiple_detections")
        self.assertEqual(len(result.detections), 2)

    def test_render_boxed_jpeg_keeps_size_and_draws_boxes(self):
        from internal_api.yolo_detector import render_boxed_jpeg

        original = jpeg_bytes(200, 100)
        boxed = render_boxed_jpeg(original, [{"confidence": 0.9, "box_xyxy": (30.0, 10.0, 100.0, 50.0)}],
                                  crop_box=(20, 5, 110, 60))
        with Image.open(io.BytesIO(boxed)) as rendered:
            self.assertEqual(rendered.format, "JPEG")
            self.assertEqual(rendered.size, (200, 100))
            # Red box edge pixel is present, so the overlay was actually drawn.
            red_pixels = sum(1 for px in rendered.convert("RGB").getdata() if px[0] > 180 and px[1] < 80)
            self.assertGreater(red_pixels, 50)
        # Original bytes are not modified by rendering.
        self.assertEqual(Image.open(io.BytesIO(original)).size, (200, 100))


class IsolationTest(unittest.TestCase):
    def test_module_does_not_import_torch_or_ultralytics(self):
        code = ("import sys; import internal_api.yolo_detector; "
                "bad = [m for m in ('torch', 'ultralytics') if m in sys.modules]; "
                "print(','.join(bad))")
        output = subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True,
                                capture_output=True, text=True).stdout.strip()
        self.assertEqual(output, "")


if __name__ == "__main__":
    unittest.main()
