"""Deterministic interleaving tests; synthetic policies and temporary storage only.

No ICT-001 policy is copied to another location. The minimal legacy-compatible
fixtures exercise ordinary paper/glass routing, not hazardous disposal policy.
Provider network execution is replaced, while real parsing/mapping/persistence
and the existing AI snapshot middleware run unchanged.
"""
from __future__ import annotations

import asyncio
import copy
import io
import json
import os
import tempfile
import threading
import unittest
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import UploadFile
from PIL import Image

from internal_api import app, ai_configuration as ai, back_office_config
from internal_api.database import connect_database, initialize_database, seed_reference_data
from internal_api.inference_storage import InferenceStorage, StorageConfig
from internal_api.mapping_config import MappingConfigError, load_location_config, validate_location_config
from internal_api.mapping_service import MappingService
from internal_api.scan_history import ScanHistoryService


ALIAS = "runtime fixture object"


def fixture_config(location="TEST-A", version="v1", category="paper", number=11):
    """Explicit, non-production test mapping with no system safety policy."""
    bin_id = f"{location}-container-{number}"
    return {
        "schema_version": "1.0", "location_id": location,
        "location_name": f"Synthetic {location}", "mapping_version": version,
        "enabled": True,
        "classification_policy": {"confidence_threshold": 0.7,
                                  "unknown_fallback": {"enabled": False}},
        "bins": [{"bin_id": bin_id, "bin_number": number,
                  "bin_name": f"Fixture {category}", "enabled": True}],
        "category_mapping": {category: bin_id},
        "object_name_overrides": [{
            "id": "test_alias", "enabled": True, "match_type": "contains",
            "object_name_th_aliases": [ALIAS], "waste_category": category,
            "material_subtype": category, "bin_id": bin_id,
            "minimum_confidence": 0.7, "bypass_confidence_threshold": False,
            "mapping_reason": f"test_{category}",
        }],
        "preparation": {
            "enabled": True, "version": f"prep-{location}-{version}",
            "signal": "has_food_scraps",
            "trigger": {"has_food_scraps": True, "requires_confirmed_mapping": True,
                        "waste_categories": [category]},
            "shared_disposal_destination": {
                "destination_id": f"{location}-point-{version}",
                "type": "designated_disposal_point", "label_th": "จุดทดสอบเท่านั้น",
            },
            "steps": [
                {"step": 1, "action_th": "ทดสอบ", "instruction_th": f"fixture-{location}-{version}",
                 "destination_ref": "shared_disposal_destination"},
                {"step": 2, "action_th": "ทดสอบ", "instruction_th": "ข้อมูลทดสอบเท่านั้น",
                 "destination_ref": "mapped_container_bin"},
            ],
        },
    }


def model_payload(no_object=False):
    name = app.NO_WASTE_OBJECT_NAME_TH if no_object else ALIAS
    candidates = [{"object_name_th": name, "waste_category": "unknown",
                   "material_subtype": "unknown", "confidence": score}
                  for score in (0.9, 0.5, 0.1)]
    return {
        **candidates[0], "top_candidates": candidates,
        "wireless_earbud_case_type": "unknown", "visible_object_detected": not no_object,
        "classification_reason": "no_object_visible" if no_object else "test_evidence",
        "resin_identification_code": "unknown", "visible_condition": "clean_dry",
        "has_food_scraps": not no_object, "has_liquid": False,
    }


def envelope(payload):
    return {"choices": [{"message": {"content": json.dumps(payload, ensure_ascii=False)},
                         "finish_reason": "stop"}]}


class RequestLocalMappingTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ecoaicle-runtime-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {
            "ECOAICLE_ENVIRONMENT": "test",
            "ECOAICLE_DATABASE_PATH": str(self.root / "test.sqlite3"),
            "ECOAICLE_STORAGE_ROOT": str(self.root / "storage"),
            "ECOAICLE_AI_MODELS": json.dumps({"litellm": ["qwen-test-a", "qwen-test-b"]}),
            "ECOAICLE_AI_DEFAULT_PROVIDER": "litellm",
            "ECOAICLE_AI_DEFAULT_MODEL": "qwen-test-a",
            "QWEN_TIMEOUT_SECONDS": "60",
        })
        env.start()
        self.addCleanup(env.stop)
        initialize_database()
        ai.initialize()
        self.storage = InferenceStorage(StorageConfig(root=self.root / "storage"))
        self.storage.initialize()
        self.a = fixture_config()
        self.b = fixture_config("TEST-B", "v2", "glass", 12)
        self.seed(self.a)
        self.seed(self.b)
        for name, value in [("PHASE4_STORAGE", self.storage), ("SQLITE_READY", True),
                            ("RUNTIME_CONFIG_READY", True), ("MAPPING_LOCATION_ID", "TEST-A"),
                            ("FALLBACK_METRICS", {"response_invalid": 0, "low_confidence": 0})]:
            p = patch.object(app, name, value)
            p.start()
            self.addCleanup(p.stop)
        image = io.BytesIO()
        Image.new("RGB", (40, 40), "white").save(image, format="PNG")
        self.image = image.getvalue()

    def seed(self, raw):
        config = validate_location_config(raw)
        path = self.root / f"{raw['location_id']}.json"
        path.write_text(json.dumps(raw))
        seed_reference_data(config, path)
        back_office_config.bootstrap_published(config.location_id, raw)

    def records(self):
        return {r["request_id"]: r for r in (
            json.loads(line) for line in self.storage.inference_log_path.read_text().splitlines()
        )}

    async def invoke(self, request_id):
        request = SimpleNamespace(url=SimpleNamespace(path="/predict"),
                                  state=SimpleNamespace(request_id=request_id), headers={})
        upload = UploadFile(filename="fixture.png", file=io.BytesIO(self.image))
        try:
            return await app.snapshot_runtime_ai(request, lambda req: app.predict(req, upload))
        finally:
            await upload.close()

    async def interleave(self, outcome="success", publish=False):
        """Hold A inside provider thread, finish B, then allow A to parse/map."""
        entered, release = threading.Event(), threading.Event()
        runtime_a = app.MappingRuntime(validate_location_config(self.a))
        raw_b = copy.deepcopy(self.a if publish else self.b)
        if publish:
            raw_b["mapping_version"] = "v2"
            raw_b["object_name_overrides"][0].update(waste_category="glass", material_subtype="glass")
            raw_b["category_mapping"] = {"glass": raw_b["bins"][0]["bin_id"]}
            raw_b["preparation"]["version"] = "prep-TEST-A-v2"
            raw_b["preparation"]["trigger"]["waste_categories"] = ["glass"]
            raw_b["preparation"]["steps"][0]["instruction_th"] = "fixture-TEST-A-v2"
        runtime_b = app.MappingRuntime(validate_location_config(raw_b))
        observed_ai = []

        def response_payload():
            payload = model_payload()
            if outcome == "review_flags":
                payload["top_candidates"][1].update(object_name_th="ขวดพลาสติก", waste_category="pet_bottle", material_subtype="pet_bottle")
                payload["top_candidates"][2].update(object_name_th="กระดาษ", waste_category="paper", material_subtype="paper")
            return payload

        def complete(settings, image, mime, completion):
            observed_ai.append((settings, ai.request_settings.get()))
            if settings.model == "qwen-test-a":
                entered.set()
                if not release.wait(10):
                    raise AssertionError("Timed out waiting for deterministic test interleave")
                if outcome == "timeout":
                    raise TimeoutError("synthetic timeout")
                if outcome == "invalid":
                    return envelope({"incomplete": True})
                return envelope(model_payload(no_object=True) if outcome == "no_object" else response_payload())
            return envelope(response_payload())

        original_resolve = MappingService.resolve

        def resolve(mapper, **kwargs):
            if outcome == "mapping_error" and mapper.config is runtime_a.config:
                raise MappingConfigError("synthetic mapping failure")
            return original_resolve(mapper, **kwargs)

        # For multi-location isolation only the trusted internal resolver seam is
        # substituted; no browser location/provider selection is introduced.
        loader = (patch.object(app, "_load_mapping_runtime", side_effect=[runtime_a, runtime_b])
                  if not publish else patch.object(app, "_load_mapping_runtime", wraps=app._load_mapping_runtime))
        with loader as load, patch.object(app.provider_router, "complete", side_effect=complete), \
                patch.object(MappingService, "resolve", resolve):
            task_a = asyncio.create_task(self.invoke("request-a"))
            try:
                self.assertTrue(await asyncio.wait_for(asyncio.to_thread(entered.wait, 5), 6))
                if publish:
                    back_office_config.save_draft("TEST-A", raw_b, "fixture-actor")
                    # An unpublished edit does not change the active snapshot.
                    self.assertEqual(back_office_config.load_published("TEST-A")["mapping_version"], "v1")
                    # This legacy category-only fixture is deliberately not a
                    # publishable Phase 2 Rulebook. Model its pre-existing DB
                    # version transition through test seeding, not a bypass API.
                    self.seed(raw_b)
                ai.save("litellm", "qwen-test-b", 60, 1, "fixture-actor")
                result_b = await asyncio.wait_for(self.invoke("request-b"), 6)
            finally:
                release.set()
                result_a = await asyncio.wait_for(task_a, 6)
            self.assertEqual(load.call_count, 2)
        self.assertIsNone(ai.request_settings.get())
        self.assertEqual(len(observed_ai), 2)
        for selected, thread_snapshot in observed_ai:
            self.assertEqual(selected, thread_snapshot)
        return result_a, result_b, runtime_a, runtime_b

    def assert_record(self, request_id, runtime, model, ai_version):
        record = self.records()[request_id]
        self.assertEqual(record["location_id"], runtime.location_id)
        self.assertEqual(record["mapping_version"], runtime.mapping_version)
        self.assertEqual(record["model_provider"], "litellm")
        self.assertEqual(record["model_identifier"], model)
        self.assertEqual(record["configuration_version"], ai_version)
        db = connect_database()
        try:
            scan = db.execute("SELECT * FROM scans WHERE id=?", (request_id,)).fetchone()
            self.assertIsNotNone(scan)
            self.assertEqual(scan["location_id"], runtime.location_id)
            self.assertEqual(scan["mapping_version_id"], f"{runtime.location_id}:{runtime.mapping_version}")
            inference = db.execute("SELECT * FROM inference_attempts WHERE scan_id=?", (request_id,)).fetchone()
            self.assertEqual(inference["model_provider"], "litellm")
            self.assertEqual(inference["model_identifier"], model)
        finally:
            db.close()
        return record

    def test_interleaved_predictions_isolate_locations_overrides_bins_and_ai(self):
        a, b, ra, rb = asyncio.run(self.interleave())
        for result, runtime, category, number in [(a, ra, "paper", 11), (b, rb, "glass", 12)]:
            self.assertEqual(result["location_id"], runtime.location_id)
            self.assertEqual(result["mapping_version"], runtime.mapping_version)
            self.assertEqual(result["waste_category"], category)
            self.assertEqual(result["material_subtype"], category)
            self.assertEqual(result["bin_number"], number)
            self.assertEqual(result["bin_id"], runtime.config.category_mapping[category])
            self.assertTrue(all(c["waste_category"] == category for c in result["top_candidates"]))
            self.assertTrue(result["prediction"]["object_name_override_applied"])
        self.assert_record("request-a", ra, "qwen-test-a", 1)
        self.assert_record("request-b", rb, "qwen-test-b", 2)
        items = ScanHistoryService(self.storage).list_scans()["items"]
        self.assertEqual({(x["location_id"], x["mapping_version"], x["model_identifier"]) for x in items},
                         {("TEST-A", "v1", "qwen-test-a"), ("TEST-B", "v2", "qwen-test-b")})

    def test_review_flags_use_request_local_normalized_candidates(self):
        a, b, _, _ = asyncio.run(self.interleave(outcome="review_flags"))
        self.assertFalse(a["review_flags"]["glass_pet_review_required"])
        self.assertTrue(b["review_flags"]["glass_pet_review_required"])
        self.assertEqual(a["top_candidates"][0]["waste_category"], "paper")
        self.assertEqual(b["top_candidates"][0]["waste_category"], "glass")

    def test_preparation_uses_the_same_snapshot_as_mapping(self):
        a, b, ra, rb = asyncio.run(self.interleave())
        for result, runtime in [(a, ra), (b, rb)]:
            preparation = result["preparation"]
            self.assertTrue(preparation["required"])
            self.assertEqual(preparation["version"], runtime.config.preparation["version"])
            self.assertEqual(preparation["container_disposal"]["bin_id"], result["bin_id"])
            self.assertEqual(preparation["container_disposal"]["mapping_version"], result["mapping_version"])
            self.assertEqual(preparation["steps"][0]["instruction_th"],
                             runtime.config.preparation["steps"][0]["instruction_th"])
            self.assertEqual(preparation["shared_disposal_destination"]["destination_id"],
                             runtime.config.preparation["shared_disposal_destination"]["destination_id"])

    def test_publish_during_inflight_request_keeps_old_normalization_and_mapping(self):
        a, b, ra, rb = asyncio.run(self.interleave(publish=True))
        self.assertEqual((a["mapping_version"], a["waste_category"]), ("v1", "paper"))
        self.assertEqual((b["mapping_version"], b["waste_category"]), ("v2", "glass"))
        self.assertEqual(a["preparation"]["version"], "prep-TEST-A-v1")
        self.assertEqual(b["preparation"]["version"], "prep-TEST-A-v2")
        self.assert_record("request-a", ra, "qwen-test-a", 1)
        self.assert_record("request-b", rb, "qwen-test-b", 2)
        self.assertEqual(back_office_config.load_published("TEST-A")["mapping_version"], "v2")

    def test_ict001_ordered_rulebook_publish_during_inference_keeps_old_rules(self):
        # Exercise the actual ICT ordered Rulebook in ICT only. A harmless paper
        # test marker is inserted between the unchanged safety prefix and suffix.
        source = Path(app.__file__).parent / "config/locations/ICT-001.json"
        original = json.loads(source.read_text())
        self.seed(original)
        newer = copy.deepcopy(original)
        newer["mapping_version"] = "ict-runtime-test-v2"
        newer["mapping_rulebook"]["version"] = "ict-runtime-rulebook-test-v2"
        newer["mapping_rulebook"]["ordered_rules"].insert(5, {
            "id": "custom_runtime_marker", "rule_type": "custom",
            "conditions": {"waste_categories": ["paper"]},
            "bin_id": "ICT-001-B04", "mapping_reason": "runtime_paper_marker_v2",
        })
        entered, release = threading.Event(), threading.Event()
        payload = model_payload()
        payload.update(object_name_th="กระดาษ", waste_category="paper", material_subtype="paper", has_food_scraps=False)
        for candidate in payload["top_candidates"]:
            candidate.update(object_name_th="กระดาษ", waste_category="paper", material_subtype="paper")

        def complete(settings, *args):
            if settings.model == "qwen-test-a":
                entered.set()
                if not release.wait(10):
                    raise AssertionError("Timed out waiting for Rulebook publication")
            return envelope(payload)

        async def run():
            first = asyncio.create_task(self.invoke("ict-inflight"))
            try:
                self.assertTrue(await asyncio.wait_for(asyncio.to_thread(entered.wait, 5), 6))
                from internal_api.kiosk_configuration import content_hash
                back_office_config.publish("ICT-001", newer, "fixture-actor", confirmed=True,
                    expected_previous_version=original["mapping_version"], content_hash=content_hash(newer))
                ai.save("litellm", "qwen-test-b", 60, 1, "fixture-actor")
                second = await asyncio.wait_for(self.invoke("ict-after-publish"), 6)
            finally:
                release.set()
                old = await asyncio.wait_for(first, 6)
            return old, second

        with patch.object(app, "MAPPING_LOCATION_ID", "ICT-001"), \
                patch.object(app.provider_router, "complete", side_effect=complete):
            old, new = asyncio.run(run())
        self.assertEqual(old["mapping_version"], original["mapping_version"])
        self.assertNotEqual(old["mapping_reason"], "runtime_paper_marker_v2")
        self.assertEqual(new["mapping_version"], "ict-runtime-test-v2")
        self.assertEqual(new["mapping_reason"], "runtime_paper_marker_v2")
        self.assertEqual((old["bin_number"], new["bin_number"]), (4, 4))
        self.assert_record("ict-inflight", app.MappingRuntime(validate_location_config(original)), "qwen-test-a", 1)
        self.assert_record("ict-after-publish", app.MappingRuntime(validate_location_config(newer)), "qwen-test-b", 2)

    def test_interleaved_no_object_response_and_record_keep_request_snapshot(self):
        a, _, ra, _ = asyncio.run(self.interleave(outcome="no_object"))
        self.assertEqual(a["status"], "no_waste_detected")
        self.assertIsNone(a["bin_id"])
        self.assertEqual((a["location_id"], a["mapping_version"]), ("TEST-A", "v1"))
        self.assertEqual(a["preparation"]["version"], "prep-TEST-A-v1")
        self.assertFalse(a["preparation"]["required"])
        record = self.assert_record("request-a", ra, "qwen-test-a", 1)
        self.assertFalse(record["visible_object_detected"])

    def test_interleaved_timeout_response_and_record_keep_request_snapshot(self):
        a, _, ra, _ = asyncio.run(self.interleave(outcome="timeout"))
        self.assertEqual(a.status_code, 504)
        body = json.loads(a.body)
        self.assertEqual((body["location_id"], body["mapping_version"]), ("TEST-A", "v1"))
        self.assertEqual(body["preparation"]["version"], "prep-TEST-A-v1")
        self.assertIsNone(body["bin_id"])
        self.assert_record("request-a", ra, "qwen-test-a", 1)

    def test_interleaved_invalid_model_output_records_the_original_snapshot(self):
        a, _, ra, _ = asyncio.run(self.interleave(outcome="invalid"))
        self.assertTrue(json.loads(a.body)["needs_review"])
        record = self.assert_record("request-a", ra, "qwen-test-a", 1)
        self.assertEqual(record["classification_status"], "needs_review")

    def test_interleaved_mapping_error_keeps_original_snapshot(self):
        a, _, ra, _ = asyncio.run(self.interleave(outcome="mapping_error"))
        self.assertEqual(a.status_code, 500)
        body = json.loads(a.body)
        self.assertEqual((body["location_id"], body["mapping_version"]), ("TEST-A", "v1"))
        self.assertEqual(body["preparation"]["version"], "prep-TEST-A-v1")
        self.assert_record("request-a", ra, "qwen-test-a", 1)

    def test_snapshot_is_deeply_frozen_and_detached_from_raw_input(self):
        raw = copy.deepcopy(self.a)
        runtime = app.MappingRuntime(validate_location_config(raw))
        raw["object_name_overrides"][0]["waste_category"] = "glass"
        raw["preparation"]["steps"][0]["instruction_th"] = "changed"
        self.assertEqual(runtime.config.object_name_overrides[0]["waste_category"], "paper")
        with self.assertRaises(FrozenInstanceError):
            runtime.config = validate_location_config(self.b)
        with self.assertRaises(TypeError):
            runtime.config.object_name_overrides[0]["waste_category"] = "glass"
        with self.assertRaises(TypeError):
            runtime.config.preparation["steps"][0]["instruction_th"] = "changed"
        with self.assertRaises(TypeError):
            runtime.config.bins["other"] = None

    def test_review_operations_capture_independent_published_snapshots(self):
        first = app._review_service_or_error()
        other = app.MappingRuntime(validate_location_config(self.b))
        with patch.object(app, "_load_mapping_runtime", return_value=other):
            second = app._review_service_or_error()
        self.assertIsNot(first, second)
        self.assertEqual(first.mapping_config.location_id, "TEST-A")
        self.assertEqual(second.mapping_config.location_id, "TEST-B")
        self.assertEqual(first._expected_bin("paper")["bin_id"], "TEST-A-container-11")
        self.assertEqual(second._expected_bin("glass")["bin_id"], "TEST-B-container-12")
        # Queue/metrics work on their own snapshot, not the last prediction.
        self.assertEqual(first.metrics()["location_id"], "TEST-A")
        self.assertEqual(second.metrics()["location_id"], "TEST-B")

    def test_unavailable_review_mapping_fails_closed(self):
        with patch.object(app.back_office_config, "load_published", side_effect=RuntimeError("unavailable")):
            with self.assertRaises(app.HTTPException) as raised:
                app._review_service_or_error()
        self.assertEqual(raised.exception.status_code, 503)

    def test_storage_failure_response_and_record_use_captured_mapping(self):
        with patch.object(self.storage, "save_image", side_effect=OSError("fixture failure")):
            response = asyncio.run(self.invoke("storage-failed"))
        body = json.loads(response.body)
        self.assertEqual(response.status_code, 503)
        self.assertEqual((body["location_id"], body["mapping_version"]), ("TEST-A", "v1"))
        self.assertEqual(body["preparation"]["version"], "prep-TEST-A-v1")
        self.assert_record("storage-failed", app.MappingRuntime(validate_location_config(self.a)), "qwen-test-a", 1)

    def test_ict001_classification_and_existing_override_keep_expected_bins(self):
        # Read the original ICT policy only for ICT; never duplicate it elsewhere.
        runtime = app.MappingRuntime(load_location_config("ICT-001"))
        for name, category, subtype, expected_category, expected_bin in [
            ("กระดาษ", "paper", "paper", "paper", 4),
            ("ขวดแก้ว", "glass", "glass", "glass", 5),
            ("โทรศัพท์มือถือ", "plastic", "rigid_plastic", "ewaste", 7),
            ("หลอดพลาสติก", "plastic", "plastic_straw", "plastic", 8),
        ]:
            with self.subTest(name=name):
                payload = model_payload()
                payload.update(object_name_th=name, waste_category=category,
                               material_subtype=subtype, has_food_scraps=False)
                payload["top_candidates"][0].update(object_name_th=name, waste_category=category, material_subtype=subtype)
                parsed = app._parse_validated_model_response(json.dumps(payload), mapping_runtime=runtime)
                self.assertEqual(parsed[0], expected_category)
                decision = runtime.mapper.resolve(location_id="ICT-001", waste_category=parsed[0],
                    object_name_th=parsed[1], material_subtype=parsed[2], visible_condition=parsed[4],
                    has_food_scraps=parsed[5], has_liquid=parsed[6], confidence=parsed[7])
                self.assertEqual(decision.bin_number, expected_bin)
                self.assertEqual(decision.mapping_version, runtime.mapping_version)

    def test_resolver_rejects_cross_location_snapshot_without_fallback(self):
        with patch.object(app.back_office_config, "load_published", return_value=self.b):
            with self.assertRaises(MappingConfigError):
                app._load_mapping_runtime()


if __name__ == "__main__":
    unittest.main()
