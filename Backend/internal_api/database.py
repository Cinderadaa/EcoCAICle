from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Optional, Union

DatabasePath = Union[str, Path]

SCHEMA_VERSION = 5
BUSY_TIMEOUT_MS = 10_000
SCHEMA_PATH = Path(__file__).resolve().parent / "schema" / "v1.sql"
CORE_TABLES = frozenset({
    "locations",
    "bins",
    "mapping_versions",
    "scans",
    "image_assets",
    "inference_attempts",
    "classification_results",
    "mapping_decisions",
    "review_decisions",
    "schema_migrations",
    "corporate_oauth_transactions",
    "corporate_sessions",
    "mapping_drafts",
    "kiosk_endpoints",
    "kiosk_configuration_versions",
    "kiosk_configuration_drafts",
    "kiosk_activation_events",
    "rulebook_publications",
})


def default_database_path() -> Path:
    xdg_data_home = os.environ.get("XDG_DATA_HOME")
    data_root = Path(xdg_data_home).expanduser() if xdg_data_home else Path.home() / ".local" / "share"
    return data_root / "ecoaicle" / "ecoaicle.sqlite3"


def resolve_database_path(database_path: Optional[DatabasePath] = None) -> Path:
    configured = database_path or os.environ.get("ECOAICLE_DATABASE_PATH")
    return Path(configured).expanduser() if configured else default_database_path()


