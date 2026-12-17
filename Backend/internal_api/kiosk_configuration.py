"""Backend-only configuration lifecycle. Existing global administrator boundary applies.

No public Kiosk URL routes, credentials, inferred approvals or cross-location fallback.
Published Rulebooks and AI revisions are references; snapshots are immutable copies.
"""
from __future__ import annotations
import hashlib
import json
import secrets
from dataclasses import asdict
from fastapi import HTTPException
from .database import connect_database, mapping_version_row_id
from . import ai_configuration
from .mapping_config import validate_location_config, MappingConfigError, MAPPABLE_WASTE_CATEGORIES
from .provider_router import ensure_inference_allowed
from .provider_policy import ProviderBlocked


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def content_hash(value):
    try:
        return hashlib.sha256(canonical(value).encode()).hexdigest()
    except (TypeError, ValueError):
        fail(422, "invalid_configuration_json")


def fail(status, code):
    raise HTTPException(status, detail={"error": code})


def _location(db, location_id, active_required=True):
    loc = db.execute("SELECT * FROM locations WHERE id=?", (location_id,)).fetchone()
    if not loc: fail(404, "location_not_found")
    if active_required and not loc["active"]: fail(422, "location_inactive")
    return dict(loc)


def _ai(db, version):
    row = db.execute("SELECT * FROM ai_configuration WHERE version=?", (version,)).fetchone()
    if not row: fail(422, "ai_revision_not_found")
    settings = ai_configuration.AISettings(row["version"], row["provider"], row["model"], row["timeout_seconds"])
    ai_configuration.validate(settings.provider, settings.model, settings.timeout_seconds)
    ensure_inference_allowed(settings)
    return settings


def validate_mapping(db, location_id, raw, complete=True):
    """Retain the existing strict safety validator; do not infer bin roles."""
    allowed = {"schema_version","location_id","location_name","mapping_version","enabled",
               "object_name_overrides","classification_policy","bins","category_mapping",
               "mapping_rulebook","food_contamination_flow","preparation"}
    if not isinstance(raw, dict) or set(raw)-allowed: fail(422, "unsupported_configuration_fields")
    try:
        cfg = validate_location_config(raw, expected_location_id=location_id)
    except (MappingConfigError, TypeError, ValueError):
        fail(422, "invalid_mapping_configuration")
    loc = _location(db, location_id)
    bins = [dict(b) for b in db.execute("SELECT * FROM bins WHERE location_id=? ORDER BY id", (location_id,))]
    if cfg.location_name != loc["name"]: fail(422, "configuration_location_name_mismatch")
    if set(cfg.bins) != {b["id"] for b in bins}: fail(422, "configuration_bins_must_match_database")
    for b in bins:
        c = cfg.bins[b["id"]]
        if (c.enabled, str(c.bin_number), c.bin_name) != (bool(b["active"]), b["bin_number"], b["name"]):
            fail(422, "configuration_bin_metadata_mismatch")
    if complete:
        if not cfg.mapping_rulebook.get("ordered_rules"): fail(422, "complete_published_rulebook_required")
        if set(cfg.category_mapping) != set(MAPPABLE_WASTE_CATEGORIES): fail(422, "incomplete_category_mapping")
    return cfg, loc, bins


def _rulebook_provenance(db, mapping_id):
    row = db.execute("SELECT publisher,confirmed_at FROM rulebook_publications WHERE mapping_version_id=?", (mapping_id,)).fetchone()
    return {"id":mapping_id, "publication_provenance":"admin_self_published" if row else "legacy_unknown",
            "publisher":row["publisher"] if row else None, "confirmed_at":row["confirmed_at"] if row else None}


