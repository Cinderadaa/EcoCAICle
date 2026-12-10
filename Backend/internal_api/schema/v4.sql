-- Durable Back Office configuration snapshots and drafts. Additive only.
ALTER TABLE locations ADD COLUMN description TEXT NOT NULL DEFAULT '';
ALTER TABLE bins ADD COLUMN color TEXT NOT NULL DEFAULT '#64748b';
ALTER TABLE bins ADD COLUMN instructions TEXT NOT NULL DEFAULT '';
ALTER TABLE mapping_versions ADD COLUMN config_json TEXT CHECK (config_json IS NULL OR json_valid(config_json));
ALTER TABLE configuration_audit ADD COLUMN resource_type TEXT NOT NULL DEFAULT 'ai_configuration';
ALTER TABLE configuration_audit ADD COLUMN resource_id TEXT NOT NULL DEFAULT '';

CREATE TABLE IF NOT EXISTS mapping_drafts (
    location_id TEXT PRIMARY KEY,
    config_json TEXT NOT NULL CHECK (json_valid(config_json)),
    actor TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    FOREIGN KEY (location_id) REFERENCES locations(id) ON DELETE RESTRICT
);
CREATE INDEX IF NOT EXISTS idx_configuration_audit_resource
    ON configuration_audit(resource_type, resource_id, id DESC);
