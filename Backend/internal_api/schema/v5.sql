-- Additive Phase 2. Existing scans/versions retain unknown legacy provenance.
CREATE TABLE rulebook_publications (
    id TEXT PRIMARY KEY,
    mapping_version_id TEXT NOT NULL UNIQUE,
    location_id TEXT NOT NULL,
    content_hash TEXT NOT NULL CHECK(length(content_hash)=64),
    publisher TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    FOREIGN KEY(mapping_version_id,location_id) REFERENCES mapping_versions(id,location_id)
);
CREATE TABLE kiosk_configuration_versions (
    id TEXT PRIMARY KEY,
    location_id TEXT NOT NULL REFERENCES locations(id),
    mapping_version_id TEXT NOT NULL,
    ai_configuration_version INTEGER NOT NULL REFERENCES ai_configuration(version),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    content_hash TEXT NOT NULL CHECK(length(content_hash)=64),
    provenance TEXT NOT NULL CHECK(provenance IN ('admin_self_published','legacy_unknown')),
    publisher TEXT,
    published_at TEXT,
    created_at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    UNIQUE(id,location_id),
    FOREIGN KEY(mapping_version_id,location_id) REFERENCES mapping_versions(id,location_id),
    CHECK((provenance='admin_self_published' AND publisher IS NOT NULL AND published_at IS NOT NULL)
       OR (provenance='legacy_unknown' AND publisher IS NULL AND published_at IS NULL))
);
CREATE UNIQUE INDEX idx_legacy_snapshot_content ON kiosk_configuration_versions(location_id,content_hash)
    WHERE provenance='legacy_unknown';