def _build(db, location_id, mapping_version, ai_version):
    row = db.execute("SELECT * FROM mapping_versions WHERE location_id=? AND version=? AND activated_at IS NOT NULL", (location_id, mapping_version)).fetchone()
    if not row or not row["config_json"]: fail(422, "published_rulebook_required")
    raw = json.loads(row["config_json"])
    cfg, loc, bins = validate_mapping(db, location_id, raw)
    settings = _ai(db, ai_version)
    # Only public/non-secret location fields, immutable physical-bin metadata and references.
    snapshot = {"location": {k: loc[k] for k in ("id", "name", "timezone", "description")},
                "physical_bins": bins, "mapping": raw, "ai": asdict(settings),
                "rulebook": _rulebook_provenance(db, row["id"])}
    return snapshot, row["id"], settings


def _endpoint(db, location_id, create=False):
    row = db.execute("SELECT * FROM kiosk_endpoints WHERE location_id=?", (location_id,)).fetchone()
    if row is None and create:
        db.execute("INSERT INTO kiosk_endpoints(id,location_id) VALUES(?,?)", (secrets.token_urlsafe(24), location_id))
        row = db.execute("SELECT * FROM kiosk_endpoints WHERE location_id=?", (location_id,)).fetchone()
    return dict(row) if row else None


def get(location_id):
    db = connect_database()
    try:
        _location(db, location_id, active_required=False)
        endpoint = _endpoint(db, location_id)
        draft = db.execute("SELECT * FROM kiosk_configuration_drafts WHERE location_id=?", (location_id,)).fetchone()
        return {"endpoint": endpoint, "draft": dict(draft) if draft else None,
                "authorization_scope": "existing_global_administrator"}
    finally: db.close()


def save_draft(location_id, mapping_version, ai_version, expected_revision, actor):
    db = connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        _location(db, location_id)
        _build(db, location_id, mapping_version, ai_version)
        endpoint = _endpoint(db, location_id, True)
        if endpoint["draft_revision"] != expected_revision: fail(409, "draft_revision_conflict")
        db.execute("UPDATE kiosk_endpoints SET draft_revision=draft_revision+1 WHERE id=?", (endpoint["id"],))
        db.execute("INSERT INTO kiosk_configuration_drafts(location_id,mapping_version,ai_configuration_version,revision,actor) VALUES(?,?,?,?,?) ON CONFLICT(location_id) DO UPDATE SET mapping_version=excluded.mapping_version,ai_configuration_version=excluded.ai_configuration_version,revision=excluded.revision,actor=excluded.actor,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",
                   (location_id, mapping_version, ai_version, expected_revision+1, actor))
        db.commit()
        return {"draft_revision": expected_revision+1, "endpoint": endpoint}
    except Exception:
        db.rollback(); raise
    finally: db.close()


def validate_draft(location_id):
    db = connect_database()
    try:
        db.execute("BEGIN")
        row = db.execute("SELECT * FROM kiosk_configuration_drafts WHERE location_id=?", (location_id,)).fetchone()
        if not row: fail(404, "draft_not_found")
        snapshot, _, _ = _build(db, location_id, row["mapping_version"], row["ai_configuration_version"])
        endpoint = _endpoint(db, location_id)
        return {"valid": True, "content_hash": content_hash(snapshot), "draft_revision": row["revision"],
                "activation_revision": endpoint["revision"], "snapshot": snapshot,
                "confirmation_required": True}
    finally: db.close()


def _confirmed(confirmed, supplied_hash, actual_hash):
    if confirmed is not True: fail(422, "explicit_administrator_confirmation_required")
    if supplied_hash != actual_hash: fail(409, "configuration_content_changed")


def _event(db, endpoint, version, action, actor, now):
    db.execute("INSERT INTO kiosk_activation_events(location_id,kiosk_id,revision,action,previous_version_id,configuration_version_id,content_hash,publisher,confirmed_at) VALUES(?,?,?,?,?,?,?,?,?)",
               (endpoint["location_id"], endpoint["id"], endpoint["revision"]+1, action, endpoint["active_version_id"], version["id"], version["content_hash"], actor, now))
    detail = canonical({"location_id":endpoint["location_id"], "configuration_version_id":version["id"], "content_hash":version["content_hash"], "revision":endpoint["revision"]+1})
    db.execute("INSERT INTO configuration_audit(version,actor,action,detail_json,resource_type,resource_id) VALUES(?,?,?,?,?,?)",
               (version["ai_configuration_version"], actor, action, detail, "kiosk_configuration", endpoint["location_id"]))


