"""Synthetic/mocked integration coverage. No corporate or AI services are called."""
from __future__ import annotations
import asyncio
import io
import json
import os
import tempfile
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image
from starlette.datastructures import UploadFile
from starlette.requests import Request

from internal_api import app, authorization, admin_auth, ai_configuration as config
from internal_api import azure_openai as azure, provider_router, provider_policy, server_credentials
from internal_api.database import initialize_database, connect_database, seed_reference_data
from internal_api.inference_storage import InferenceStorage, StorageConfig
from internal_api.mapping_config import load_location_config, DEFAULT_CONFIG_DIRECTORY
import tests.backend.integration.test_back_office as harness


# These are deliberately fictional fixture values, not approved organizational settings.
DEPLOYMENT = "synthetic-test-deployment"


def classification():
    return {
        "object_name_th": "กระดาษ", "waste_category": "paper", "material_subtype": "paper",
        "visible_condition": "clean_dry", "confidence": 0.95,
        "has_food_scraps": False, "has_liquid": False, "medicine_remaining": "unknown",
        "visible_object_detected": True, "classification_reason": "visible_object_classified",
        "top_candidates": [
            {"object_name_th": "กระดาษ", "waste_category": "paper", "material_subtype": "paper", "confidence": 0.95},
            {"object_name_th": "ขยะทั่วไป", "waste_category": "general", "material_subtype": "general", "confidence": 0.2},
            {"object_name_th": "โลหะ", "waste_category": "metal", "material_subtype": "metal", "confidence": 0.1},
        ],
    }


def envelope(content=None, finish_reason="stop"):
    return {"choices": [{"message": {"content": json.dumps(classification() if content is None else content)},
                         "finish_reason": finish_reason}]}


class FakeResponse:
    def __init__(self, payload): self.body = json.dumps(payload).encode()
    def __enter__(self): return self
    def __exit__(self, *args): pass
    def read(self, size): return self.body[:size]


class TestIdentityProvider:
    """In-process verified-identity stub, not a production header/token adapter."""
    def __init__(self, roles=frozenset({"administrator"})):
        self.principal = authorization.Principal("opaque-test-subject", "test-administrator", roles,
                                                "synthetic-csrf", "synthetic-test-issuer")
    def authenticate(self, request): return self.principal


class ProviderIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.env = patch.dict(os.environ, {
            "ECOAICLE_DATABASE_PATH": str(self.root / "test.sqlite3"),
            "ECOAICLE_ENVIRONMENT": "test", "ECOAICLE_LOCAL_AUTH_ENABLED": "0",
            "ECOAICLE_ALLOW_LOCAL_AUTH_IN_PRODUCTION": "0",
            "ECOAICLE_ENABLE_LEGACY_OLLAMA": "0", "ECOAICLE_ADMIN_ORIGIN": "http://localhost:3002",
            "QWEN_PROVIDER": "litellm", "QWEN_MODEL": "qwen3.8:27b", "QWEN_TIMEOUT_SECONDS": "60",
            "QWEN_API_URL": "https://qwen.example.invalid/v1", "QWEN_API_KEY": "test-only-qwen-key",
            "QWEN_API_KEY_FILE": "", "QWEN_CA_BUNDLE": "",
            "ECOAICLE_AI_MODELS": '{"litellm":["qwen3.8:27b"]}',
            "ECOAICLE_AZURE_MODELS": json.dumps([DEPLOYMENT]),
            "ECOAICLE_AZURE_INFERENCE_APPROVED": "0",
            "AZURE_OPENAI_ENDPOINT": "https://azure.example.invalid", "AZURE_OPENAI_API_KEY": "test-only-azure-key",
            "AZURE_OPENAI_API_KEY_FILE": "", "AZURE_OPENAI_API_VERSION": "2024-08-01-preview",
        })
        self.env.start()
        self.previous_provider = authorization._registered_provider
        self.identity = TestIdentityProvider()
        authorization.register_identity_provider(self.identity)
        initialize_database(); config.initialize()
        self.headers = {"origin": "http://localhost:3002", "x-csrf-token": "synthetic-csrf"}

    def tearDown(self):
        authorization.register_identity_provider(self.previous_provider)
        self.env.stop(); self.temp.cleanup()

    def call(self, method, path, body=None):
        return asyncio.run(harness.asgi_request(method, path, body, self.headers))

    def azure_settings(self):
        return config.AISettings(2, "azure_openai", DEPLOYMENT, 45)

    def enable_test_gate(self):
        # This only changes this test's isolated process environment; transport remains mocked.
        os.environ["ECOAICLE_AZURE_INFERENCE_APPROVED"] = "1"

    def test_provider_neutral_authorization_needs_no_local_account(self):
        self.assertFalse(admin_auth.enabled())
        status, _, body = self.call("GET", "/auth/me")
        self.assertEqual(status, 200)
        self.assertEqual(body["subject"], "opaque-test-subject")
        self.assertEqual(body["role"], "administrator")
        status, _, _ = self.call("PUT", "/admin/ai/configuration", {
            "provider": "litellm", "model": "qwen3.8:27b", "timeout_seconds": 70, "expected_version": 1})
        self.assertEqual(status, 200)
        self.assertEqual(config.history(1, 0)["items"][0]["actor"], "synthetic-test-issuer:opaque-test-subject")
        db = connect_database()
        self.assertEqual(db.execute("SELECT count(*) FROM admin_users").fetchone()[0], 0)
        db.close()

    def test_authorization_rejects_authenticated_nonadministrator(self):
        authorization.register_identity_provider(TestIdentityProvider(frozenset({"viewer"})))
        for path in ["/admin/ai/configuration", "/review/metrics", "/scan-history", "/auth/me"]:
            self.assertEqual(self.call("GET", path)[0], 403)

    def test_provider_neutral_mutations_still_require_csrf(self):
        self.headers.pop("x-csrf-token")
        self.assertEqual(self.call("PUT", "/admin/ai/configuration", {})[0], 403)

    def test_local_auth_in_production_has_no_override(self):
        authorization.register_identity_provider(None)
        with patch.dict(os.environ, {"ECOAICLE_ENVIRONMENT": "production", "ECOAICLE_LOCAL_AUTH_ENABLED": "1"}):
            self.assertFalse(admin_auth.enabled())
            self.assertEqual(self.call("GET", "/admin/ai/configuration")[0], 503)
            with patch.dict(os.environ, {"ECOAICLE_ALLOW_LOCAL_AUTH_IN_PRODUCTION": "1"}):
                self.assertFalse(admin_auth.enabled())
        with patch.dict(os.environ, {"ECOAICLE_ENVIRONMENT": "unrecognized", "ECOAICLE_LOCAL_AUTH_ENABLED": "1"}):
            self.assertFalse(admin_auth.enabled())

    def test_catalog_has_two_mvp_providers_and_no_implicit_deployment_approval(self):
        catalog = self.call("GET", "/admin/ai/providers")[2]
        self.assertEqual([p["id"] for p in catalog["providers"]], ["litellm", "azure_openai"])
        self.assertFalse(catalog["external_openai"]["enabled"])
        azure_entry = next(p for p in catalog["providers"] if p["id"] == "azure_openai")
        self.assertTrue(azure_entry["selectable"])
        self.assertFalse(azure_entry["enabled"])
        self.assertEqual(azure_entry["status"], "restricted")
        self.assertEqual(azure_entry["reason_code"], "external_inference_not_approved")
        self.assertNotIn("azure.example.invalid", json.dumps(catalog))
        self.assertNotIn("test-only-azure-key", json.dumps(catalog))
        with patch.dict(os.environ, {"ECOAICLE_AZURE_MODELS": "[]", "AZURE_OPENAI_DEPLOYMENT": DEPLOYMENT}):
            self.assertEqual(provider_policy.azure_models(), [])
            missing = provider_policy.azure_status()
            self.assertEqual(missing["status"], "not_configured")
            self.assertFalse(missing["enabled"])
            self.assertEqual(missing["reason_code"], "azure_deployment_allowlist_missing")

    def test_azure_save_and_probe_are_blocked_before_network_without_approval(self):
        payload = {"provider": "azure_openai", "model": DEPLOYMENT, "timeout_seconds": 45}
        with patch("urllib.request.OpenerDirector.open") as network:
            self.assertEqual(self.call("PUT", "/admin/ai/configuration", {**payload, "expected_version": 1})[0], 403)
            self.assertEqual(self.call("POST", "/admin/ai/test-connection", payload)[0], 403)
            network.assert_not_called()
        event = config.history(1, 0)["items"][0]
        self.assertEqual(event["action"], "connection_test")
        self.assertEqual(event["details"]["blocked_reason"], "external_inference_not_approved")

    def test_direct_azure_client_and_router_cannot_bypass_gate(self):
        client = azure.AzureTagsClient("https://azure.example.invalid", "test-only-key", "2024-08-01-preview", DEPLOYMENT)
        with patch("urllib.request.OpenerDirector.open") as network:
            for invoke in [lambda: client.analyze(b"synthetic", "image/png"), client.check_connection,
                           lambda: provider_router.complete(self.azure_settings(), b"synthetic", "image/png", None)]:
                with self.assertRaises(provider_policy.ProviderBlocked): invoke()
            network.assert_not_called()

    def test_approved_mock_selection_persists_and_can_be_recovered_after_revocation(self):
        self.enable_test_gate()
        payload = {"provider": "azure_openai", "model": DEPLOYMENT, "timeout_seconds": 45, "expected_version": 1}
        self.assertEqual(self.call("PUT", "/admin/ai/configuration", payload)[0], 200)
        initialize_database(); config.initialize()
        self.assertEqual(config.current().provider, "azure_openai")
        os.environ["ECOAICLE_AZURE_INFERENCE_APPROVED"] = "0"
        with patch.object(app, "RUNTIME_CONFIG_READY", True), patch("urllib.request.OpenerDirector.open") as network:
            # Denied before image parsing/storage. No automatic Qwen fallback.
            self.assertEqual(self.call("POST", "/predict", {})[0], 403)
            health = self.call("GET", "/health")[2]
            self.assertEqual(health["provider"], "azure_openai")
            self.assertEqual(health["model"], DEPLOYMENT)
            network.assert_not_called()
        self.assertEqual(self.call("GET", "/admin/ai/configuration")[0], 200)
        self.assertEqual(self.call("PUT", "/admin/ai/configuration", {
            "provider": "litellm", "model": "qwen3.8:27b", "timeout_seconds": 60, "expected_version": 2})[0], 200)
        self.assertEqual(config.current().version, 3)

    def test_deployment_and_server_configuration_are_validated(self):
        self.enable_test_gate()
        with self.assertRaises(provider_policy.ProviderBlocked): provider_policy.azure_profile("unapproved")
        for field, value in [("AZURE_OPENAI_API_KEY", ""), ("AZURE_OPENAI_ENDPOINT", "http://azure.example.invalid"),
                             ("AZURE_OPENAI_ENDPOINT", "https://user:password@azure.example.invalid"),
                             ("AZURE_OPENAI_ENDPOINT", "https://azure.example.invalid?secret=hidden")]:
            with patch.dict(os.environ, {field: value}):
                with self.assertRaises(provider_policy.ProviderBlocked): provider_policy.azure_profile(DEPLOYMENT)

    def test_poc_client_request_authentication_prompt_and_runtime_timeout_are_reused(self):
        self.enable_test_gate()
        token = config.request_settings.set(self.azure_settings())
        try:
            with patch("urllib.request.OpenerDirector.open", return_value=FakeResponse(envelope())) as network, patch.object(app, "_post_json") as qwen:
                result = app.classify_image_bytes(b"synthetic-prepared-image", "image/jpeg")
                self.assertEqual(result["category"], "paper")
                self.assertIsNone(result["parse_error"])
                qwen.assert_not_called()
                request = network.call_args.args[0]
                self.assertIn("/openai/deployments/", request.full_url)
                self.assertIn("/chat/completions?api-version=", request.full_url)
                self.assertEqual(request.get_header("Api-key"), "test-only-azure-key")
                self.assertIsNone(request.get_header("Authorization"))
                self.assertEqual(network.call_args.kwargs["timeout"], 45)
                payload = json.loads(request.data)
                self.assertEqual(payload["messages"][0]["content"], azure.PROMPT)
                self.assertEqual(payload["max_completion_tokens"], 700)
                self.assertEqual(payload["temperature"], 0)
                canonical = json.loads(result["raw_prediction"])
                self.assertEqual(canonical["resin_identification_code"], "unknown")
                self.assertEqual(canonical["wireless_earbud_case_type"], "unknown")
                self.assertTrue(app._active_prompt_version().startswith("azure-poc-"))
        finally:
            config.request_settings.reset(token)

    def test_both_providers_feed_the_same_normalized_classification_contract(self):
        self.enable_test_gate()
        value = classification()
        qwen_value = {**value, "resin_identification_code": "unknown", "wireless_earbud_case_type": "unknown"}
        token = config.request_settings.set(config.AISettings(1, "litellm", "qwen3.8:27b", 60))
        try:
            with patch.object(app, "_post_json", return_value=envelope(qwen_value)):
                qwen = app.classify_image_bytes(b"synthetic", "image/jpeg")
        finally:
            config.request_settings.reset(token)
        # Model-proposed bin decisions must not override deterministic mapping.
        value["bin_id"] = "ICT-001-B09"
        value["bin_number"] = 9
        token = config.request_settings.set(self.azure_settings())
        try:
            with patch("urllib.request.OpenerDirector.open", return_value=FakeResponse(envelope(value))):
                result = app.classify_image_bytes(b"synthetic", "image/jpeg")
            self.assertEqual(qwen["parsed_model_response"], result["parsed_model_response"])
            self.assertNotIn("bin_id", json.loads(result["raw_prediction"]))
        finally:
            config.request_settings.reset(token)

    def test_azure_connectivity_is_gated_synthetic_text_only_and_audited(self):
        self.enable_test_gate()
        with patch("urllib.request.OpenerDirector.open", return_value=FakeResponse(envelope({"ok": True}))) as network:
            status, _, body = self.call("POST", "/admin/ai/test-connection", {
                "provider": "azure_openai", "model": DEPLOYMENT, "timeout_seconds": 45})
            self.assertEqual(status, 200)
            self.assertTrue(body["ok"])
            payload = json.loads(network.call_args.args[0].data)
            self.assertNotIn("image", json.dumps(payload).lower())
            self.assertIsInstance(payload["messages"][0]["content"], str)
            self.assertEqual(network.call_args.kwargs["timeout"], 10)
        self.assertEqual(config.history(1, 0)["items"][0]["action"], "connection_test")

    def test_shared_pipeline_keeps_deterministic_paper_bin_for_mocked_azure(self):
        self.enable_test_gate()
        image = io.BytesIO()
        Image.new("RGB", (1280, 800), "white").save(image, format="PNG")
        storage = InferenceStorage(StorageConfig(root=self.root / "images")); storage.initialize()
        mapping = load_location_config("ICT-001")
        seed_reference_data(mapping, DEFAULT_CONFIG_DIRECTORY / "ICT-001.json")
        app.back_office_config.bootstrap_published("ICT-001", json.loads((DEFAULT_CONFIG_DIRECTORY / "ICT-001.json").read_text()))
        config.save("azure_openai", DEPLOYMENT, 45, 1, "fixture-admin")
        token = config.request_settings.set(self.azure_settings())
        try:
            with patch.object(app, "PHASE4_STORAGE", storage), patch.object(app, "SQLITE_READY", True), \
                 patch.object(app.back_office_config, "load_published", return_value=json.loads((DEFAULT_CONFIG_DIRECTORY / "ICT-001.json").read_text())), \
                 patch("urllib.request.OpenerDirector.open", return_value=FakeResponse(envelope())) as network, \
                 patch.object(app, "_post_json", side_effect=AssertionError("No Qwen fallback")):
                response = asyncio.run(app.predict(SimpleNamespace(state=SimpleNamespace(request_id="synthetic-azure-paper"), headers={}),
                                                   UploadFile(filename="synthetic.png", file=io.BytesIO(image.getvalue()))))
            self.assertEqual(response["bin_number"], 4)
            self.assertEqual(response["model"], DEPLOYMENT)
            self.assertTrue(response["prompt_version"].startswith("azure-poc-"))
            import base64
            sent = json.loads(network.call_args.args[0].data)["messages"][1]["content"][1]["image_url"]["url"]
            with Image.open(io.BytesIO(base64.b64decode(sent.split(",", 1)[1]))) as crop:
                self.assertEqual(crop.size, (768, 560))
            record = json.loads(storage.inference_log_path.read_text().splitlines()[-1])
            self.assertEqual(record["model_provider"], "azure_openai")
            self.assertEqual(record["configuration_version"], 2)
            self.assertEqual(record["qwen_input_source"], "azure_central_crop")
            db = connect_database()
            self.assertEqual(db.execute("SELECT model_provider FROM inference_attempts").fetchone()[0], "azure_openai")
            db.close()
        finally:
            config.request_settings.reset(token)

    def test_poc_validation_rejects_invalid_ranked_enum_and_malformed_fields(self):
        invalid = []
        value = classification(); value["top_candidates"][0]["confidence"] = 0.8; invalid.append(value)
        value = classification(); value["top_candidates"][2]["confidence"] = 0.9; invalid.append(value)
        value = classification(); value["top_candidates"][0]["waste_category"] = []; invalid.append(value)
        value = classification(); value["medicine_remaining"] = []; invalid.append(value)
        value = classification(); value["waste_category"] = "not-a-category"; invalid.append(value)
        value = classification(); value["visible_condition"] = "invalid"; invalid.append(value)
        for value in invalid:
            with self.subTest(value=value), self.assertRaises(azure.AzureTagsError):
                azure.validate_classification_response(value)

    def test_poc_timeout_errors_and_redaction_are_reused_without_fallback(self):
        self.enable_test_gate()
        client = provider_router.azure_client(self.azure_settings())
        with patch("urllib.request.OpenerDirector.open", side_effect=TimeoutError("private-host token=hidden")):
            with self.assertRaises(azure.AzureTagsError) as raised: client.analyze(b"synthetic", "image/jpeg")
        self.assertTrue(app._is_model_timeout(raised.exception))
        self.assertNotIn("private-host", json.dumps(app._model_api_error(raised.exception)))
        error = urllib.error.HTTPError("https://azure.example.invalid", 403, "Forbidden", {},
                                       io.BytesIO(b'{"error":{"code":"Forbidden","message":"test-only-azure-key https://azure.example.invalid"}}'))
        with patch("urllib.request.OpenerDirector.open", side_effect=error):
            with self.assertRaises(azure.AzureTagsError) as raised: client.analyze(b"synthetic", "image/jpeg")
        self.assertEqual(raised.exception.diagnostic.status_code, 403)
        self.assertNotIn("test-only-azure-key", str(raised.exception.diagnostic))
        self.assertNotIn("azure.example.invalid", str(raised.exception.diagnostic))

    def test_truncated_and_oversized_azure_responses_are_rejected(self):
        self.enable_test_gate()
        client = provider_router.azure_client(self.azure_settings())
        for reason in ["length", "content_filter", None]:
            with patch("urllib.request.OpenerDirector.open", return_value=FakeResponse(envelope(finish_reason=reason))):
                with self.assertRaises(azure.AzureTagsError): client.analyze(b"synthetic", "image/jpeg")
        response = FakeResponse({}); response.body = b"x" * (2 * 1024 * 1024 + 1)
        with patch("urllib.request.OpenerDirector.open", return_value=response):
            with self.assertRaises(azure.AzureTagsError): client.analyze(b"synthetic", "image/jpeg")

    def test_legacy_ollama_is_not_a_production_mvp_selection(self):
        with patch.dict(os.environ, {"ECOAICLE_ENVIRONMENT": "production", "ECOAICLE_ENABLE_LEGACY_OLLAMA": "1",
                                    "ECOAICLE_AI_MODELS": '{"litellm":["qwen3.8:27b"],"ollama_native":["qwen3.8:27b"]}'}):
            self.assertNotIn("ollama_native", config.approved_models())
            with self.assertRaises(provider_policy.ProviderBlocked):
                provider_router.ensure_inference_allowed(config.AISettings(1, "ollama_native", "qwen3.8:27b", 60))

    def test_saved_legacy_revision_remains_readable_for_administrative_recovery(self):
        db = connect_database()
        db.execute("INSERT INTO ai_configuration(version,provider,model,timeout_seconds,actor) VALUES (2,'ollama_native','qwen3.8:27b',60,'test')")
        db.close()
        with patch.dict(os.environ, {"ECOAICLE_ENVIRONMENT": "production"}):
            config.initialize()
            self.assertEqual(config.current().provider, "ollama_native")
            self.assertEqual(self.call("GET", "/admin/ai/configuration")[0], 200)
            with patch.object(app, "RUNTIME_CONFIG_READY", True):
                self.assertEqual(self.call("POST", "/predict", {})[0], 403)
            self.assertEqual(self.call("PUT", "/admin/ai/configuration", {
                "provider": "litellm", "model": "qwen3.8:27b", "timeout_seconds": 60, "expected_version": 2})[0], 200)

    def test_future_secret_resolver_and_mounted_file_are_server_only(self):
        file = self.root / "synthetic-secret"; file.write_text("test-only-mounted-key\n")
        with patch.dict(os.environ, {"AZURE_OPENAI_API_KEY_FILE": str(file)}):
            self.assertEqual(server_credentials.resolve_secret("AZURE_OPENAI_API_KEY"), "test-only-mounted-key")
        class TestResolver:
            def get(self, name): return "test-only-resolved-key"
        with patch.object(server_credentials, "secret_resolver", TestResolver()):
            self.enable_test_gate()
            profile = provider_policy.azure_profile(DEPLOYMENT)
            self.assertEqual(profile.api_key, "test-only-resolved-key")
            self.assertNotIn("test-only-resolved-key", repr(profile))


if __name__ == "__main__":
    unittest.main()