CREATE TABLE kiosk_endpoints (
    id TEXT PRIMARY KEY,
    location_id TEXT NOT NULL UNIQUE REFERENCES locations(id),
    status TEXT NOT NULL DEFAULT 'reserved' CHECK(status IN ('reserved','active','disabled')),
    active_version_id TEXT,
    revision INTEGER NOT NULL DEFAULT 0 CHECK(revision>=0),
    draft_revision INTEGER NOT NULL DEFAULT 0 CHECK(draft_revision>=0),
    FOREIGN KEY(active_version_id,location_id) REFERENCES kiosk_configuration_versions(id,location_id),
    CHECK(status!='active' OR active_version_id IS NOT NULL)
);
CREATE TABLE kiosk_configuration_drafts (
    location_id TEXT PRIMARY KEY REFERENCES locations(id),
    mapping_version TEXT NOT NULL,
    ai_configuration_version INTEGER NOT NULL REFERENCES ai_configuration(version),
    revision INTEGER NOT NULL CHECK(revision>0),
    actor TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT(strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE kiosk_activation_events (
    id INTEGER PRIMARY KEY,
    location_id TEXT NOT NULL REFERENCES locations(id),
    kiosk_id TEXT NOT NULL REFERENCES kiosk_endpoints(id),
    revision INTEGER NOT NULL,
    action TEXT NOT NULL CHECK(action IN ('publish','rollback','deactivate')),
    previous_version_id TEXT REFERENCES kiosk_configuration_versions(id),
    configuration_version_id TEXT NOT NULL REFERENCES kiosk_configuration_versions(id),
    content_hash TEXT NOT NULL CHECK(length(content_hash)=64),
    publisher TEXT NOT NULL,
    confirmed_at TEXT NOT NULL,
    UNIQUE(kiosk_id,revision),
    FOREIGN KEY(configuration_version_id,location_id) REFERENCES kiosk_configuration_versions(id,location_id),
    FOREIGN KEY(previous_version_id,location_id) REFERENCES kiosk_configuration_versions(id,location_id)
);
ALTER TABLE scans ADD COLUMN kiosk_configuration_version_id TEXT REFERENCES kiosk_configuration_versions(id);
CREATE INDEX idx_scans_kiosk_configuration ON scans(kiosk_configuration_version_id);
CREATE TRIGGER immutable_kiosk_version_update BEFORE UPDATE ON kiosk_configuration_versions
BEGIN SELECT RAISE(ABORT,'immutable_kiosk_configuration'); END;
CREATE TRIGGER immutable_kiosk_version_delete BEFORE DELETE ON kiosk_configuration_versions
BEGIN SELECT RAISE(ABORT,'immutable_kiosk_configuration'); END;
CREATE TRIGGER immutable_kiosk_event_update BEFORE UPDATE ON kiosk_activation_events
BEGIN SELECT RAISE(ABORT,'immutable_kiosk_event'); END;
CREATE TRIGGER immutable_kiosk_event_delete BEFORE DELETE ON kiosk_activation_events
BEGIN SELECT RAISE(ABORT,'immutable_kiosk_event'); END;
CREATE TRIGGER immutable_rulebook_publication_update BEFORE UPDATE ON rulebook_publications
BEGIN SELECT RAISE(ABORT,'immutable_rulebook_publication'); END;
CREATE TRIGGER immutable_rulebook_publication_delete BEFORE DELETE ON rulebook_publications
BEGIN SELECT RAISE(ABORT,'immutable_rulebook_publication'); END;
CREATE TRIGGER immutable_published_mapping BEFORE UPDATE OF config_json,rules_hash ON mapping_versions
WHEN OLD.config_json IS NOT NULL AND (NEW.config_json IS NOT OLD.config_json OR NEW.rules_hash IS NOT OLD.rules_hash)
BEGIN SELECT RAISE(ABORT,'immutable_published_mapping'); END;
CREATE TRIGGER immutable_referenced_ai BEFORE UPDATE ON ai_configuration
WHEN EXISTS(SELECT 1 FROM kiosk_configuration_versions WHERE ai_configuration_version=OLD.version)
BEGIN SELECT RAISE(ABORT,'immutable_referenced_ai'); END;
CREATE TRIGGER stable_kiosk_identity BEFORE UPDATE OF id,location_id ON kiosk_endpoints
WHEN NEW.id IS NOT OLD.id OR NEW.location_id IS NOT OLD.location_id
BEGIN SELECT RAISE(ABORT,'immutable_kiosk_identity'); END;
CREATE TRIGGER activate_only_confirmed_version BEFORE UPDATE OF active_version_id,status ON kiosk_endpoints
WHEN NEW.status='active' AND NOT EXISTS(SELECT 1 FROM kiosk_configuration_versions v
 WHERE v.id=NEW.active_version_id AND v.location_id=NEW.location_id AND v.provenance='admin_self_published')
BEGIN SELECT RAISE(ABORT,'unconfirmed_configuration'); END;
CREATE TRIGGER insert_only_confirmed_active_version BEFORE INSERT ON kiosk_endpoints
WHEN NEW.status='active' AND NOT EXISTS(SELECT 1 FROM kiosk_configuration_versions v
 WHERE v.id=NEW.active_version_id AND v.location_id=NEW.location_id AND v.provenance='admin_self_published')
BEGIN SELECT RAISE(ABORT,'unconfirmed_configuration'); END;
CREATE TRIGGER scan_configuration_consistency BEFORE INSERT ON scans
WHEN NEW.kiosk_configuration_version_id IS NOT NULL AND NOT EXISTS(
 SELECT 1 FROM kiosk_configuration_versions v WHERE v.id=NEW.kiosk_configuration_version_id
 AND v.location_id=NEW.location_id AND v.mapping_version_id=NEW.mapping_version_id)
BEGIN SELECT RAISE(ABORT,'scan_configuration_mismatch'); END;
CREATE TRIGGER scan_provenance_immutable BEFORE UPDATE OF kiosk_configuration_version_id,location_id,mapping_version_id ON scans
WHEN NEW.kiosk_configuration_version_id IS NOT OLD.kiosk_configuration_version_id
 OR NEW.location_id IS NOT OLD.location_id OR NEW.mapping_version_id IS NOT OLD.mapping_version_id
BEGIN SELECT RAISE(ABORT,'immutable_scan_provenance'); END;
