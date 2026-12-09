-- SQLite schema v1. Object bytes stay in filesystem/object storage.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS locations (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    timezone TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
);

CREATE TABLE IF NOT EXISTS bins (
    id TEXT PRIMARY KEY,
    location_id TEXT NOT NULL,
    bin_number TEXT NOT NULL CHECK (length(trim(bin_number)) > 0),
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    waste_stream TEXT NOT NULL CHECK (length(trim(waste_stream)) > 0),
    active INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),
    display_order INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (location_id, bin_number),
    UNIQUE (id, location_id),
    FOREIGN KEY (location_id) REFERENCES locations (id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS mapping_versions (
    id TEXT PRIMARY KEY,
    location_id TEXT NOT NULL,
    version TEXT NOT NULL CHECK (length(trim(version)) > 0),
    rules_hash TEXT NOT NULL CHECK (length(trim(rules_hash)) > 0),
    activated_at TEXT,
    retired_at TEXT,
    UNIQUE (location_id, version),
    UNIQUE (id, location_id),
    CHECK (retired_at IS NULL OR activated_at IS NOT NULL),
    CHECK (retired_at IS NULL OR retired_at >= activated_at),
    FOREIGN KEY (location_id) REFERENCES locations (id) ON DELETE RESTRICT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_mapping_versions_one_active
    ON mapping_versions (location_id)
    WHERE activated_at IS NOT NULL AND retired_at IS NULL;

CREATE TABLE IF NOT EXISTS scans (
    id TEXT PRIMARY KEY,
    location_id TEXT NOT NULL,
    mapping_version_id TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK (length(trim(status)) > 0),
    classification_status TEXT NOT NULL CHECK (length(trim(classification_status)) > 0),
    source TEXT NOT NULL CHECK (length(trim(source)) > 0),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (id, location_id),
    UNIQUE (id, location_id, mapping_version_id),
    FOREIGN KEY (location_id) REFERENCES locations (id) ON DELETE RESTRICT,
    FOREIGN KEY (mapping_version_id, location_id)
        REFERENCES mapping_versions (id, location_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS image_assets (
    id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL UNIQUE,
    object_key TEXT NOT NULL UNIQUE CHECK (length(trim(object_key)) > 0),
    mime_type TEXT NOT NULL CHECK (length(trim(mime_type)) > 0),
    byte_size INTEGER NOT NULL CHECK (byte_size >= 0),
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64),
    width INTEGER CHECK (width IS NULL OR width > 0),
    height INTEGER CHECK (height IS NULL OR height > 0),
    save_status TEXT NOT NULL CHECK (
        save_status IN ('pending', 'saved', 'failed', 'delete_pending', 'deleted')
    ),
    retention_until TEXT,
    deleted_at TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (scan_id) REFERENCES scans (id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS inference_attempts (
    id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK (sequence > 0),
    detector_status TEXT,
    detector_count INTEGER CHECK (detector_count IS NULL OR detector_count >= 0),
    detector_confidence REAL CHECK (
        detector_confidence IS NULL OR detector_confidence BETWEEN 0.0 AND 1.0
    ),
    detector_box_json TEXT CHECK (
        detector_box_json IS NULL OR json_valid(detector_box_json)
    ),
    azure_input_source TEXT,
    model_provider TEXT,
    model_identifier TEXT,
    azure_tags_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(azure_tags_json)),
    azure_raw_response_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(azure_raw_response_json)),
    detector_latency_ms INTEGER CHECK (
        detector_latency_ms IS NULL OR detector_latency_ms >= 0
    ),
    azure_latency_ms INTEGER CHECK (azure_latency_ms IS NULL OR azure_latency_ms >= 0),
    total_latency_ms INTEGER CHECK (total_latency_ms IS NULL OR total_latency_ms >= 0),
    error_type TEXT,
    raw_response_ref TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (scan_id, sequence),
    UNIQUE (id, scan_id),
    FOREIGN KEY (scan_id) REFERENCES scans (id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS classification_results (
    id TEXT PRIMARY KEY,
    inference_attempt_id TEXT NOT NULL UNIQUE,
    scan_id TEXT NOT NULL,
    object_name_th TEXT NOT NULL,
    waste_category TEXT NOT NULL,
    normalized_waste_category TEXT,
    material_subtype TEXT,
    visible_condition TEXT,
    resin_code TEXT,
    confidence REAL CHECK (confidence IS NULL OR confidence BETWEEN 0.0 AND 1.0),
    has_food_scraps INTEGER CHECK (has_food_scraps IS NULL OR has_food_scraps IN (0, 1)),
    has_liquid INTEGER CHECK (has_liquid IS NULL OR has_liquid IN (0, 1)),
    visible_object_detected INTEGER CHECK (
        visible_object_detected IS NULL OR visible_object_detected IN (0, 1)
    ),
    top_candidates_json TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(top_candidates_json)),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    UNIQUE (id, scan_id),
    FOREIGN KEY (inference_attempt_id, scan_id)
        REFERENCES inference_attempts (id, scan_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS mapping_decisions (
    id TEXT PRIMARY KEY,
    classification_result_id TEXT NOT NULL UNIQUE,
    scan_id TEXT NOT NULL,
    location_id TEXT NOT NULL,
    mapping_version_id TEXT NOT NULL,
    bin_id TEXT,
    mapping_status TEXT NOT NULL CHECK (length(trim(mapping_status)) > 0),
    mapping_reason TEXT,
    mapping_rule_name TEXT,
    mapping_fallback INTEGER NOT NULL DEFAULT 0 CHECK (mapping_fallback IN (0, 1)),
    object_name_override_applied INTEGER NOT NULL DEFAULT 0 CHECK (
        object_name_override_applied IN (0, 1)
    ),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (classification_result_id, scan_id)
        REFERENCES classification_results (id, scan_id) ON DELETE RESTRICT,
    FOREIGN KEY (scan_id, location_id, mapping_version_id)
        REFERENCES scans (id, location_id, mapping_version_id) ON DELETE RESTRICT,
    FOREIGN KEY (bin_id, location_id)
        REFERENCES bins (id, location_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS review_decisions (
    id TEXT PRIMARY KEY,
    scan_id TEXT NOT NULL UNIQUE,
    location_id TEXT NOT NULL,
    reviewer_id TEXT,
    reviewed_at TEXT NOT NULL,
    expected_category TEXT,
    expected_subtype TEXT,
    expected_bin_id TEXT,
    is_correct INTEGER CHECK (is_correct IS NULL OR is_correct IN (0, 1)),
    correction_reason TEXT,
    notes TEXT,
    FOREIGN KEY (scan_id, location_id)
        REFERENCES scans (id, location_id) ON DELETE RESTRICT,
    FOREIGN KEY (expected_bin_id, location_id)
        REFERENCES bins (id, location_id) ON DELETE RESTRICT
);

CREATE INDEX IF NOT EXISTS idx_scans_location_captured_at
    ON scans (location_id, captured_at DESC);
CREATE INDEX IF NOT EXISTS idx_scans_status_captured_at
    ON scans (status, captured_at DESC);
CREATE INDEX IF NOT EXISTS idx_mapping_decisions_bin
    ON mapping_decisions (bin_id);