def publish(location_id, expected_draft_revision, expected_revision, supplied_hash, confirmed, actor):
    db = connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        endpoint = _endpoint(db, location_id)
        if not endpoint or endpoint["revision"] != expected_revision: fail(409, "activation_revision_conflict")
        draft = db.execute("SELECT * FROM kiosk_configuration_drafts WHERE location_id=?", (location_id,)).fetchone()
        if not draft: fail(404, "draft_not_found")
        if draft["revision"] != expected_draft_revision: fail(409, "draft_revision_conflict")
        snapshot, mapping_id, settings = _build(db, location_id, draft["mapping_version"], draft["ai_configuration_version"])
        digest = content_hash(snapshot)
        _confirmed(confirmed, supplied_hash, digest)
        now = db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
        ident = secrets.token_urlsafe(24)
        db.execute("INSERT INTO kiosk_configuration_versions(id,location_id,mapping_version_id,ai_configuration_version,snapshot_json,content_hash,provenance,publisher,published_at) VALUES(?,?,?,?,?,?,'admin_self_published',?,?)",
                   (ident, location_id, mapping_id, settings.version, canonical(snapshot), digest, actor, now))
        version = {"id":ident,"content_hash":digest,"ai_configuration_version":settings.version}
        _event(db, endpoint, version, "publish", actor, now)
        db.execute("UPDATE kiosk_endpoints SET status='active',active_version_id=?,revision=revision+1 WHERE id=?", (ident, endpoint["id"]))
        db.execute("DELETE FROM kiosk_configuration_drafts WHERE location_id=?", (location_id,))
        db.commit()
        return {"kiosk_id":endpoint["id"], "configuration_version_id":ident, "content_hash":digest, "revision":expected_revision+1}
    except Exception:
        db.rollback(); raise
    finally: db.close()


def versions(location_id):
    db = connect_database()
    try:
        _location(db, location_id, active_required=False)
        return [dict(r) for r in db.execute("SELECT * FROM kiosk_configuration_versions WHERE location_id=? ORDER BY created_at,id", (location_id,))]
    finally: db.close()


def transition(location_id, version_id, expected_revision, supplied_hash, confirmed, actor, action="rollback"):
    if action not in {"rollback", "deactivate"}: fail(422, "invalid_transition")
    db = connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        endpoint = _endpoint(db, location_id)
        if not endpoint or endpoint["revision"] != expected_revision: fail(409, "activation_revision_conflict")
        version = db.execute("SELECT * FROM kiosk_configuration_versions WHERE id=? AND location_id=?", (version_id, location_id)).fetchone()
        if not version: fail(404, "configuration_version_not_found")
        if version["provenance"] != "admin_self_published": fail(422, "legacy_version_requires_explicit_republication")
        _confirmed(confirmed, supplied_hash, version["content_hash"])
        if action == "rollback":
            snapshot = json.loads(version["snapshot_json"])
            if content_hash(snapshot) != version["content_hash"]: fail(503, "configuration_integrity_error")
            validate_mapping(db, location_id, snapshot["mapping"])
            _ai(db, version["ai_configuration_version"])
        elif endpoint["active_version_id"] != version_id: fail(409, "active_version_changed")
        now = db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
        _event(db, endpoint, version, action, actor, now)
        db.execute("UPDATE kiosk_endpoints SET active_version_id=?,status=?,revision=revision+1 WHERE id=?",
                   (version_id, "disabled" if action=="deactivate" else "active", endpoint["id"]))
        db.commit()
        return {"kiosk_id":endpoint["id"], "configuration_version_id":version_id, "revision":expected_revision+1}
    except Exception:
        db.rollback(); raise
    finally: db.close()


