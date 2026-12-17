#!/usr/bin/env python3
"""Explicit operator-only v3 -> v4 migration; run via pinned backend image stdin.

Requires ECOAICLE_APPROVE_V4_MIGRATION=1. Never invoked by application startup.
A consistent verified backup and maintenance approval are external prerequisites.
"""
import hashlib
import json
import os
import sqlite3
from pathlib import Path

from internal_api.database import initialize_database, SCHEMA_VERSION
from internal_api.mapping_config import validate_location_config
from internal_api import back_office_config


def main():
    if SCHEMA_VERSION != 4:
        raise RuntimeError("This v4 migration tool requires a schema-v4 release; refusing any writes")
    if os.environ.get("ECOAICLE_APPROVE_V4_MIGRATION") != "1":
        raise RuntimeError("Explicit migration approval required")
    path = Path(os.environ["ECOAICLE_DATABASE_PATH"]).resolve(strict=True)
    location = os.environ["ECOCAICLE_LOCATION_ID"]
    source = Path(os.environ["ECOCAICLE_MAPPING_CONFIG_DIR"]) / (location + ".json")
    raw = source.read_bytes()
    config = json.loads(raw)
    validate_location_config(config, expected_location_id=location)
    # Read-only validation BEFORE enabling any writes or schema changes.
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        versions = [r[0] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version")]
        assert versions == [1, 2, 3], "Expected schema v3; do not blindly rerun a partial migration"
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        rows = db.execute("SELECT version,rules_hash FROM mapping_versions WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL", (location,)).fetchall()
        assert len(rows) == 1, "Expected exactly one active mapping"
        assert rows[0] == (config["mapping_version"], hashlib.sha256(raw).hexdigest()), "Bootstrap JSON must match the existing published version AND source hash"
        assert db.execute("SELECT active FROM locations WHERE id=?", (location,)).fetchone() == (1,)
        # Preserve every existing column/value, not just row counts. The only
        # changes permitted are additive columns/tables and the schema ledger.
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'") if not r[0].startswith("sqlite_") and r[0] != "schema_migrations"]
        snapshot = {}
        for table in tables:
            assert table.replace("_", "").isalnum()
            columns = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
            query = 'SELECT ' + ','.join('"' + c + '"' for c in columns) + f' FROM "{table}"'
            snapshot[table] = (query, sorted(db.execute(query).fetchall(), key=repr))
    finally:
        db.close()
    os.environ["ECOAICLE_ALLOW_SCHEMA_MIGRATIONS"] = "1"
    initialize_database()
    back_office_config.bootstrap_published(location, config)
    published = back_office_config.load_published(location)
    assert published == config
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
    try:
        assert [r[0] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version")] == [1, 2, 3, 4]
        assert db.execute("PRAGMA quick_check").fetchone()[0] == "ok"
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
        for table, (query, expected) in snapshot.items():
            assert sorted(db.execute(query).fetchall(), key=repr) == expected, "Existing data changed: " + table
    finally:
        db.close()
    print("PASS: schema v4, exact published bootstrap, all pre-existing values preserved, integrity and foreign keys")


if __name__ == "__main__":
    main()
