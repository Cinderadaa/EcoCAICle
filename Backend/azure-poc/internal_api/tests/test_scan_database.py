from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException
from starlette.datastructures import UploadFile

from internal_api import app
from internal_api.database import (
    connect_database,
    initialize_database,
    seed_reference_data,
)
from internal_api.inference_storage import InferenceStorage, StorageConfig, StoredImage
from internal_api.mapping_config import DEFAULT_CONFIG_DIRECTORY, load_location_config


CONFIG_PATH = DEFAULT_CONFIG_DIRECTORY / "ICT-001.json"


class ScanDatabasePersistenceTest(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.database_path = self.root / "metadata.sqlite3"
        self.storage = InferenceStorage(StorageConfig(root=self.root / "history"))
        self.config = load_location_config(location_id="ICT-001")
        initialize_database(self.database_path)
        seed_reference_data(self.config, CONFIG_PATH, self.database_path)

    def tearDown(self):
        self.temp_dir.cleanup()

    def _call_history_writer(
        self,
        request_id: str,
        *,
        classification: bool = True,
        mapping: bool = True,
        stored_image: StoredImage | None = None,
        status: str = "success",
    ) -> None:
        category, bin_id = next(iter(self.config.category_mapping.items()))
        bin_definition = self.config.bins[bin_id] if mapping else None
        if not classification:
            category = None
        with patch.dict(
            os.environ,
            {"ECOAICLE_DATABASE_PATH": str(self.database_path)},
        ), patch.object(app, "SQLITE_READY", True), patch.object(
            app, "PHASE4_STORAGE", self.storage
        ):
            app._safe_inference_record(
                request_id=request_id,
                timestamp="2026-11-19T01:02:03.000Z",
                request_started_at=time.perf_counter(),
                inference_started_at=time.perf_counter(),
                stored_image=stored_image,
                image_save_status="saved" if stored_image else "failed",
                storage_error_type=None,
                object_name_th="ขวดตัวอย่าง" if classification else None,
                waste_category=category,
                material_subtype="pet_bottle" if classification else None,
                resin_identification_code="unknown",
                visible_condition="clean_dry" if classification else "unknown",
                confidence=0.95 if classification else None,
                has_food_scraps=False if classification else None,
                has_liquid=False if classification else None,
                bin_id=bin_id if mapping else None,
                bin_number=bin_definition.bin_number if bin_definition else None,
                bin_name=bin_definition.bin_name if bin_definition else None,
                mapping_version=self.config.mapping_version,
                classification_status=(
                    "api_error" if status == "api_error"
                    else "mapped" if classification and mapping
                    else "invalid_capture"
                ),
                mapping_fallback=False,
                status=status,
                error_type=None,
                top_candidates=[],
                visible_object_detected=classification,
                azure_raw_response={"apiKey": "[REDACTED]", "waste_category": "glass"},
                condition_assessment="unsupported",
                liquid_assessment="unsupported",
                food_scraps_assessment="unsupported",
                mapping_reason="test_config_mapping" if mapping else None,
                mapping_rule_name="test_rule" if mapping else None,
            )

    def test_reference_seed_is_idempotent_and_uses_active_config(self):
        first_version_id = seed_reference_data(
            self.config, CONFIG_PATH, self.database_path
        )
        second_version_id = seed_reference_data(
            self.config, CONFIG_PATH, self.database_path
        )
        self.assertEqual(first_version_id, second_version_id)

        connection = connect_database(self.database_path)
        try:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM locations WHERE id = ?",
                    (self.config.location_id,),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM bins WHERE location_id = ?",
                    (self.config.location_id,),
                ).fetchone()[0],
                len(self.config.bins),
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM mapping_versions WHERE location_id = ?",
                    (self.config.location_id,),
                ).fetchone()[0],
                1,
            )
            rows = connection.execute(
                """
                SELECT id, bin_number, name, active
                  FROM bins
                 WHERE location_id = ?
                 ORDER BY display_order
                """,
                (self.config.location_id,),
            ).fetchall()
            expected = sorted(self.config.bins.values(), key=lambda item: item.bin_number)
            self.assertEqual(
                [(row["id"], row["bin_number"], row["name"], row["active"]) for row in rows],
                [
                    (item.bin_id, str(item.bin_number), item.bin_name, int(item.enabled))
                    for item in expected
                ],
            )
            version = connection.execute(
                "SELECT version, rules_hash FROM mapping_versions WHERE id = ?",
                (first_version_id,),
            ).fetchone()
            self.assertEqual(version["version"], self.config.mapping_version)
            self.assertEqual(len(version["rules_hash"]), 64)
        finally:
            connection.close()

    def test_successful_history_write_dual_writes_image_and_mapping_chain(self):
        image_bytes = b"metadata-only-test-fixture"
        image = StoredImage(
            image_id="images/2026/11/19/scan-success.jpg",
            image_path="images/2026/11/19/scan-success.jpg",
            mime_type="image/jpeg",
            extension="jpg",
            byte_size=len(image_bytes),
            sha256=hashlib.sha256(image_bytes).hexdigest(),
        )
        self._call_history_writer("scan-success", stored_image=image)

        connection = connect_database(self.database_path)
        try:
            scan = connection.execute(
                "SELECT * FROM scans WHERE id = ?", ("scan-success",)
            ).fetchone()
            self.assertEqual(scan["location_id"], self.config.location_id)
            self.assertEqual(
                scan["mapping_version_id"],
                f"{self.config.location_id}:{self.config.mapping_version}",
            )
            inference = connection.execute(
                "SELECT azure_input_source, azure_tags_json, azure_raw_response_json FROM inference_attempts WHERE scan_id = ?",
                ("scan-success",),
            ).fetchone()
            self.assertEqual(inference["azure_input_source"], "original")
            self.assertEqual(inference["azure_tags_json"], "[]")
            self.assertIn("[REDACTED]", inference["azure_raw_response_json"])
            image_row = connection.execute(
                """
                SELECT object_key, mime_type, byte_size, sha256
                  FROM image_assets
                 WHERE scan_id = ?
                """,
                ("scan-success",),
            ).fetchone()
            self.assertEqual(image_row["object_key"], image.image_id)
            self.assertEqual(image_row["mime_type"], image.mime_type)
            self.assertEqual(image_row["byte_size"], image.byte_size)
            self.assertEqual(image_row["sha256"], image.sha256)
            mapping = connection.execute(
                """
                SELECT md.bin_id, b.location_id, b.bin_number, cr.waste_category
                  FROM mapping_decisions AS md
                  JOIN classification_results AS cr
                    ON cr.id = md.classification_result_id
                  JOIN bins AS b
                    ON b.id = md.bin_id AND b.location_id = md.location_id
                 WHERE md.scan_id = ?
                """,
                ("scan-success",),
            ).fetchone()
            self.assertIsNotNone(mapping)
            self.assertEqual(mapping["location_id"], self.config.location_id)
            self.assertEqual(connection.execute("PRAGMA foreign_key_check").fetchall(), [])
        finally:
            connection.close()

        history = json.loads(
            self.storage.inference_log_path.read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertEqual(history["request_id"], "scan-success")
        self.assertEqual(history["image_id"], image.image_id)

    def test_classification_mapping_and_image_rows_are_optional(self):
        self._call_history_writer(
            "scan-no-classification",
            classification=False,
            mapping=False,
            stored_image=None,
            status="no_waste_detected",
        )

        connection = connect_database(self.database_path)
        try:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM scans WHERE id = ?",
                    ("scan-no-classification",),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM inference_attempts WHERE scan_id = ?",
                    ("scan-no-classification",),
                ).fetchone()[0],
                1,
            )
            for table in ("image_assets", "classification_results", "mapping_decisions"):
                self.assertEqual(
                    connection.execute(
                        f"SELECT COUNT(*) FROM {table} WHERE scan_id = ?",
                        ("scan-no-classification",),
                    ).fetchone()[0],
                    0,
                )
        finally:
            connection.close()

    def test_valid_classification_survives_mapping_error_without_mapping_row(self):
        self._call_history_writer(
            "scan-classification-without-mapping",
            classification=True,
            mapping=False,
            stored_image=None,
            status="api_error",
        )

        connection = connect_database(self.database_path)
        try:
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM classification_results WHERE scan_id = ?",
                    ("scan-classification-without-mapping",),
                ).fetchone()[0],
                1,
            )
            self.assertEqual(
                connection.execute(
                    "SELECT COUNT(*) FROM mapping_decisions WHERE scan_id = ?",
                    ("scan-classification-without-mapping",),
                ).fetchone()[0],
                0,
            )
        finally:
            connection.close()

    def test_rejected_request_before_history_creates_no_sqlite_scan(self):
        request = SimpleNamespace(
            state=SimpleNamespace(request_id="rejected-no-history"),
            headers={},
        )
        upload = UploadFile(
            filename="not-an-image.jpg",
            file=io.BytesIO(b"not an image"),
        )
        with patch.dict(
            os.environ,
            {"ECOAICLE_DATABASE_PATH": str(self.database_path)},
        ), patch.object(app, "SQLITE_READY", True), patch.object(
            app, "PHASE4_STORAGE", self.storage
        ):
            with self.assertRaises(HTTPException):
                asyncio.run(app.predict(request, upload))

        connection = connect_database(self.database_path)
        try:
            self.assertEqual(
                connection.execute("SELECT COUNT(*) FROM scans").fetchone()[0],
                0,
            )
        finally:
            connection.close()
        self.assertFalse(self.storage.inference_log_path.exists())

    def test_sqlite_failure_does_not_break_jsonl_history_write_when_recording(self):
        with patch.object(app, "SQLITE_READY", True), patch.object(
            app, "PHASE4_STORAGE", self.storage
        ), patch.object(
            app,
            "persist_scan_record",
            side_effect=sqlite3.OperationalError("private path and payload"),
        ):
            with self.assertLogs(app.LOGGER, level="WARNING") as captured:
                app._safe_inference_record(
                    request_id="scan-response-stable",
                    stored_image=None,
                    timestamp="2026-11-19T01:02:03.000Z",
                    request_started_at=time.perf_counter(),
                    inference_started_at=time.perf_counter(),
                    image_save_status="failed",
                    storage_error_type=None,
                    object_name_th=None,
                    waste_category=None,
                    confidence=None,
                    has_food_scraps=None,
                    has_liquid=None,
                    bin_id=None,
                    bin_number=None,
                    bin_name=None,
                    mapping_version="ICT-10-bin-v6",
                    classification_status="api_error",
                    mapping_fallback=False,
                    status="api_error",
                    error_type="StorageFailure",
                )

        history = json.loads(
            self.storage.inference_log_path.read_text(encoding="utf-8").splitlines()[0]
        )
        self.assertEqual(history["request_id"], "scan-response-stable")
        self.assertNotIn("private path and payload", "\\n".join(captured.output))

    def test_sqlite_failure_does_not_break_jsonl_history_write(self):
        with patch.dict(
            os.environ,
            {"ECOAICLE_DATABASE_PATH": str(self.database_path)},
        ), patch.object(app, "SQLITE_READY", True), patch.object(
            app, "PHASE4_STORAGE", self.storage
        ), patch.object(
            app,
            "persist_scan_record",
            side_effect=sqlite3.OperationalError("private path and payload"),
        ):
            with self.assertLogs(app.LOGGER, level="WARNING") as captured:
                self._call_history_writer("scan-sqlite-error")

        log_text = "\n".join(captured.output)
        self.assertIn("OperationalError", log_text)
        self.assertNotIn("private path and payload", log_text)
        self.assertNotIn("scan-sqlite-error", log_text)
        rows = self.storage.inference_log_path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(rows[-1])["request_id"], "scan-sqlite-error")


if __name__ == "__main__":
    unittest.main()
