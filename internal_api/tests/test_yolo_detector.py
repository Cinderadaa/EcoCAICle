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

from internal_api.yolo_detector import DetectorSettings, detect_person, prepare_qwen_image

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
    def test_disabled_is_a_detector_error_without_calling_detector(self):
        opener = detector_opener(payload([det()]))
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", DetectorSettings(enabled=False), opener=opener)
        self.assertEqual(result.status, "detector_error")
        self.assertIs(result.image_bytes, original)
        self.assertEqual(opener.calls, [])

    def test_default_settings_enable_fail_closed_crop_mode(self):
        settings = DetectorSettings.from_env({})
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.mode, "crop")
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
        self.assertEqual(fallback.mode, "crop")
        self.assertEqual(fallback.padding, 0.10)
        self.assertEqual(fallback.timeout_seconds, 2.0)


class ShadowModeTest(unittest.TestCase):
    def test_crop_calls_detector_and_sends_crop(self):
        opener = detector_opener(payload([det(0.9)]))
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", SHADOW, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.reason, "single_eligible_detection")
        self.assertNotEqual(result.image_bytes, original)
        self.assertEqual(len(opener.calls), 1)
        self.assertEqual(opener.calls[0]["content_type"], "image/jpeg")
        self.assertEqual(opener.calls[0]["timeout"], 2.0)