def resolve_endpoint(kiosk_id):
    """Public stable identifier selects exactly one location; never a default."""
    db = connect_database()
    try:
        row = db.execute("SELECT location_id,status FROM kiosk_endpoints WHERE id=?", (kiosk_id,)).fetchone()
        if not row: fail(404, "kiosk_not_found")
        if row["status"] != "active": fail(503, "kiosk_inactive")
        location_id = row["location_id"]
    finally: db.close()
    try:
        active = resolve_active(location_id)
    except ProviderBlocked as exc:
        fail(exc.status_code, exc.code)
    if active is None: fail(503, "kiosk_configuration_required")
    return location_id, active


def public_endpoint(kiosk_id):
    location_id, (version, snapshot, _) = resolve_endpoint(kiosk_id)
    return {"kiosk_id": kiosk_id, "location_id": location_id,
            "location_name": snapshot["location"]["name"],
            "configuration_version_id": version["id"], "mapping_version": snapshot["mapping"]["mapping_version"]}


def resolve_active(location_id):
    """Trusted server selection only; never fall back after deactivation."""
    db = connect_database()
    try:
        row = db.execute("SELECT v.*,e.status,l.active AS location_active FROM kiosk_endpoints e JOIN locations l ON l.id=e.location_id LEFT JOIN kiosk_configuration_versions v ON v.id=e.active_version_id AND v.location_id=e.location_id WHERE e.location_id=?", (location_id,)).fetchone()
        if row is None: return None  # Unmigrated single-location deployment path.
        if not row["location_active"] or row["status"]=="disabled": fail(503, "kiosk_inactive")
        if row["status"]=="reserved": return None
        snapshot = json.loads(row["snapshot_json"])
        if content_hash(snapshot)!=row["content_hash"]: fail(503, "configuration_integrity_error")
        settings = _ai(db, row["ai_configuration_version"])
        if asdict(settings)!=snapshot["ai"]: fail(503, "ai_configuration_integrity_error")
        return dict(row), snapshot, settings
    finally: db.close()


def observe_legacy(config, settings):
    """Record the exact observed pair, NOT an approval or endpoint activation.

    Read by exact mapping version, not latest. No historical scans are backfilled.
    """
    db = connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        if _ai(db, settings.version) != settings: fail(503, "ai_snapshot_mismatch")
        row = db.execute("SELECT * FROM mapping_versions WHERE id=? AND location_id=? AND activated_at IS NOT NULL", (mapping_version_row_id(config.location_id, config.mapping_version), config.location_id)).fetchone()
        if not row or not row["config_json"]: fail(503, "published_mapping_snapshot_missing")
        raw = json.loads(row["config_json"])
        if validate_location_config(raw, expected_location_id=config.location_id)!=config: fail(503, "mapping_snapshot_mismatch")
        snapshot = {"location":{"id":config.location_id,"name":config.location_name},
                    "physical_bins":raw["bins"], "mapping":raw, "ai":asdict(settings),
                    "rulebook":_rulebook_provenance(db, row["id"])}
        digest = content_hash(snapshot)
        old = db.execute("SELECT id FROM kiosk_configuration_versions WHERE location_id=? AND content_hash=? AND provenance='legacy_unknown'", (config.location_id, digest)).fetchone()
        ident = old["id"] if old else secrets.token_urlsafe(24)
        if old is None:
            db.execute("INSERT INTO kiosk_configuration_versions(id,location_id,mapping_version_id,ai_configuration_version,snapshot_json,content_hash,provenance) VALUES(?,?,?,?,?,?,'legacy_unknown')",
                       (ident, config.location_id, row["id"], settings.version, canonical(snapshot), digest))
        db.commit()
        return ident, digest
    except Exception:
        db.rollback(); raise
    finally: db.close()
