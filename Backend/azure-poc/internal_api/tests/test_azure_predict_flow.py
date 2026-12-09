import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import UploadFile
from PIL import Image

from internal_api import app
from internal_api.azure_tags import AzureErrorDiagnostic, AzureTagsError
from internal_api.inference_storage import InferenceStorage, StorageConfig
from internal_api.mapping_config import load_location_config
from internal_api.mapping_service import MappingService
from internal_api.scan_history import ScanHistoryService


ROOT = Path(__file__).resolve().parents[2]
FIXTURE = ROOT / "internal_api" / "tests" / "fixtures" / "09f5ffc8-9339-4d50-99d7-d7909ce1a0a2.jpg"


def classification(**overrides):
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


class FakeAzureClient:
    """Stands in for AzureTagsClient.analyze: returns a dict, or raises."""

    def __init__(self, result):
        self.result = result
        self.calls = []

    def analyze(self, image_bytes, mime_type):
        self.calls.append((image_bytes, mime_type))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class AzurePredictFlowTests(unittest.TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        config = load_location_config(
            location_id="ICT-001",
            config_dir=ROOT / "internal_api" / "config" / "locations",
        )
        self.storage = InferenceStorage(StorageConfig(root=Path(self.tempdir.name)))
        self.request = SimpleNamespace(
            state=SimpleNamespace(request_id="azure-flow-test"),
            headers={},
        )
        self.config_patch = patch.multiple(
            app,
            PHASE4_STORAGE=self.storage,
            MAPPING_CONFIG=config,
            MAPPING_SERVICE=MappingService(config),
            SQLITE_READY=False,
        )
        self.config_patch.start()

    def tearDown(self):
        self.config_patch.stop()
        self.tempdir.cleanup()

    def upload(self):
        return UploadFile(
            file=io.BytesIO(FIXTURE.read_bytes()),
            filename="test.jpg",
            headers={"content-type": "image/jpeg"},
        )

    def run_predict(self, result):
        client = FakeAzureClient(result)
        self.last_client = client
        with patch.object(app, "AZURE_TAGS_CLIENT", client):
            response = asyncio.run(app.predict(self.request, self.upload()))
        self.assertEqual(len(client.calls), 1)
        self.assertEqual(client.calls[0][1], "image/jpeg")
        return response

    def test_glass_bottle_maps_to_bin_five(self):
        response = self.run_predict(classification())

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "confirmed")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 5)
        self.assertEqual(response["mappedBin"]["nameTh"], "ขวดแก้ว")
        self.assertEqual(response["prediction"]["wasteType"], "glass")
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B05")
        self.assertEqual(response["mappedBin"]["imageUrl"], "/glass.png")
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/5.png")
        self.assertEqual(response["disposal"]["state"], "ready")
        with Image.open(io.BytesIO(self.last_client.calls[0][0])) as azure_image:
            self.assertEqual(azure_image.size, (768, 504))
        history = json.loads(self.storage.inference_log_path.read_text(encoding="utf-8"))
        self.assertEqual(history["azure_input_source"], "central_crop")
        self.assertEqual((self.storage.config.root / history["image_path"]).read_bytes(), FIXTURE.read_bytes())
        self.assertEqual(history["waste_category"], "glass")
        self.assertEqual(history["bin_number"], 5)
        scans = ScanHistoryService(self.storage).list_scans()
        self.assertEqual(scans["items"][0]["bin_number"], 5)

    def test_pet_bottle_maps_from_backend_contract_with_config_image(self):
        response = self.run_predict(classification(
            object_name_th="ขวดพลาสติก",
            waste_category="pet_bottle",
            material_subtype="pet_bottle",
            confidence=0.91,
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["mappedBin"]["number"], 2)
        self.assertEqual(response["mappedBin"]["nameTh"], "ขวดพลาสติก PET")
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B02")
        self.assertEqual(response["mappedBin"]["imageUrl"], "/pet_bottle.png")
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/2.png")
        self.assertEqual(response["disposal"]["state"], "ready")
        self.assertEqual(response["disposal"]["bin"], response["mappedBin"])

    def test_confirmed_pet_bottle_with_empty_signals_maps_to_bin_two_when_condition_is_unknown(self):
        response = self.run_predict(classification(
            object_name_th="ขวดน้ำ",
            waste_category="pet_bottle",
            material_subtype="pet_bottle",
            visible_condition="unknown",
            confidence=0.86,
            has_food_scraps=False,
            has_liquid=False,
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "confirmed")
        self.assertEqual(response["visible_condition"], "unknown")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B02")
        self.assertEqual(response["mappedBin"]["number"], 2)
        self.assertEqual(response["disposal"]["state"], "ready")
        self.assertFalse(response["disposal"]["preparation"]["required"])

    def test_confirmed_glass_with_empty_signals_maps_to_bin_five_when_condition_is_unknown(self):
        response = self.run_predict(classification(
            visible_condition="unknown",
            has_food_scraps=False,
            has_liquid=False,
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "confirmed")
        self.assertEqual(response["mappedBin"]["number"], 5)
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/5.png")
        self.assertEqual(response["disposal"]["state"], "ready")
        self.assertFalse(response["disposal"]["preparation"]["required"])

    def test_pet_bottle_with_liquid_and_unknown_condition_requires_emptying_before_rescan(self):
        response = self.run_predict(classification(
            object_name_th="ขวดน้ำ",
            waste_category="pet_bottle",
            material_subtype="pet_bottle",
            visible_condition="unknown",
            confidence=0.86,
            has_food_scraps=False,
            has_liquid=True,
        ))

        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 2)
        self.assertEqual(response["disposal"]["state"], "preparation_required")
        self.assertEqual(response["disposal"]["action_required"], "empty_container")
        self.assertEqual(response["disposal"]["instruction_th"], "กรุณาเทน้ำออกก่อน แล้วสแกนอีกครั้ง")
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/2.png")

    def test_pet_bottle_food_scraps_or_explicit_contamination_uses_configured_preparation(self):
        scenarios = (
            ("food-scraps", {"visible_condition": "unknown", "has_food_scraps": True, "has_liquid": False}),
            ("explicit-contamination", {
                "visible_condition": "food_or_liquid_contaminated",
                "has_food_scraps": False,
                "has_liquid": False,
            }),
        )
        for index, (name, signals) in enumerate(scenarios):
            with self.subTest(scenario=name):
                self.request.state.request_id = f"azure-pet-preparation-{index}"
                response = self.run_predict(classification(
                    object_name_th="ขวดน้ำ",
                    waste_category="pet_bottle",
                    material_subtype="pet_bottle",
                    confidence=0.86,
                    **signals,
                ))

                self.assertFalse(response["mapping_fallback"])
                self.assertEqual(response["mappedBin"]["number"], 2)
                self.assertEqual(response["disposal"]["state"], "preparation_required")
                self.assertEqual(response["disposal"]["action_required"], "empty_container")
                self.assertIn("แยกเศษอาหาร", response["disposal"]["instruction_th"])
                self.assertIn("สแกนอีกครั้ง", response["disposal"]["instruction_th"])

    def test_low_confidence_or_non_pet_category_never_maps_to_bin_two(self):
        scenarios = (
            ("low-confidence-pet", {
                "waste_category": "pet_bottle",
                "material_subtype": "pet_bottle",
                "visible_condition": "unknown",
                "confidence": 0.65,
                "has_food_scraps": False,
                "has_liquid": False,
            }),
            ("non-pet-category", {
                "waste_category": "plastic",
                "material_subtype": "pet_bottle",
                "visible_condition": "unknown",
                "confidence": 0.9,
                "has_food_scraps": False,
                "has_liquid": False,
            }),
        )
        for index, (name, prediction) in enumerate(scenarios):
            with self.subTest(scenario=name):
                self.request.state.request_id = f"azure-pet-no-bin-two-{index}"
                response = self.run_predict(classification(
                    object_name_th="ขวด",
                    **prediction,
                ))
                self.assertNotEqual(response.get("bin_number"), 2)
                self.assertNotEqual((response.get("mappedBin") or {}).get("id"), "ICT-001-B02")

    def test_unknown_category_returns_no_bin_without_bin_one_fallback(self):
        response = self.run_predict(classification(
            object_name_th="ของเล่นในถุงใส",
            waste_category="unknown",
            material_subtype="unknown",
            classification_reason="unsupported_product_in_transparent_packaging",
            confidence=0.3,
            top_candidates=[
                {"object_name_th": "ของเล่นในถุงใส", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.3},
                {"object_name_th": "ของเล่นในถุงใส", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.2},
                {"object_name_th": "ของเล่นในถุงใส", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.1},
            ],
        ))

        self.assertEqual(response["status"], "unknown")
        self.assertEqual(response["classification_status"], "unknown")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["prediction"]["object_name_th"], "ของเล่นในถุงใส")
        self.assertIsNone(response["mappedBin"])
        self.assertIsNone(response["bin_number"])
        self.assertEqual(response["disposal"]["state"], "unavailable")
        self.assertEqual(response["disposal"]["message_th"], "ยังไม่สามารถระบุถังได้")

    def test_glass_with_no_liquid_or_food_scraps_keeps_bin_five(self):
        response = self.run_predict(classification(
            object_name_th="ขวดแก้ว",
            waste_category="glass",
            material_subtype="glass",
            visible_condition="unknown",
            confidence=0.94,
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "confirmed")
        self.assertEqual(response["mapping_reason"], "glass_no_liquid_or_food_scraps")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 5)

    def test_unclear_category_and_rigid_subtype_routes_to_general_waste(self):
        response = self.run_predict(classification(
            object_name_th="ขวดเครื่องดื่ม",
            waste_category="general",
            material_subtype="rigid_plastic",
            visible_condition="clean_dry",
            confidence=0.94,
            top_candidates=[
                {"object_name_th": "ขวดเครื่องดื่ม", "waste_category": "general", "material_subtype": "rigid_plastic", "confidence": 0.94},
                {"object_name_th": "ขยะพลาสติก", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.04},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.02},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "confirmed")
        self.assertEqual(response["mapping_reason"], "category_subtype_mismatch")
        self.assertTrue(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 1)
        self.assertEqual(response["disposal"]["state"], "ready")

    def test_actual_general_rigid_plastic_unknown_condition_maps_to_bin_one(self):
        raw_candidates = [
            {"object_name_th": "กระปุกพลาสติก", "waste_category": "general", "material_subtype": "rigid_plastic", "confidence": 0.86},
            {"object_name_th": "ขวดพลาสติกแข็ง", "waste_category": "general", "material_subtype": "rigid_plastic", "confidence": 0.78},
            {"object_name_th": "ภาชนะพลาสติกทั่วไป", "waste_category": "general", "material_subtype": "rigid_plastic", "confidence": 0.70},
        ]
        response = self.run_predict(classification(
            object_name_th="กระปุกพลาสติก",
            waste_category="general",
            material_subtype="rigid_plastic",
            visible_condition="unknown",
            confidence=0.86,
            classification_reason="visible_object_classified",
            top_candidates=raw_candidates,
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "confirmed")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mapping_reason"], "general_waste")
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B01")
        self.assertEqual(response["mappedBin"]["number"], 1)
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/1.png")
        self.assertEqual(response["disposal"]["state"], "ready")
        self.assertEqual(response["azure_raw_response"]["waste_category"], "general")
        history = json.loads(self.storage.inference_log_path.read_text(encoding="utf-8"))
        self.assertEqual(history["mapping_reason"], "general_waste")
        self.assertEqual(history["bin_id"], "ICT-001-B01")

    def test_legacy_mapping_service_preserves_default_fallback_behavior(self):
        decision = app.MAPPING_SERVICE.resolve(
            location_id="ICT-001",
            waste_category="general",
            material_subtype="rigid_plastic",
            confidence=0.94,
            visible_condition="unknown",
        )

        self.assertEqual(decision.bin_number, 1)
        self.assertTrue(decision.mapping_fallback)

    def test_low_confidence_known_classification_returns_bin_one_fallback(self):
        response = self.run_predict(classification(
            object_name_th="ถุงผ้าแบบรูดเชือก",
            waste_category="general",
            material_subtype="general",
            visible_condition="unknown",
            confidence=0.63,
            top_candidates=[
                {"object_name_th": "ถุงผ้าแบบรูดเชือก", "waste_category": "general", "material_subtype": "general", "confidence": 0.63},
                {"object_name_th": "ขวดแก้ว", "waste_category": "glass", "material_subtype": "glass", "confidence": 0.25},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.12},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "low_confidence")
        self.assertTrue(response["mapping_fallback"])
        self.assertEqual(response["mapping_reason"], "low_confidence_fallback")
        self.assertEqual(response["mappedBin"]["number"], 1)
        self.assertEqual(response["disposal"]["state"], "ready")

    def test_invalid_classification_json_returns_api_error_without_bin_one_fallback(self):
        malformed = classification()
        del malformed["waste_category"]
        response = self.run_predict(malformed)

        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.body and json.loads(response.body)["status"], "api_error")
        self.assertIsNone(json.loads(response.body)["bin_number"])

    def test_timeout_returns_api_error_without_bin_one_fallback(self):
        response = self.run_predict(AzureTagsError("Azure OpenAI request failed"))

        body = json.loads(response.body)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(body["status"], "api_error")
        self.assertIsNone(body["bin_number"])
        self.assertFalse(body["mapping_fallback"])

    def test_api_failure_logs_provider_diagnostics_but_keeps_response_generic(self):
        diagnostic = AzureErrorDiagnostic(
            status_code=403,
            request_id="azure-request-123",
            correlation_id="azure-correlation-456",
            error_code="Forbidden",
            error_message="Access denied due to Virtual Network/Firewall rules.",
        )
        error = AzureTagsError(
            "Azure OpenAI request failed with HTTP 403",
            diagnostic=diagnostic,
        )

        with self.assertLogs(app.LOGGER, level="WARNING") as captured:
            response = self.run_predict(error)

        body = json.loads(response.body)
        log_text = "\n".join(captured.output)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(body["status"], "api_error")
        self.assertIsNone(body["bin_number"])
        self.assertEqual(body["detail"]["error_code"], "azure_network_denied")
        self.assertIn("azure_status_code=403", log_text)
        self.assertIn("azure_request_id=azure-request-123", log_text)
        self.assertIn("azure_correlation_id=azure-correlation-456", log_text)
        self.assertIn("azure_error_code=Forbidden", log_text)
        self.assertIn("Virtual Network/Firewall rules", log_text)
        self.assertNotIn("Virtual Network/Firewall rules", response.body.decode("utf-8"))

    def test_http_statuses_return_safe_api_error_codes(self):
        cases = (
            (401, "Unauthorized", "Invalid API key", "azure_auth_failed"),
            (403, "Forbidden", "Access denied due to Virtual Network/Firewall rules", "azure_network_denied"),
            (403, "Forbidden", "Invalid API key", "azure_auth_failed"),
            (403, "Forbidden", "RBAC role assignment denied", "azure_access_denied"),
            (404, "DeploymentNotFound", "Deployment was not found", "azure_deployment_not_found"),
            (429, "RateLimitExceeded", "Too many requests", "azure_rate_limited"),
        )
        for status, provider_code, provider_message, safe_code in cases:
            with self.subTest(status=status, safe_code=safe_code):
                diagnostic = AzureErrorDiagnostic(
                    status_code=status,
                    request_id="azure-request-id",
                    correlation_id="azure-correlation-id",
                    error_code=provider_code,
                    error_message=provider_message,
                )
                with self.assertLogs(app.LOGGER, level="WARNING") as captured:
                    response = self.run_predict(
                        AzureTagsError(
                            f"Azure OpenAI request failed with HTTP {status}",
                            diagnostic=diagnostic,
                        )
                    )

                body = json.loads(response.body)
                log_text = "\n".join(captured.output)
                self.assertEqual(response.status_code, 502)
                self.assertEqual(body["detail"]["error_code"], safe_code)
                self.assertIn(f"azure_status_code={status}", log_text)
                self.assertIn(f"azure_error_code={provider_code}", log_text)
                self.assertIn(f"azure_error_message={provider_message}", log_text)
                self.assertNotIn(provider_message, response.body.decode("utf-8"))
                self.assertIsNone(body["bin_number"])
                self.assertFalse(body["mapping_fallback"])

    def test_transport_failure_returns_safe_network_error_code(self):
        diagnostic = AzureErrorDiagnostic(
            status_code=None,
            error_code="NetworkError",
            error_message="Temporary failure in name resolution",
        )
        with self.assertLogs(app.LOGGER, level="WARNING"):
            response = self.run_predict(
                AzureTagsError("Azure OpenAI request failed", diagnostic=diagnostic)
            )

        body = json.loads(response.body)
        self.assertEqual(response.status_code, 502)
        self.assertEqual(body["detail"]["error_code"], "azure_network_error")
        self.assertIsNone(body["bin_number"])
        self.assertFalse(body["mapping_fallback"])

    def test_azure_configuration_logs_only_presence_and_redacted_url(self):
        env = {
            "AZURE_OPENAI_ENDPOINT": "https://vision.example.test?sig=query-secret",
            "AZURE_OPENAI_API_KEY": "api-key-secret",
            "AZURE_OPENAI_DEPLOYMENT": "waste-vision",
            "AZURE_OPENAI_API_VERSION": "2024-08-01-preview",
        }
        with patch.dict("os.environ", env, clear=True), patch.multiple(
            app,
            AZURE_OPENAI_ENDPOINT=env["AZURE_OPENAI_ENDPOINT"],
            AZURE_OPENAI_API_KEY=env["AZURE_OPENAI_API_KEY"],
            AZURE_OPENAI_DEPLOYMENT=env["AZURE_OPENAI_DEPLOYMENT"],
            AZURE_OPENAI_API_VERSION=env["AZURE_OPENAI_API_VERSION"],
        ):
            with self.assertLogs(app.LOGGER, level="INFO") as captured:
                app._log_azure_configuration_diagnostics()

        log_text = "\n".join(captured.output)
        for name in env:
            self.assertIn(f"{name}=set", log_text)
        for secret in ("vision.example.test", "query-secret", "api-key-secret", "waste-vision", "2024-08-01-preview"):
            self.assertNotIn(secret, log_text)
        self.assertIn("<redacted-host>", log_text)
        self.assertIn("<redacted-deployment>", log_text)

    def test_no_object_visible_returns_no_bin(self):
        response = self.run_predict(classification(
            visible_object_detected=False,
            waste_category="unknown",
            material_subtype="unknown",
            confidence=0.1,
            classification_reason="no_object_visible",
            top_candidates=[
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.1},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.05},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.02},
            ],
        ))

        self.assertEqual(response["status"], "unknown")
        self.assertEqual(response["classification_status"], "no_object")
        self.assertIsNone(response["mappedBin"])
        self.assertFalse(response["mapping_fallback"])

    def test_contaminated_pet_bottle_requires_empty_container_and_keeps_bin_two(self):
        response = self.run_predict(classification(
            object_name_th="ขวดพลาสติก",
            waste_category="pet_bottle",
            material_subtype="pet_bottle",
            visible_condition="food_or_liquid_contaminated",
            confidence=0.9,
            has_liquid=True,
        ))

        self.assertEqual(response["classification_status"], "confirmed")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 2)
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B02")
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/2.png")
        self.assertEqual(response["disposal"]["state"], "preparation_required")
        self.assertEqual(response["disposal"]["action_required"], "empty_container")
        self.assertEqual(response["disposal"]["instruction_th"], "กรุณาเทน้ำออกก่อน แล้วสแกนอีกครั้ง")
        self.assertEqual(response["action_required"], "empty_container")
        self.assertEqual(response["preparation"]["steps"][1]["action_th"], "สแกนอีกครั้ง")
        self.assertNotEqual(response["disposal"]["state"], "ready")
        history = json.loads(self.storage.inference_log_path.read_text(encoding="utf-8"))
        self.assertEqual(history["disposal_state"], "preparation_required")
        self.assertEqual(history["action_required"], "empty_container")

    def test_contaminated_glass_requires_empty_container_and_keeps_bin_five(self):
        response = self.run_predict(classification(
            object_name_th="ขวดแก้ว",
            waste_category="glass",
            material_subtype="glass",
            visible_condition="unknown",
            confidence=0.94,
            has_liquid=True,
        ))

        self.assertEqual(response["classification_status"], "confirmed")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 5)
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B05")
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/5.png")
        self.assertEqual(response["disposal"]["state"], "preparation_required")
        self.assertEqual(response["disposal"]["action_required"], "empty_container")
        self.assertEqual(response["disposal"]["instruction_th"], "กรุณาเทน้ำออกก่อน แล้วสแกนอีกครั้ง")
        self.assertEqual(response["preparation"]["steps"][0]["action_th"], "เทน้ำออก")

    def test_glass_food_scraps_or_contamination_uses_preparation_flow(self):
        scenarios = (
            ("food-scraps", {"visible_condition": "unknown", "has_food_scraps": True, "has_liquid": False}),
            ("explicit-contamination", {
                "visible_condition": "food_or_liquid_contaminated",
                "has_food_scraps": False,
                "has_liquid": False,
            }),
        )
        for index, (name, signals) in enumerate(scenarios):
            with self.subTest(scenario=name):
                self.request.state.request_id = f"azure-glass-preparation-{index}"
                response = self.run_predict(classification(**signals))

                self.assertEqual(response["mappedBin"]["number"], 5)
                self.assertEqual(response["disposal"]["state"], "preparation_required")
                self.assertEqual(response["disposal"]["action_required"], "empty_container")
                self.assertTrue(response["preparation"]["required"])
                self.assertEqual(response["preparation"]["steps"][1]["action_th"], "สแกนอีกครั้ง")

    def test_clean_rdf_material_maps_to_bin_eight_from_rulebook(self):
        response = self.run_predict(classification(
            object_name_th="พลาสติกแข็ง",
            waste_category="fuel",
            material_subtype="rigid_plastic",
            visible_condition="clean_dry",
            confidence=0.9,
            top_candidates=[
                {"object_name_th": "พลาสติกแข็ง", "waste_category": "fuel", "material_subtype": "rigid_plastic", "confidence": 0.9},
                {"object_name_th": "ขวดพลาสติก PET", "waste_category": "pet_bottle", "material_subtype": "pet_bottle", "confidence": 0.06},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.04},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["mappedBin"]["number"], 8)
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B08")
        self.assertEqual(response["mappedBin"]["nameTh"], "ขยะเชื้อเพลิง")
        self.assertEqual(response["mappedBin"]["imageUrl"], "/fuel.png")
        self.assertEqual(response["mappedBin"]["stickerImageUrl"], "/New%20UI%20Mapping/8.png")
        self.assertEqual(response["disposal"]["mapping_reason"], "clean_dry_rigid_plastic_rdf")
        self.assertEqual(response["disposal"]["state"], "ready")

    def test_clean_plastic_rigid_subtype_routes_to_bin_eight(self):
        response = self.run_predict(classification(
            object_name_th="ภาชนะพลาสติกแข็ง",
            waste_category="plastic",
            material_subtype="rigid_plastic",
            visible_condition="clean_dry",
            confidence=0.9,
            top_candidates=[
                {"object_name_th": "ภาชนะพลาสติกแข็ง", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.9},
                {"object_name_th": "ซองขนม", "waste_category": "fuel", "material_subtype": "snack_sachet", "confidence": 0.06},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.04},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["mappedBin"]["id"], "ICT-001-B08")
        self.assertEqual(response["disposal"]["mapping_reason"], "clean_dry_rigid_plastic_rdf")

    def test_contaminated_rigid_plastic_keeps_bin_eight_and_requires_preparation(self):
        response = self.run_predict(classification(
            object_name_th="ภาชนะพลาสติกแข็ง",
            waste_category="plastic",
            material_subtype="rigid_plastic",
            visible_condition="food_or_liquid_contaminated",
            confidence=0.9,
            has_liquid=True,
            top_candidates=[
                {"object_name_th": "ภาชนะพลาสติกแข็ง", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.9},
                {"object_name_th": "ซองขนม", "waste_category": "fuel", "material_subtype": "snack_sachet", "confidence": 0.06},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.04},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 8)
        self.assertEqual(response["mapping_reason"], "recyclable_after_preparation")
        self.assertEqual(response["disposal"]["state"], "preparation_required")
        self.assertEqual(response["preparation"]["action_required"], "prepare_and_rescan")
        self.assertEqual(
            response["preparation"]["instruction_th"],
            "กรุณาล้างสิ่งปนเปื้อน เทน้ำออก และผึ่งให้แห้ง แล้วสแกนอีกครั้ง",
        )

    def test_unknown_condition_plastic_uses_configured_bin_one_fallback(self):
        response = self.run_predict(classification(
            object_name_th="ภาชนะพลาสติกแข็ง",
            waste_category="plastic",
            material_subtype="rigid_plastic",
            visible_condition="unknown",
            confidence=0.9,
            top_candidates=[
                {"object_name_th": "ภาชนะพลาสติกแข็ง", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.9},
                {"object_name_th": "ซองขนม", "waste_category": "fuel", "material_subtype": "snack_sachet", "confidence": 0.06},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.04},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertTrue(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 1)
        self.assertEqual(response["mapping_reason"], "unknown_cleanliness_fallback")

    def test_unsupported_plastic_subtype_uses_configured_bin_one_fallback(self):
        response = self.run_predict(classification(
            object_name_th="วัสดุพลาสติกที่ไม่เข้าเกณฑ์",
            waste_category="plastic",
            material_subtype="general",
            visible_condition="clean_dry",
            confidence=0.9,
            top_candidates=[
                {"object_name_th": "วัสดุพลาสติกที่ไม่เข้าเกณฑ์", "waste_category": "plastic", "material_subtype": "general", "confidence": 0.9},
                {"object_name_th": "พลาสติกแข็ง", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.06},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.04},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertTrue(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 1)
        self.assertEqual(response["mapping_reason"], "unsupported_material_fallback")

    def test_low_confidence_rigid_plastic_falls_back_to_bin_one_instead_of_rdf(self):
        response = self.run_predict(classification(
            object_name_th="ภาชนะพลาสติกแข็ง",
            waste_category="plastic",
            material_subtype="rigid_plastic",
            visible_condition="clean_dry",
            confidence=0.55,
            top_candidates=[
                {"object_name_th": "ภาชนะพลาสติกแข็ง", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.55},
                {"object_name_th": "ซองขนม", "waste_category": "fuel", "material_subtype": "snack_sachet", "confidence": 0.35},
                {"object_name_th": "ไม่ทราบ", "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.1},
            ],
        ))

        self.assertEqual(response["status"], "success")
        self.assertEqual(response["classification_status"], "low_confidence")
        self.assertTrue(response["mapping_fallback"])
        self.assertEqual(response["mappedBin"]["number"], 1)
        self.assertEqual(response["mapping_reason"], "low_confidence_fallback")

    def test_general_waste_has_backend_sticker_contract(self):
        response = self.run_predict(classification(
            object_name_th="ขยะทั่วไป",
            waste_category="general",
            material_subtype="general",
            visible_condition="clean_dry",
            confidence=0.9,
        ))

        self.assertFalse(response["mapping_fallback"])
        self.assertEqual(response["disposal"]["bin"]["number"], 1)
        self.assertEqual(response["disposal"]["bin"]["imageUrl"], "/general_waste.png")
        self.assertEqual(response["disposal"]["bin"]["stickerImageUrl"], "/New%20UI%20Mapping/1.png")

    def test_response_and_history_do_not_expose_secrets(self):
        response = self.run_predict({**classification(), "apiKey": "do-not-return"})

        serialized_response = json.dumps(response, ensure_ascii=False)
        history = self.storage.inference_log_path.read_text(encoding="utf-8")
        self.assertNotIn("do-not-return", serialized_response)
        self.assertNotIn("do-not-return", history)
        self.assertEqual(response["azure_raw_response"]["apiKey"], "[REDACTED]")


if __name__ == "__main__":
    unittest.main()
