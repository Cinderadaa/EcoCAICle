import base64
import io
import json
import unittest
from urllib.error import HTTPError, URLError
from unittest.mock import patch

from PIL import Image

from internal_api.azure_tags import (
    AzureErrorDiagnostic,
    AzureTagsClient,
    AzureTagsError,
    crop_image_to_scan_zone,
    redact_response,
    redacted_chat_completions_url,
    validate_classification_response,
)


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.payload


def valid_classification(**overrides):
    payload = {
        "object_name_th": "ขวดแก้ว",
        "waste_category": "glass",
        "material_subtype": "glass",
        "medicine_remaining": "unknown",
        "visible_object_detected": True,
        "classification_reason": "",
        "visible_condition": "clean_dry",
        "confidence": 0.94,
        "top_candidates": [
            {"object_name_th": "ขวดแก้ว", "waste_category": "glass", "material_subtype": "glass", "confidence": 0.94},
            {"object_name_th": "ขวดพลาสติก", "waste_category": "pet_bottle", "material_subtype": "pet_bottle", "confidence": 0.04},
            {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.02},
        ],
        "has_food_scraps": False,
        "has_liquid": False,
    }
    payload.update(overrides)
    return payload


def completion_payload(payload):
    return {"choices": [{"message": {"content": json.dumps(payload)}}]}


