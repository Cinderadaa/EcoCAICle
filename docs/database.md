# Database schema and persistence

[Documentation index](README.md)

## Storage architecture

SQLite v4 is implemented in `Backend/internal_api/database.py` and `schema/v1.sql` through `v4.sql`. No separate database server is required. `connect_database()` enables foreign keys, WAL journaling, a 10,000 ms busy timeout and autocommit (`isolation_level=None`); multi-statement writes explicitly use transactions. The database directory is chmod 0700, database file 0600.

Default path: `$XDG_DATA_HOME/ecoaicle/ecoaicle.sqlite3`, otherwise `~/.local/share/ecoaicle/ecoaicle.sqlite3`. `ECOAICLE_DATABASE_PATH` overrides it. Compose fixes it to `/var/lib/ecoaicle/sqlite/ecoaicle.sqlite3` in a dedicated external volume.

Image bytes remain on disk, not in SQLite. Scan history and human annotations still read JSONL, not relational tables.

## ER diagram

Solid relationships below represent foreign keys. The application also associates JSONL records/images by `request_id`; JSONL has no database-enforced FK.

```mermaid
erDiagram
  locations ||--o{ bins : contains
  locations ||--o{ mapping_versions : versions
  locations ||--o| mapping_drafts : draft
  locations ||--o{ scans : captures
  mapping_versions ||--o{ scans : governs
  scans ||--o| image_assets : image
  scans ||--o{ inference_attempts : attempts
  inference_attempts ||--o| classification_results : result
  classification_results ||--o| mapping_decisions : maps
  scans ||--o{ mapping_decisions : audits
  mapping_versions ||--o{ mapping_decisions : policy
  bins o|--o{ mapping_decisions : destination
  scans ||--o| review_decisions : relational_review
  bins o|--o{ review_decisions : expected_bin
  admin_users ||--o{ admin_sessions : authenticates
  ai_configuration ||--o{ configuration_audit : anchors
  locations {
    TEXT id PK
    TEXT name
    TEXT timezone
    INTEGER active
    TEXT description
  }
  bins {
    TEXT id PK
    TEXT location_id FK
    TEXT bin_number
    TEXT name
    TEXT waste_stream
    INTEGER active
  }
  mapping_versions {
    TEXT id PK
    TEXT location_id FK
    TEXT version
    TEXT rules_hash
    TEXT activated_at
    TEXT retired_at
    TEXT config_json
  }
  scans {
    TEXT id PK
    TEXT location_id FK
    TEXT mapping_version_id FK
    TEXT captured_at
    TEXT status
    TEXT classification_status
  }
  corporate_oauth_transactions {
    TEXT state_hash PK
    TEXT binding_hash
    TEXT code_verifier
    TEXT redirect_uri
    INTEGER expires_at
  }
  corporate_sessions {
    TEXT token_hash PK
    TEXT subject
    TEXT username
    TEXT roles_json
    TEXT csrf_token
    INTEGER expires_at
  }
```

Corporate sessions/transactions do not reference local `admin_users`. `configuration_audit.actor` is an issuer/subject identifier string, not a local-user FK. Audit rows for mapping operations reference the current AI version as a shared schema anchor; this does not mean those operations changed AI settings.

## Complete table inventory

| Table | Keys / principal columns and constraints |
|---|---|
| `schema_migrations` | Integer `version` PK, `name`, UTC `applied_at` |
| `locations` | Text `id` PK; nonempty name, timezone, active 0/1, timestamps; v4 description |
| `bins` | Text `id` PK; location FK; nonempty number/name/waste_stream; active, display order, timestamps; unique `(location_id,bin_number)` and `(id,location_id)`; v4 color/instructions |
| `mapping_versions` | Text `id` (`location:version`) PK; location FK; version/rules hash; activation/retirement; unique location/version and id/location; v4 validated JSON snapshot |
| `mapping_drafts` | Location PK/FK; validated JSON syntax `config_json`, actor, updated timestamp; at most one draft/location |
| `scans` | Text request ID PK; location + mapping version FKs; captured/status/classification/source; composite unique keys enforce location/version consistency |
| `image_assets` | Text ID PK; one asset per scan; unique relative object key; MIME/bytes/SHA-256/dimensions; save status enum; retention/deletion metadata |
| `inference_attempts` | Text ID PK; scan FK; unique `(scan_id,sequence)`; legacy nullable detector fields, input source, provider/model/prompt, latency/error/raw reference |
| `classification_results` | Text ID PK; unique attempt FK tied to same scan; Thai name/category/subtype/condition/resin/confidence/food/liquid/visibility; JSON candidates |
| `mapping_decisions` | Text ID PK; one per classification; composite scan/location/version FKs; optional destination bin in same location; status/reason/rule/fallback/override metadata |
| `review_decisions` | Text ID PK; one per scan; location, reviewer/time, expected category/subtype/bin, correctness/reason/notes; present in schema, not populated by active JSONL annotation submit |
| `admin_users` | Integer ID PK; unique username, scrypt password hash, administrator-only role, active; development/test only |
| `admin_sessions` | SHA-256 token hash PK; user FK with cascade delete, CSRF token, integer expiry |
| `admin_login_limits` | Bucket PK; attempt count and reset epoch; development local login limits |
| `ai_configuration` | Integer version PK; provider/model/timeout, actor, created timestamp |
| `configuration_audit` | Integer ID PK; AI version FK; actor/action/detail JSON/timestamp; v4 resource type/id |
| `corporate_oauth_transactions` | Hashed state PK and cookie binding; transient plaintext PKCE verifier, callback URI, expiry epoch; no provider token |
| `corporate_sessions` | Hashed opaque token PK; subject/display name/internal roles JSON/CSRF/expiry/time; no provider token |