class CropModeTest(unittest.TestCase):
    def test_single_eligible_detection_produces_padded_jpeg_without_upscaling(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det(0.9, (50.0, 20.0, 150.0, 80.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)

        self.assertEqual(result.status, "crop")
        self.assertTrue(result.cropped)
        self.assertEqual(result.mime_type, "image/jpeg")
        self.assertEqual(result.crop_box, (40, 14, 160, 86))
        self.assertEqual(result.crop_dimensions, (120, 72))
        self.assertEqual(result.qwen_input_dimensions, (120, 72))
        with Image.open(io.BytesIO(result.image_bytes)) as cropped:
            self.assertEqual(cropped.size, (120, 72))
            self.assertEqual(cropped.format, "JPEG")
        self.assertEqual(result.qwen_input_source, "yolo_crop_resized")
        self.assertEqual(Image.open(io.BytesIO(original)).size, (200, 100))

    def test_landscape_crop_is_resized_to_768_and_preserves_aspect_ratio(self):
        original = jpeg_bytes(1600, 900)
        box = (200.0, 200.0, 1400.0, 700.0)
        result = prepare_qwen_image(original, "image/jpeg", ON,
                                    opener=detector_opener(payload([det(0.9, box)], width=1600, height=900)))
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.qwen_input_dimensions, (768, 320))
        with Image.open(io.BytesIO(result.image_bytes)) as encoded:
            self.assertEqual(encoded.format, "JPEG")
            self.assertEqual(encoded.size, (768, 320))

    def test_portrait_crop_is_resized_to_768_and_preserves_aspect_ratio(self):
        original = jpeg_bytes(900, 1600)
        box = (200.0, 200.0, 700.0, 1400.0)
        result = prepare_qwen_image(original, "image/jpeg", ON,
                                    opener=detector_opener(payload([det(0.9, box)], width=900, height=1600)))
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.qwen_input_dimensions, (320, 768))
        with Image.open(io.BytesIO(result.image_bytes)) as encoded:
            self.assertEqual(encoded.format, "JPEG")
            self.assertEqual(encoded.size, (320, 768))

    def test_padding_is_clamped_at_image_edges(self):
        original = jpeg_bytes(200, 100)
        # Box center (80, 50) is in the scan zone; the padded box is clamped at the top-left edge.
        opener = detector_opener(payload([det(0.95, (0.0, 0.0, 160.0, 100.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.crop_box[0:2], (0, 0))

    def test_png_original_is_supported(self):
        original = jpeg_bytes(200, 100, fmt="PNG")
        opener = detector_opener(payload([det(0.8)]))
        result = prepare_qwen_image(original, "image/png", ON, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(opener.calls[0]["content_type"], "image/png")

    def test_size_mismatch_is_detector_error(self):
        original = jpeg_bytes(200, 100)
        opener = detector_opener(payload([det()], width=300, height=100))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "detector_error")
        self.assertEqual(result.reason, "size_mismatch")
        self.assertIs(result.image_bytes, original)


class FallbackTest(unittest.TestCase):
    def assert_fallback(self, result, reason, original):
        self.assertIn(result.status, {"rejected", "detector_error"})
        self.assertEqual(result.reason, reason)
        self.assertIs(result.image_bytes, original)
        self.assertEqual(result.mime_type, "image/jpeg")

    def test_zero_detections_sends_original(self):
        original = jpeg_bytes()
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=detector_opener(payload([])))
        self.assert_fallback(result, "zero_detections", original)

    def test_multiple_detections_send_original(self):
        original = jpeg_bytes()
        # Both boxes have centers inside the scan zone, so neither can be chosen.
        opener = detector_opener(payload([det(0.9), det(0.8, (60.0, 30.0, 80.0, 50.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assert_fallback(result, "multiple_in_scan_zone", original)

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
        self.assertEqual(result.status, "detector_error")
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
        self.assertEqual(result.status, "detector_error")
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
        opener = detector_opener(payload([det(0.9, (40.0, 10.0, 90.0, 60.0)), det(0.8, (100.0, 10.0, 150.0, 60.0))]))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.reason, "multiple_in_scan_zone")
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


PERSON = DetectorSettings(enabled=False, person_url="http://127.0.0.1:8002/detect-person")

# Exact detector output from audit request 2bb62dcf-f826-433e-afca-a40ec35375fa (1280x720).
KEYBOARD_BOX = (0.4456634521484375, 491.0340576171875, 248.9266815185547, 720.0)


class ScanZoneTest(unittest.TestCase):
    def test_off_center_keyboard_at_lower_left_edge_never_crops(self):
        original = jpeg_bytes(1280, 720)
        opener = detector_opener(payload([det(0.8139752149581909, KEYBOARD_BOX)], width=1280, height=720))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.reason, "outside_scan_zone")
        self.assertIs(result.image_bytes, original)
        self.assertEqual(len(result.detections), 1)

    def test_central_object_is_accepted_for_crop(self):
        original = jpeg_bytes(1280, 720)
        central = (480.0, 200.0, 800.0, 520.0)  # center (640, 360) = frame middle
        opener = detector_opener(payload([det(0.9, central)], width=1280, height=720))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.reason, "single_eligible_detection")

    def test_central_object_still_crops_when_an_off_center_box_is_also_present(self):
        original = jpeg_bytes(1280, 720)
        central = (480.0, 200.0, 800.0, 520.0)
        opener = detector_opener(payload([det(0.9, central), det(0.95, KEYBOARD_BOX)], width=1280, height=720))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "crop")
        self.assertEqual(result.detection_count, 2)
        self.assertEqual(result.crop_box[0] <= 480 and result.crop_box[2] >= 800, True)

    def test_multiple_central_eligible_detections_send_original(self):
        original = jpeg_bytes(1280, 720)
        opener = detector_opener(payload([det(0.9, (480.0, 200.0, 640.0, 400.0)),
                                          det(0.85, (700.0, 300.0, 800.0, 500.0))], width=1280, height=720))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.status, "rejected")
        self.assertEqual(result.reason, "multiple_in_scan_zone")
        self.assertIs(result.image_bytes, original)

    def test_central_box_below_threshold_is_ineligible_not_outside_zone(self):
        original = jpeg_bytes(1280, 720)
        opener = detector_opener(payload([det(0.3, (480.0, 200.0, 800.0, 520.0))], width=1280, height=720))
        result = prepare_qwen_image(original, "image/jpeg", ON, opener=opener)
        self.assertEqual(result.reason, "ineligible_detection")
        self.assertIs(result.image_bytes, original)

    def test_zone_boundaries_are_inclusive_on_200x100(self):
        # Box centers (x, y) in original pixels on a 200x100 frame; zone x 0.20-0.80, y 0.15-0.85.
        included = {
            "x low edge 0.20": (35.0, 45.0, 45.0, 55.0),    # center x = 40 -> 0.20
            "x high edge 0.80": (155.0, 45.0, 165.0, 55.0),  # center x = 160 -> 0.80
            "y low edge 0.15": (45.0, 10.0, 55.0, 20.0),    # center y = 15 -> 0.15
            "y high edge 0.85": (45.0, 80.0, 55.0, 90.0),   # center y = 85 -> 0.85
        }
        excluded = {
            "x just below 0.20": (33.0, 45.0, 43.0, 55.0),  # center x = 38 -> 0.19
            "x just above 0.80": (157.0, 45.0, 167.0, 55.0),  # center x = 162 -> 0.81
            "y just below 0.15": (45.0, 5.0, 55.0, 15.0),   # center y = 10 -> 0.10
            "y just above 0.85": (45.0, 81.0, 55.0, 91.0),  # center y = 86 -> 0.86
        }
        for name, box in included.items():
            with self.subTest(name=name):
                original = jpeg_bytes(200, 100)
                result = prepare_qwen_image(original, "image/jpeg", ON,
                                            opener=detector_opener(payload([det(0.9, box)])))
                self.assertEqual(result.status, "crop")
        for name, box in excluded.items():
            with self.subTest(name=name):
                original = jpeg_bytes(200, 100)
                result = prepare_qwen_image(original, "image/jpeg", ON,
                                            opener=detector_opener(payload([det(0.9, box)])))
                self.assertEqual(result.status, "rejected")
                self.assertEqual(result.reason, "outside_scan_zone")
                self.assertIs(result.image_bytes, original)

    def test_default_scan_zone_and_crop_default_are_unchanged(self):
        from internal_api.yolo_detector import DEFAULT_SCAN_ZONE
        settings = DetectorSettings()
        self.assertEqual(settings.scan_zone, DEFAULT_SCAN_ZONE)
        self.assertEqual(DEFAULT_SCAN_ZONE, ((0.20, 0.80), (0.15, 0.85)))
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.mode, "crop")


class PersonDetectionTest(unittest.TestCase):
    def test_confident_person_returns_true_and_uses_person_route(self):
        opener = detector_opener(payload([det(0.9)]))
        self.assertTrue(detect_person(jpeg_bytes(), "image/jpeg", PERSON, opener=opener))
        self.assertEqual(opener.calls[0]["url"], "http://127.0.0.1:8002/detect-person")

    def test_person_at_threshold_counts(self):
        self.assertTrue(detect_person(jpeg_bytes(), "image/jpeg", PERSON,
                                      opener=detector_opener(payload([det(0.5)]))))

    def test_low_confidence_person_returns_false(self):
        self.assertFalse(detect_person(jpeg_bytes(), "image/jpeg", PERSON,
                                       opener=detector_opener(payload([det(0.3)]))))

    def test_no_detections_returns_false(self):
        self.assertFalse(detect_person(jpeg_bytes(), "image/jpeg", PERSON, opener=detector_opener(payload([]))))

    def test_disabled_when_no_person_url_and_never_calls(self):
        opener = detector_opener(payload([det(0.9)]))
        self.assertIsNone(detect_person(jpeg_bytes(), "image/jpeg", DetectorSettings(enabled=False), opener=opener))
        self.assertEqual(opener.calls, [])

    def test_detector_failure_returns_none_without_raising(self):
        self.assertIsNone(detect_person(jpeg_bytes(), "image/jpeg", PERSON,
                                        opener=detector_opener(error=socket.timeout())))

    def test_unsupported_mime_returns_none(self):
        opener = detector_opener(payload([det(0.9)]))
        self.assertIsNone(detect_person(jpeg_bytes(fmt="PNG"), "image/webp", PERSON, opener=opener))
        self.assertEqual(opener.calls, [])


if __name__ == "__main__":
    unittest.main()