class AzureTagsClientTests(unittest.TestCase):
    def test_deployment_gets_fixed_chat_completions_path(self):
        captured = {}

        def fake_urlopen(request, timeout):
            captured["request"] = request
            return FakeResponse(completion_payload(valid_classification()))

        with patch("internal_api.azure_tags.urllib.request.urlopen", fake_urlopen):
            AzureTagsClient(
                endpoint="https://vision.example.test",
                api_key="secret-value",
                api_version="2024-08-01-preview",
                deployment="waste-vision",
            ).analyze(b"jpeg-bytes", "image/jpeg")

        self.assertIn("/openai/deployments/waste-vision/chat/completions?", captured["request"].full_url)

    def test_client_posts_base64_image_with_api_key_header(self):
        captured = {}
        response = FakeResponse(completion_payload(valid_classification()))

        def fake_urlopen(request, timeout):
            captured["request"] = request
            captured["timeout"] = timeout
            return response

        with patch("internal_api.azure_tags.urllib.request.urlopen", fake_urlopen):
            result = AzureTagsClient(
                endpoint="https://vision.example.test",
                api_key="secret-value",
                api_version="2024-08-01-preview",
                deployment="waste-vision",
            ).analyze(b"jpeg-bytes", "image/jpeg")

        request = captured["request"]
        self.assertEqual(result["waste_category"], "glass")
        self.assertEqual(request.get_header("Api-key"), "secret-value")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertIn("api-version=2024-08-01-preview", request.full_url)
        body = json.loads(request.data.decode("utf-8"))
        self.assertEqual(body["response_format"], {"type": "json_object"})
        system_prompt = body["messages"][0]["content"]
        self.assertIn("transparent bag, pouch, or wrapper", system_prompt)
        self.assertIn("classify the contained item as the main object", system_prompt)
        self.assertIn("Never classify that surrounding bag or wrapper as the waste item", system_prompt)
        self.assertIn('return waste_category="unknown" and material_subtype="unknown"', system_prompt)
        self.assertIn("All top_candidates must refer to the contained item, not its packaging", system_prompt)
        image_url = body["messages"][1]["content"][1]["image_url"]["url"]
        self.assertEqual(image_url, f"data:image/jpeg;base64,{base64.b64encode(b'jpeg-bytes').decode('ascii')}")
        self.assertEqual(captured["timeout"], 60)

    def test_http_error_exposes_redacted_azure_diagnostics(self):
        error_body = {
            "error": {
                "code": "Forbidden",
                "message": (
                    "Access denied due to Virtual Network/Firewall rules; "
                    "api-key=secret-value; https://vision.example.test/path?sig=private-query; "
                    "deployment=waste-vision"
                ),
            }
        }

        def fake_urlopen(request, timeout):
            raise HTTPError(
                request.full_url,
                403,
                "Forbidden",
                {
                    "apim-request-id": "azure-request-123",
                    "x-ms-correlation-request-id": "azure-correlation-456",
                },
                io.BytesIO(json.dumps(error_body).encode("utf-8")),
            )

        client = AzureTagsClient(
            endpoint="https://vision.example.test?sig=endpoint-query-secret",
            api_key="secret-value",
            api_version="2024-08-01-preview",
            deployment="waste-vision",
        )
        with patch("internal_api.azure_tags.urllib.request.urlopen", fake_urlopen):
            with self.assertRaises(AzureTagsError) as raised:
                client.analyze(b"jpeg-bytes", "image/jpeg")

        diagnostic = raised.exception.diagnostic
        self.assertIsInstance(diagnostic, AzureErrorDiagnostic)
        self.assertEqual(diagnostic.status_code, 403)
        self.assertEqual(diagnostic.request_id, "azure-request-123")
        self.assertEqual(diagnostic.correlation_id, "azure-correlation-456")
        self.assertEqual(diagnostic.error_code, "Forbidden")
        self.assertIn("Virtual Network/Firewall rules", diagnostic.error_message)
        for secret in ("secret-value", "vision.example.test", "private-query", "endpoint-query-secret", "waste-vision"):
            self.assertNotIn(secret, diagnostic.error_message)
        self.assertNotIn("secret-value", str(raised.exception))

    def test_http_statuses_preserve_azure_status_code_and_error_code(self):
        client = AzureTagsClient(
            endpoint="https://vision.example.test",
            api_key="secret-value",
            api_version="2024-08-01-preview",
            deployment="waste-vision",
        )
        for status, error_code in (
            (401, "Unauthorized"),
            (403, "Forbidden"),
            (404, "DeploymentNotFound"),
            (429, "RateLimitExceeded"),
        ):
            with self.subTest(status=status):
                body = json.dumps({"error": {"code": error_code, "message": "safe diagnostic"}}).encode("utf-8")

                def fake_urlopen(request, timeout):
                    raise HTTPError(
                        request.full_url,
                        status,
                        "Azure error",
                        {"apim-request-id": f"azure-request-{status}"},
                        io.BytesIO(body),
                    )

                with patch("internal_api.azure_tags.urllib.request.urlopen", fake_urlopen):
                    with self.assertRaises(AzureTagsError) as raised:
                        client.analyze(b"jpeg-bytes", "image/jpeg")

                diagnostic = raised.exception.diagnostic
                self.assertEqual(diagnostic.status_code, status)
                self.assertEqual(diagnostic.request_id, f"azure-request-{status}")
                self.assertEqual(diagnostic.error_code, error_code)
                self.assertEqual(diagnostic.error_message, "safe diagnostic")

    def test_url_error_preserves_safe_network_reason(self):
        client = AzureTagsClient(
            endpoint="https://vision.example.test?sig=endpoint-query-secret",
            api_key="secret-value",
            api_version="2024-08-01-preview",
            deployment="waste-vision",
        )
        with patch(
            "internal_api.azure_tags.urllib.request.urlopen",
            side_effect=URLError(OSError(
                "Temporary failure api-key=secret-value at "
                "https://vision.example.test/openai?sig=private-query"
            )),
        ):
            with self.assertRaises(AzureTagsError) as raised:
                client.analyze(b"jpeg-bytes", "image/jpeg")

        self.assertEqual(raised.exception.diagnostic.error_code, "NetworkError")
        self.assertIn("Temporary failure", raised.exception.diagnostic.error_message)
        for secret in ("secret-value", "vision.example.test", "private-query", "endpoint-query-secret"):
            self.assertNotIn(secret, raised.exception.diagnostic.error_message)

    def test_redacted_chat_completions_url_hides_host_deployment_and_query(self):
        result = redacted_chat_completions_url(
            "https://vision.example.test?sig=private-query",
            "waste-vision",
            "2024-08-01-preview",
        )

        self.assertEqual(
            result,
            "https://<redacted-host>/openai/deployments/<redacted-deployment>/chat/completions?api-version=<redacted>",
        )
        for secret in ("vision.example.test", "private-query", "waste-vision", "2024-08-01-preview"):
            self.assertNotIn(secret, result)

    def test_central_crop_stays_in_memory_and_uses_scan_zone_dimensions(self):
        source = io.BytesIO()
        Image.new("RGB", (1280, 720), color=(20, 40, 60)).save(source, format="JPEG")

        cropped = crop_image_to_scan_zone(source.getvalue(), "image/jpeg")

        self.assertEqual(cropped.mime_type, "image/jpeg")
        with Image.open(io.BytesIO(cropped.image_bytes)) as cropped_image:
            self.assertEqual(cropped_image.size, (768, 504))
        self.assertEqual(
            (cropped.original_width, cropped.original_height, cropped.left, cropped.top, cropped.width, cropped.height),
            (1280, 720, 256, 108, 768, 504),
        )
        self.assertIsInstance(cropped.image_bytes, bytes)

    def test_raw_response_redacts_secret_like_fields(self):
        result = redact_response({
            "waste_category": "glass",
            "apiKey": "do-not-return",
            "nested": {"authorization": "Bearer do-not-return"},
        })

        self.assertEqual(result["waste_category"], "glass")
        self.assertEqual(result["apiKey"], "[REDACTED]")
        self.assertEqual(result["nested"]["authorization"], "[REDACTED]")


