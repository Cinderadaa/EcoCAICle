#!/usr/bin/env python3
"""Operator-only v4 -> v5 migration, using a pinned schema-v5 backend image.

Never invoked by deployment/startup automatically. Requires a separately verified
consistent SQLite/storage backup, restore rehearsal and an approved write window.
Use stdin with the release image as for migrate-v4.py; this script is not bundled.
No bootstrap, approval backfill, Kiosk activation or provider calls are performed.
"""
import os
import sqlite3
from pathlib import Path
from internal_api.database import initialize_database, SCHEMA_VERSION


def main():
    if SCHEMA_VERSION != 5:
        raise RuntimeError("A schema-v5 release is required")
    if (os.environ.get("ECOAICLE_APPROVE_V5_MIGRATION") != "1"
            or os.environ.get("ECOAICLE_V5_BACKUP_VERIFIED") != "1"):
        raise RuntimeError("Explicit migration approval and verified backup required")
    path = Path(os.environ["ECOAICLE_DATABASE_PATH"]).resolve(strict=True)
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
    try:
        versions = [r[0] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version")]
        if versions != [1,2,3,4]: raise RuntimeError("Expected complete schema v4; no writes performed")
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok": raise RuntimeError("SQLite integrity preflight failed")
        if db.execute("PRAGMA foreign_key_check").fetchall(): raise RuntimeError("Foreign-key preflight failed")
        snapshot = {}
        for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            if table.startswith("sqlite_") or table == "schema_migrations": continue
            if not table.replace("_", "").isalnum(): raise RuntimeError("Unexpected table identifier")
            columns = [r[1] for r in db.execute(f'PRAGMA table_info("{table}")')]
            query = 'SELECT '+','.join('"'+c.replace('"','""')+'"' for c in columns)+f' FROM "{table}"'
            snapshot[table] = (query, sorted(db.execute(query).fetchall(), key=repr))
    finally:
        db.close()
    # This operator process alone opts into the existing startup migration guard.
    previous = os.environ.get("ECOAICLE_ALLOW_SCHEMA_MIGRATIONS")
    os.environ["ECOAICLE_ALLOW_SCHEMA_MIGRATIONS"] = "1"
    try:
        initialize_database(path)
    finally:
        if previous is None: os.environ.pop("ECOAICLE_ALLOW_SCHEMA_MIGRATIONS",None)
        else: os.environ["ECOAICLE_ALLOW_SCHEMA_MIGRATIONS"] = previous
    db = sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)
    try:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok": raise RuntimeError("Post-migration integrity check failed")
        if db.execute("PRAGMA foreign_key_check").fetchall(): raise RuntimeError("Post-migration foreign-key check failed")
        if [r[0] for r in db.execute("SELECT version FROM schema_migrations ORDER BY version")] != [1,2,3,4,5]:
            raise RuntimeError("Unexpected post-migration schema ledger")
        for table,(query,expected) in snapshot.items():
            if sorted(db.execute(query).fetchall(),key=repr) != expected:
                raise RuntimeError("Existing data changed: "+table)
        for table in ("rulebook_publications","kiosk_configuration_versions","kiosk_endpoints","kiosk_configuration_drafts","kiosk_activation_events"):
            if db.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]:
                raise RuntimeError("Unexpected automatic configuration/approval creation")
        if db.execute("SELECT count(*) FROM scans WHERE kiosk_configuration_version_id IS NOT NULL").fetchone()[0]:
            raise RuntimeError("Unexpected historical provenance backfill")
    finally:
        db.close()
    print("PASS: schema v5; existing values preserved; no approval/provenance backfill or activation")


if __name__ == "__main__":
    main()
