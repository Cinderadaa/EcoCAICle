from __future__ import annotations

import os
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from internal_api.database import (
    CORE_TABLES,
    connect_database,
    default_database_path,
    initialize_database,
)


class DatabaseBootstrapTest(unittest.TestCase):
    def test_schema_creation_and_idempotent_version_one(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "metadata.sqlite3"

            initialize_database(database_path)
            initialize_database(database_path)

            connection = connect_database(database_path)
            try:
                tables = {
                    row["name"]
                    for row in connection.execute(
                        "SELECT name FROM sqlite_master WHERE type = 'table'"
                    )
                }
                self.assertTrue(CORE_TABLES.issubset(tables))
                self.assertEqual(
                    [tuple(row) for row in connection.execute(
                        "SELECT version, name FROM schema_migrations"
                    )],
                    [(1, "initial_schema_v1")],
                )
                self.assertEqual(
                    connection.execute("PRAGMA journal_mode").fetchone()[0].lower(),
                    "wal",
                )
                image_columns = {
                    row["name"]: row["type"].upper()
                    for row in connection.execute("PRAGMA table_info(image_assets)")
                }
                self.assertNotIn("image_bytes", image_columns)
                self.assertFalse(any(kind == "BLOB" for kind in image_columns.values()))
                inference_columns = {
                    row["name"] for row in connection.execute("PRAGMA table_info(inference_attempts)")
                }
                self.assertIn("azure_input_source", inference_columns)
                self.assertIn("azure_tags_json", inference_columns)
                self.assertIn("azure_raw_response_json", inference_columns)
                self.assertIn("azure_latency_ms", inference_columns)
            finally:
                connection.close()

    def test_foreign_keys_are_enabled_and_reject_orphan_bins(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            database_path = Path(temp_dir) / "metadata.sqlite3"
            initialize_database(database_path)

            connection = connect_database(database_path)
            try:
                self.assertEqual(
                    connection.execute("PRAGMA foreign_keys").fetchone()[0],
                    1,
                )
                with self.assertRaises(sqlite3.IntegrityError):
                    connection.execute(
                        """
                        INSERT INTO bins (
                            id, location_id, bin_number, name, waste_stream
                        ) VALUES (?, ?, ?, ?, ?)
                        """,
                        ("bin-1", "missing-location", "1", "General", "general"),
                    )
            finally:
                connection.close()

    def test_default_path_is_outside_repository_and_environment_is_configurable(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            home = Path(temp_dir) / "home"
            xdg_data = Path(temp_dir) / "xdg"
            configured = Path(temp_dir) / "custom" / "test.sqlite3"
            with patch.dict(
                os.environ,
                {
                    "HOME": str(home),
                    "XDG_DATA_HOME": str(xdg_data),
                    "ECOAICLE_DATABASE_PATH": str(configured),
                },
            ):
                self.assertEqual(default_database_path(), xdg_data / "ecoaicle" / "ecoaicle.sqlite3")
                self.assertEqual(initialize_path_without_creation(), configured)


def initialize_path_without_creation() -> Path:
    from internal_api.database import resolve_database_path

    return resolve_database_path()


if __name__ == "__main__":
    unittest.main()