class ValidateClassificationResponseTests(unittest.TestCase):
    def test_valid_payload_passes_and_normalizes(self):
        result = validate_classification_response(valid_classification())

        self.assertEqual(result["waste_category"], "glass")
        self.assertEqual(result["material_subtype"], "glass")
        self.assertEqual(result["confidence"], 0.94)
        self.assertEqual(result["medicine_remaining"], "unknown")
        self.assertTrue(result["visible_object_detected"])
        self.assertEqual(len(result["top_candidates"]), 3)
        self.assertEqual(result["raw_response"]["waste_category"], "glass")

    def test_visible_object_detected_false_parses_without_error(self):
        payload = valid_classification(
            visible_object_detected=False,
            classification_reason="no_object_visible",
            waste_category="unknown",
            material_subtype="unknown",
            confidence=0.1,
            top_candidates=[
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.1},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.05},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.02},
            ],
        )
        result = validate_classification_response(payload)
        self.assertFalse(result["visible_object_detected"])

    def test_missing_required_field_fails_closed(self):
        payload = valid_classification()
        del payload["classification_reason"]
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_bad_medicine_remaining_enum_fails_closed(self):
        payload = valid_classification(medicine_remaining="maybe")
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_medicine_blister_pack_requires_medicine_remaining(self):
        payload = valid_classification(material_subtype="medicine_blister_pack", waste_category="hazardous")
        del payload["medicine_remaining"]
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_top_level_confidence_out_of_range_fails_closed(self):
        payload = valid_classification(confidence=1.5)
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_candidate_confidence_out_of_range_fails_closed(self):
        payload = valid_classification()
        payload["top_candidates"][0]["confidence"] = -0.1
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_top_candidates_not_exactly_three_fails_closed(self):
        payload = valid_classification()
        payload["top_candidates"] = payload["top_candidates"][:2]
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_candidate_invalid_waste_category_fails_closed(self):
        payload = valid_classification()
        payload["top_candidates"][0]["waste_category"] = "not-a-real-category"
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_wrong_typed_has_liquid_fails_closed(self):
        payload = valid_classification(has_liquid="no")
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_wrong_typed_visible_object_detected_fails_closed(self):
        payload = valid_classification(visible_object_detected="true")
        with self.assertRaises(AzureTagsError):
            validate_classification_response(payload)

    def test_non_mapping_response_fails_closed(self):
        with self.assertRaises(AzureTagsError):
            validate_classification_response(["not", "a", "dict"])


if __name__ == "__main__":
    unittest.main()