def connect_database(database_path: Optional[DatabasePath] = None) -> sqlite3.Connection:
    path = resolve_database_path(database_path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    connection = sqlite3.connect(
        str(path),
        timeout=BUSY_TIMEOUT_MS / 1000,
        isolation_level=None,
    )
    os.chmod(path, 0o600)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    connection.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
    connection.execute("PRAGMA journal_mode = WAL")
    return connection


def initialize_database(database_path: Optional[DatabasePath] = None) -> Path:
    path = resolve_database_path(database_path)
    connection = connect_database(path)
    try:
        migration_table_exists = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'schema_migrations'"
        ).fetchone()
        applied_versions = (
            [
                int(row["version"])
                for row in connection.execute("SELECT version FROM schema_migrations")
            ]
            if migration_table_exists
            else []
        )
        if (os.environ.get("ECOAICLE_ENVIRONMENT", "development").lower() == "production"
                and max(applied_versions, default=0) < SCHEMA_VERSION
                and os.environ.get("ECOAICLE_ALLOW_SCHEMA_MIGRATIONS") != "1"):
            raise RuntimeError(
                f"Database schema version {max(applied_versions, default=0)} requires an approved migration "
                f"to version {SCHEMA_VERSION}; automatic production migration is disabled"
            )
        if applied_versions and max(applied_versions) > SCHEMA_VERSION:
            raise RuntimeError(
                f"Database has schema version {max(applied_versions)}; "
                f"this service supports version {SCHEMA_VERSION}"
            )

        if 1 not in applied_versions:
            schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
            migration_sql = (
                "BEGIN IMMEDIATE;\n"
                + schema_sql
                + "\nINSERT INTO schema_migrations (version, name) "
                  "VALUES (1, 'initial_schema_v1') "
                  "ON CONFLICT(version) DO NOTHING;\nCOMMIT;"
            )
            try:
                connection.executescript(migration_sql)
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

        if 2 not in applied_versions:
            schema_sql = SCHEMA_PATH.with_name("v2.sql").read_text(encoding="utf-8")
            try:
                connection.executescript(
                    "BEGIN IMMEDIATE;\n" + schema_sql
                    + "\nINSERT INTO schema_migrations (version, name) "
                      "VALUES (2, 'development_back_office_v2') "
                      "ON CONFLICT(version) DO NOTHING;\nCOMMIT;"
                )
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

        if 3 not in applied_versions:
            schema_sql = SCHEMA_PATH.with_name("v3.sql").read_text(encoding="utf-8")
            try:
                connection.executescript(
                    "BEGIN IMMEDIATE;\n" + schema_sql
                    + "\nINSERT INTO schema_migrations (version, name) "
                      "VALUES (3, 'corporate_oauth_sessions_v3') "
                      "ON CONFLICT(version) DO NOTHING;\nCOMMIT;"
                )
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

        if 4 not in applied_versions:
            schema_sql = SCHEMA_PATH.with_name("v4.sql").read_text(encoding="utf-8")
            try:
                connection.executescript(
                    "BEGIN IMMEDIATE;\n" + schema_sql
                    + "\nINSERT INTO schema_migrations (version, name) "
                      "VALUES (4, 'back_office_published_configuration_v4') "
                      "ON CONFLICT(version) DO NOTHING;\nCOMMIT;"
                )
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

        if 5 not in applied_versions:
            schema_sql = SCHEMA_PATH.with_name("v5.sql").read_text(encoding="utf-8")
            try:
                connection.executescript(
                    "BEGIN IMMEDIATE;\n" + schema_sql
                    + "\nINSERT INTO schema_migrations(version,name) VALUES(5,'versioned_kiosk_configuration_v5');\nCOMMIT;"
                )
            except Exception:
                if connection.in_transaction:
                    connection.rollback()
                raise

        actual_tables = {
            row["name"]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
        missing_tables = CORE_TABLES - actual_tables
        if missing_tables:
            raise RuntimeError(f"SQLite schema is incomplete: {sorted(missing_tables)}")
        return path
    finally:
        connection.close()



def mapping_version_row_id(location_id: str, version: str) -> str:
    return f"{location_id}:{version}"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def seed_reference_data(
    config: Any,
    config_path: DatabasePath,
    database_path: Optional[DatabasePath] = None,
) -> str:
    """Idempotently seed one validated location config and return its version row ID."""

    location_id = str(config.location_id)
    version = str(config.mapping_version)
    version_id = mapping_version_row_id(location_id, version)
    rules_hash = hashlib.sha256(Path(config_path).expanduser().read_bytes()).hexdigest()
    timezone_name = str(getattr(config, "timezone", None) or "UTC")
    bins = tuple(config.bins.values())
    if not bins:
        raise ValueError("Location config has no bins")

    categories_by_bin: dict[str, list[str]] = {definition.bin_id: [] for definition in bins}
    for category, bin_id in config.category_mapping.items():
        categories_by_bin.setdefault(str(bin_id), []).append(str(category))

    now = _utc_now()
    connection = connect_database(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO locations (id, name, timezone, active)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                timezone = excluded.timezone,
                active = 1,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            WHERE locations.name IS NOT excluded.name
               OR locations.timezone IS NOT excluded.timezone
               OR locations.active <> 1
            """,
            (location_id, str(config.location_name), timezone_name),
        )

        bin_ids = tuple(str(definition.bin_id) for definition in bins)
        placeholders = ", ".join("?" for _ in bin_ids)
        connection.execute(
            f"""
            UPDATE bins
               SET active = 0,
                   updated_at = ?
             WHERE location_id = ?
               AND id NOT IN ({placeholders})
               AND active <> 0
            """,
            (now, location_id, *bin_ids),
        )

        for definition in bins:
            bin_id = str(definition.bin_id)
            waste_stream = json.dumps(
                sorted(categories_by_bin.get(bin_id, [])),
                ensure_ascii=False,
                separators=(",", ":"),
            )
            connection.execute(
                """
                INSERT INTO bins (
                    id, location_id, bin_number, name, waste_stream,
                    active, display_order
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    location_id = excluded.location_id,
                    bin_number = excluded.bin_number,
                    name = excluded.name,
                    waste_stream = excluded.waste_stream,
                    active = excluded.active,
                    display_order = excluded.display_order,
                    updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                WHERE bins.location_id IS NOT excluded.location_id
                   OR bins.bin_number IS NOT excluded.bin_number
                   OR bins.name IS NOT excluded.name
                   OR bins.waste_stream IS NOT excluded.waste_stream
                   OR bins.active <> excluded.active
                   OR bins.display_order <> excluded.display_order
                """,
                (
                    bin_id,
                    location_id,
                    str(definition.bin_number),
                    str(definition.bin_name),
                    waste_stream,
                    int(bool(definition.enabled)),
                    int(definition.bin_number),
                ),
            )

        connection.execute(
            """
            UPDATE mapping_versions
               SET retired_at = ?
             WHERE location_id = ?
               AND id <> ?
               AND retired_at IS NULL
               AND activated_at IS NOT NULL
            """,
            (now, location_id, version_id),
        )
        connection.execute(
            """
            INSERT INTO mapping_versions (
                id, location_id, version, rules_hash, activated_at, retired_at
            ) VALUES (?, ?, ?, ?, ?, NULL)
            ON CONFLICT(id) DO UPDATE SET
                rules_hash = excluded.rules_hash,
                activated_at = COALESCE(mapping_versions.activated_at, excluded.activated_at),
                retired_at = NULL
            WHERE mapping_versions.rules_hash IS NOT excluded.rules_hash
               OR mapping_versions.activated_at IS NULL
               OR mapping_versions.retired_at IS NOT NULL
            """,
            (version_id, location_id, version, rules_hash, now),
        )
        connection.commit()
        return version_id
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()


def _optional_milliseconds(value: object) -> Optional[int]:
    if value is None:
        return None
    try:
        return int(round(float(value)))
    except (TypeError, ValueError, OverflowError):
        return None


def _optional_boolean(value: object) -> Optional[int]:
    return None if value is None else int(bool(value))


def _has_valid_classification(record: Mapping[str, Any]) -> bool:
    return (
        isinstance(record.get("object_name_th"), str)
        and bool(record.get("object_name_th"))
        and isinstance(record.get("waste_category"), str)
        and bool(record.get("waste_category"))
        and record.get("visible_object_detected") is not False
        and record.get("classification_status") != "invalid_capture"
    )


def persist_scan_record(
    record: Mapping[str, Any],
    *,
    stored_image: Optional[Any] = None,
    model_provider: Optional[str] = None,
    source: str = "kiosk",
    database_path: Optional[DatabasePath] = None,
) -> None:
    """Write one existing history record and its relational children atomically."""

    request_id = str(record.get("request_id") or "")
    location_id = str(record.get("location_id") or "")
    version = str(record.get("mapping_version") or "")
    if not request_id or not location_id or not version:
        raise ValueError("Scan record is missing its ID, location, or mapping version")

    version_id = mapping_version_row_id(location_id, version)
    status = str(record.get("status") or "unknown")
    classification_status = str(record.get("classification_status") or status)
    captured_at = str(record.get("timestamp") or _utc_now())
    attempt_id = f"{request_id}:inference:1"
    result_id: Optional[str] = None
    waste_category = record.get("waste_category")
    object_name = record.get("object_name_th")
    bin_id_value = record.get("bin_id")
    bin_id = str(bin_id_value) if bin_id_value else None

    connection = connect_database(database_path)
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO scans (
                id, location_id, mapping_version_id, captured_at,
                status, classification_status, source, kiosk_configuration_version_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                request_id,
                location_id,
                version_id,
                captured_at,
                status,
                classification_status,
                str(record.get("source") or source),
                record.get("kiosk_configuration_version_id"),
            ),
        )

        if record.get("kiosk_configuration_version_id"):
            version = connection.execute("SELECT snapshot_json FROM kiosk_configuration_versions WHERE id=?", (record["kiosk_configuration_version_id"],)).fetchone()
            ai = json.loads(version["snapshot_json"])["ai"]
            if (model_provider, record.get("model_identifier"), record.get("configuration_version")) != (ai["provider"], ai["model"], ai["version"]):
                raise ValueError("Scan AI provenance does not match configuration snapshot")

        if stored_image is not None:
            image_key = str(getattr(stored_image, "image_id", "") or "")
            image_size = getattr(stored_image, "byte_size", None)
            image_sha256 = getattr(stored_image, "sha256", None)
            if not image_key or image_size is None or not image_sha256:
                raise ValueError("Stored image metadata is incomplete")
            connection.execute(
                """
                INSERT INTO image_assets (
                    id, scan_id, object_key, mime_type, byte_size, sha256,
                    width, height, save_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{request_id}:image",
                    request_id,
                    image_key,
                    str(getattr(stored_image, "mime_type", "") or "application/octet-stream"),
                    int(image_size),
                    str(image_sha256),
                    getattr(stored_image, "width", None),
                    getattr(stored_image, "height", None),
                    str(record.get("image_save_status") or "saved"),
                ),
            )

        connection.execute(
            """
            INSERT INTO inference_attempts (
                id, scan_id, sequence, detector_status, detector_count,
                detector_confidence, detector_box_json, qwen_input_source,
                model_provider, model_identifier, prompt_version,
                detector_latency_ms, qwen_latency_ms, total_latency_ms,
                error_type, raw_response_ref
            ) VALUES (?, ?, 1, NULL, NULL, NULL, NULL, ?, ?, ?, ?, NULL, ?, ?, ?, NULL)
            """,
            (
                attempt_id,
                request_id,
                "uploaded_image",
                model_provider,
                record.get("model_identifier"),
                record.get("prompt_version"),
                _optional_milliseconds(record.get("inference_latency_ms")),
                _optional_milliseconds(record.get("total_latency_ms")),
                record.get("error_type"),
            ),
        )

        if _has_valid_classification(record):
            result_id = f"{request_id}:classification"
            connection.execute(
                """
                INSERT INTO classification_results (
                    id, inference_attempt_id, scan_id, object_name_th,
                    waste_category, normalized_waste_category, material_subtype,
                    visible_condition, resin_code, confidence, has_food_scraps,
                    has_liquid, visible_object_detected, top_candidates_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    result_id,
                    attempt_id,
                    request_id,
                    object_name,
                    waste_category,
                    record.get("normalized_waste_category") or waste_category,
                    record.get("material_subtype"),
                    record.get("visible_condition"),
                    record.get("resin_identification_code"),
                    record.get("confidence"),
                    _optional_boolean(record.get("has_food_scraps")),
                    _optional_boolean(record.get("has_liquid")),
                    _optional_boolean(record.get("visible_object_detected")),
                    json.dumps(
                        record.get("top_candidates") or [],
                        ensure_ascii=False,
                        separators=(",", ":"),
                    ),
                ),
            )

        mapping_reason = record.get("mapping_reason")
        has_mapping = bool(
            bin_id
            or record.get("mapping_rule_name")
            or record.get("mapping_fallback")
            or (
                mapping_reason
                and not (
                    status == "api_error"
                    and mapping_reason == "mapping_not_resolved"
                )
            )
        )
        if result_id is not None and has_mapping:
            connection.execute(
                """
                INSERT INTO mapping_decisions (
                    id, classification_result_id, scan_id, location_id,
                    mapping_version_id, bin_id, mapping_status, mapping_reason,
                    mapping_rule_name, mapping_fallback, object_name_override_applied
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    f"{request_id}:mapping",
                    result_id,
                    request_id,
                    location_id,
                    version_id,
                    bin_id,
                    "mapped" if bin_id else "unmapped",
                    record.get("mapping_reason"),
                    record.get("mapping_rule_name"),
                    int(bool(record.get("mapping_fallback"))),
                    int(bool(record.get("object_name_override_applied"))),
                ),
            )

        connection.commit()
    except Exception:
        if connection.in_transaction:
            connection.rollback()
        raise
    finally:
        connection.close()