Confidence CHECKs constrain 0–1, booleans constrain 0/1 where declared, and JSON fields use `json_valid`. Foreign keys use RESTRICT for historical scan/reference data. A partial unique index allows only one active mapping version/location. Scan indexes cover location/status by captured time; destination and audit-resource indexes support lookup; session/transaction expiry indexes support cleanup.

The database is not an ORM abstraction. Read SQL files for exact DDL and `database.py` for the active insert shape. Nullable detector fields and `raw_response_ref` are schema capabilities, not proof of an active detector or retained raw-response store.

## Migrations and bootstrap

| Version | File | Change |
|---|---|---|
| 1 | `Backend/internal_api/schema/v1.sql` | Reference and relational scan/image/inference/classification/mapping/review schema |
| 2 | `.../v2.sql` | Local admin identity/limits/sessions and AI configuration/audit |
| 3 | `.../v3.sql` | Corporate OAuth transactions and opaque sessions |
| 4 | `.../v4.sql` | Location/bin metadata, published JSON snapshots, drafts, audit resource columns/index |

`initialize_database()` reads applied versions and rejects a database newer than v4. Development/test starts apply missing additive migrations with `BEGIN IMMEDIATE`. **Production fails closed if the database is below v4 unless `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=1` is explicitly set for an approved maintenance operation.** Root Compose hardcodes that flag to `0`; the deployment job requires a separate operator confirmation and runs a read-only v4/integrity/published-mapping preflight. No live migration or backup was performed here. After a verified backup and owner approval, run the migration as a one-off task using the release backend image and the existing SQLite volume, then verify integrity and restore readiness before setting the deployment confirmation. v4 uses ALTER TABLE and depends on the migration ledger; do not rerun its SQL manually against an already-migrated database. No down-migration tooling is implemented.

Startup seeds AI version 1 only when absent. For an unseeded deployment location it imports reference locations/bins/mapping from JSON, then fills/loads a published database snapshot. Existing published snapshots win. New Back Office locations are not automatically configured kiosk deployments.

## Filesystem and JSONL

`Backend/internal_api/inference_storage.py` uses:

```text
<ECOAICLE_STORAGE_ROOT>/
  images/YYYY/MM/DD/<request_id>.<signature-derived-extension>
  logs/inference.jsonl
  review/ground_truth.jsonl
  review/ground_truth_annotations.jsonl
  review/ground_truth_annotations.lock
```

Default root `/tmp/ecoaicle-phase4-data`; Compose `/var/lib/ecoaicle/phase4`. Root must be outside application source. Directories use 0700, files 0600. Image writes use exclusive temporary files, flush/fsync, then atomic replace. JSONL appends use thread locking and POSIX file locking plus flush/fsync. Review read-check-append uses a separate exclusive lock on supported POSIX systems.

Inference records preserve relative image ID, request/timestamp/location, save status, normalized classification, candidates, provider/model/config revision/prompt, mapping version/reason, review flags, timings and safe error types. Ground-truth seeds intentionally have null human labels; predictions are not ground truth. Annotation records are append-only revisions with authenticated reviewer ID, action, category and note.

Original images remain retained on downstream provider/mapping failure. The processed model image is in-memory only. Width/height and other schema columns may remain null if not supplied; schema presence is not a guarantee of complete historical metadata.

## Consistency and recovery

There is no atomic transaction across image files, seed JSONL, inference JSONL and SQLite:

1. Image save is required before model invocation.
2. Seed append is best effort.
3. Inference append is required; failure returns 503.
4. `persist_scan_record()` atomically writes relational rows, but caller treats its failure as best effort.
5. Review annotations are not copied to `review_decisions` automatically.

Therefore row counts can legitimately diverge and orphaned images/seeds can exist. No automatic replay/reconciliation job is provided. Preserve request IDs when investigating; do not delete or edit append-only evidence to force matching counts.

## Backup, restore and retention

**Owner procedures, not repository automation:** back up both external volumes consistently, using SQLite's backup API or an approved quiesced procedure. Copying a live `.sqlite3` file alone can omit WAL data. Snapshot images/JSONL/annotations together and retain schema version/image release metadata. Encrypt and access-control backups; they contain images, identity information and session/PKCE material.

Restore into an isolated target first. Check SQLite integrity/foreign keys, migration version, published location configuration, image availability and JSONL/SQLite request associations before enabling traffic. Old binaries may reject v4/newer data; image rollback is not database rollback. Restoring sessions can resurrect previously valid sessions until expiry; include an owner-approved revocation plan.

`ECOAICLE_RETENTION_DAYS` is advisory configuration only. No scheduled deletion, compaction, encryption-at-rest or backup/restore implementation is included. Never use `docker compose down -v` or volume pruning as an application recovery strategy.
