"""Persistent location, bin, and mapping configuration workflows."""
from __future__ import annotations
import hashlib, json, re, sqlite3
from typing import Any
from fastapi import HTTPException
from .database import connect_database, mapping_version_row_id
from .mapping_config import MappingConfigError, validate_location_config

ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")
def _json(v: Any) -> str: return json.dumps(v, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
def _audit(db, actor, action, resource_type, resource_id, detail, actor_display=None):
    ai=db.execute("SELECT MAX(version) version FROM ai_configuration").fetchone()
    if not ai or ai["version"] is None: raise RuntimeError("AI configuration is not initialized for audit foreign key")
    detail=dict(detail)
    if actor_display: detail["actor_display"]=str(actor_display)[:200]
    db.execute("INSERT INTO configuration_audit(version,actor,action,detail_json,resource_type,resource_id) VALUES(?,?,?,?,?,?)",(ai["version"],actor,action,_json(detail),resource_type,resource_id))
def _invalid(exc): raise HTTPException(422,detail={"error":"invalid_mapping_configuration","message":str(exc)[:300]})

def list_locations():
    db=connect_database()
    try:
        out=[]
        for r in db.execute("SELECT * FROM locations ORDER BY id").fetchall():
            v=dict(r); loc=r["id"]
            v["bins"]=[dict(b) for b in db.execute("SELECT * FROM bins WHERE location_id=? ORDER BY display_order,id",(loc,))]
            pub=db.execute("SELECT version,config_json FROM mapping_versions WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL",(loc,)).fetchone()
            draft=db.execute("SELECT config_json,updated_at FROM mapping_drafts WHERE location_id=?",(loc,)).fetchone()
            v.update(published_version=pub["version"] if pub else None,published=json.loads(pub["config_json"]) if pub and pub["config_json"] else None,draft=json.loads(draft["config_json"]) if draft else None,draft_updated_at=draft["updated_at"] if draft else None)
            out.append(v)
        return out
    finally: db.close()

def get_location(location_id):
    row=next((v for v in list_locations() if v["id"]==location_id),None)
    if row is None: raise HTTPException(404,detail={"error":"location_not_found"})
    return row

def save_location(payload,actor,location_id=None,actor_display=None):
    ident=location_id or str(payload.get("id") or ""); name=str(payload.get("name") or "").strip()
    if not ID_PATTERN.fullmatch(ident) or not name or len(name)>160: raise HTTPException(422,detail={"error":"invalid_location"})
    active=payload.get("active",True)
    if not isinstance(active,bool): raise HTTPException(422,detail={"error":"invalid_location"})
    db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE"); old=db.execute("SELECT * FROM locations WHERE id=?",(ident,)).fetchone()
        tz=str(payload.get("timezone",old["timezone"] if old else "UTC")); desc=str(payload.get("description",old["description"] if old else ""))[:1000]
        if old: db.execute("UPDATE locations SET name=?,timezone=?,active=?,description=?,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",(name,tz,int(active),desc,ident))
        else: db.execute("INSERT INTO locations(id,name,timezone,active,description) VALUES(?,?,?,?,?)",(ident,name,tz,int(active),desc))
        _audit(db,actor,"update" if old else "create","location",ident,{"previous":{"name":old["name"],"active":bool(old["active"])} if old else None,"new":{"name":name,"active":active}},actor_display); db.commit()
    except sqlite3.IntegrityError: db.rollback(); raise HTTPException(409,detail={"error":"location_conflict"})
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()
    return get_location(ident)

def deactivate_location(location_id,actor,actor_display=None):
    row=get_location(location_id)
    db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("UPDATE locations SET active=0,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=?",(location_id,))
        _audit(db,actor,"deactivate","location",location_id,{"previous":{"active":bool(row["active"])} if "active" in row.keys() else None,"new":{"active":False}},actor_display); db.commit()
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()
    return get_location(location_id)

def save_bin(location_id,payload,actor,bin_id=None,actor_display=None):
    ident=bin_id or str(payload.get("id") or ""); name=str(payload.get("name") or "").strip(); number=str(payload.get("bin_number") or "").strip()
    if not ID_PATTERN.fullmatch(ident) or not name or not number: raise HTTPException(422,detail={"error":"invalid_bin"})
    active=payload.get("active",True)
    if not isinstance(active,bool): raise HTTPException(422,detail={"error":"invalid_bin"})
    db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM locations WHERE id=?",(location_id,)).fetchone(): raise HTTPException(404,detail={"error":"location_not_found"})
        old=db.execute("SELECT * FROM bins WHERE id=? AND location_id=?",(ident,location_id)).fetchone()
        if bin_id and not old: raise HTTPException(404,detail={"error":"bin_not_found"})
        vals=(number,name,_json(payload.get("waste_stream",[])),int(active),int(payload.get("display_order",0)),str(payload.get("color","#64748b")),str(payload.get("instructions","")))
        if old: db.execute("UPDATE bins SET bin_number=?,name=?,waste_stream=?,active=?,display_order=?,color=?,instructions=?,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND location_id=?",(*vals,ident,location_id))
        else: db.execute("INSERT INTO bins(id,location_id,bin_number,name,waste_stream,active,display_order,color,instructions) VALUES(?,?,?,?,?,?,?,?,?)",(ident,location_id,*vals))
        _audit(db,actor,"update" if old else "create","bin",ident,{"location_id":location_id,"previous":{"name":old["name"],"bin_number":old["bin_number"],"active":bool(old["active"])} if old else None,"new":{"name":name,"bin_number":number,"active":active}},actor_display); db.commit()
    except sqlite3.IntegrityError: db.rollback(); raise HTTPException(409,detail={"error":"bin_conflict"})
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()
    return next(b for b in get_location(location_id)["bins"] if b["id"]==ident)

def deactivate_bin(location_id,bin_id,actor,actor_display=None):
    db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT id,active FROM bins WHERE id=? AND location_id=?",(bin_id,location_id)).fetchone()
        if not row: raise HTTPException(404,detail={"error":"bin_not_found"})
        db.execute("UPDATE bins SET active=0,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE id=? AND location_id=?",(bin_id,location_id))
        _audit(db,actor,"deactivate","bin",bin_id,{"location_id":location_id,"previous":{"active":bool(row["active"])},"new":{"active":False}},actor_display); db.commit()
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()
    return next(b for b in get_location(location_id)["bins"] if b["id"]==bin_id)

def save_draft(location_id,config,actor,actor_display=None):
    if not isinstance(config,dict) or config.get("location_id")!=location_id: raise HTTPException(422,detail={"error":"draft_location_mismatch"})
    db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM locations WHERE id=?",(location_id,)).fetchone(): raise HTTPException(404,detail={"error":"location_not_found"})
        db.execute("INSERT INTO mapping_drafts(location_id,config_json,actor) VALUES(?,?,?) ON CONFLICT(location_id) DO UPDATE SET config_json=excluded.config_json,actor=excluded.actor,updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')",(location_id,_json(config),actor))
        _audit(db,actor,"save_draft","rulebook",location_id,{"mapping_version":config.get("mapping_version")},actor_display); db.commit()
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()
    return {"config":config}

def _rule_diagnostics(config):
    rules=[r for r in config.get("mapping_rulebook",{}).get("ordered_rules",[]) if r.get("rule_type")=="custom"]
    warnings=[]
    def overlaps(a,b):
        ca,cb=a.get("conditions",{}),b.get("conditions",{})
        for key in ("waste_categories","material_subtypes","visible_conditions","medicine_remaining_values","eligible_object_names_th"):
            if key in ca and key in cb and not set(ca[key]).intersection(cb[key]): return False
        for key in ("has_food_scraps","has_liquid"):
            if key in ca and key in cb and ca[key]!=cb[key]: return False
        if ca.get("minimum_confidence",0)>1 or cb.get("minimum_confidence",0)>1: return False
        return True
    def covers(a,b):
        ca,cb=a.get("conditions",{}),b.get("conditions",{})
        for key in ("waste_categories","material_subtypes","visible_conditions","medicine_remaining_values","eligible_object_names_th"):
            if key in ca and (key not in cb or not set(cb[key]).issubset(set(ca[key]))): return False
        for key in ("has_food_scraps","has_liquid"):
            if key in ca and ca[key]!=cb.get(key): return False
        return ca.get("minimum_confidence",0)<=cb.get("minimum_confidence",0)
    for i, earlier in enumerate(rules):
        for later in rules[i+1:]:
            if not overlaps(earlier,later): continue
            same=earlier.get("conditions")==later.get("conditions")
            if covers(earlier,later):
                warnings.append({"code":"unreachable_rule","rule_id":later["id"],"message":"กฎก่อนหน้าครอบคลุมเงื่อนไขนี้ กฎนี้จึงอาจไม่มีโอกาสทำงาน"})
            if same and earlier.get("bin_id")==later.get("bin_id"):
                warnings.append({"code":"duplicate_rule","rule_id":later["id"],"message":"เงื่อนไขและถังปลายทางซ้ำกับกฎก่อนหน้า"})
            elif earlier.get("bin_id")!=later.get("bin_id"):
                warnings.append({"code":"conflicting_rules","rule_id":later["id"],"message":"เงื่อนไขทับซ้อนกับกฎก่อนหน้า แต่อาจส่งไปคนละถัง"})
    return warnings

def validate_draft(location_id,config,simulate=None):
    try: validated=validate_location_config(config,expected_location_id=location_id)
    except (MappingConfigError,TypeError,ValueError) as exc: _invalid(exc)
    warnings=_rule_diagnostics(config)
    if simulate is None: return {"valid":True,"location_id":location_id,"mapping_version":validated.mapping_version,"warnings":warnings}
    from .mapping_service import MappingService
    try:
        service=MappingService(validated)
        decision=service.resolve(location_id=location_id,**simulate)
        preparation=service.resolve_preparation(location_id=location_id,waste_category=simulate.get("waste_category"),has_food_scraps=simulate.get("has_food_scraps",False),has_liquid=simulate.get("has_liquid",False),visible_condition=simulate.get("visible_condition"),mapping_decision=decision)
    except (TypeError,ValueError) as exc: _invalid(exc)
    matched=decision.mapping_rule_name or next((r.get("id") for r in validated.mapping_rulebook.get("ordered_rules",()) if r.get("mapping_reason")==decision.mapping_reason),None)
    return {"valid":True,"decision":decision.to_dict(),"matched_rule":matched,"preparation":preparation.to_dict(),"fallback_reason":decision.mapping_reason if decision.mapping_fallback else None,"warnings":warnings}

def publish(location_id,config,actor,actor_display=None,*,confirmed=False,expected_previous_version=None,content_hash=None):
    from . import kiosk_configuration as kiosk
    kiosk._confirmed(confirmed, content_hash, kiosk.content_hash(config))
    if not isinstance(config,dict) or config.get("location_id")!=location_id: raise HTTPException(422,detail={"error":"draft_location_mismatch"})
    try: validated=validate_location_config(config,expected_location_id=location_id)
    except (MappingConfigError,TypeError,ValueError) as exc: _invalid(exc)
    db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE"); loc=db.execute("SELECT * FROM locations WHERE id=?",(location_id,)).fetchone()
        if not loc or not loc["active"]: raise HTTPException(422,detail={"error":"location_inactive_or_missing"})
        kiosk.validate_mapping(db, location_id, config)
        if validated.location_name != loc["name"]: raise HTTPException(422,detail={"error":"configuration_location_name_mismatch"})
        rows=db.execute("SELECT id,bin_number,name,active FROM bins WHERE location_id=?",(location_id,)).fetchall()
        if set(validated.bins)!={r["id"] for r in rows}: raise HTTPException(422,detail={"error":"configuration_bins_must_match_database"})
        for r in rows:
            b=validated.bins[r["id"]]
            if b.enabled!=bool(r["active"]) or str(b.bin_number)!=r["bin_number"] or b.bin_name!=r["name"]: raise HTTPException(422,detail={"error":"configuration_bin_metadata_mismatch"})
        version=str(config.get("mapping_version","")).strip()
        if not version or len(version)>100: raise HTTPException(422,detail={"error":"invalid_mapping_version"})
        version_id=mapping_version_row_id(location_id,version)
        prior=db.execute("SELECT version FROM mapping_versions WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL",(location_id,)).fetchone()
        if (prior["version"] if prior else None) != expected_previous_version: raise HTTPException(409,detail={"error":"mapping_publication_conflict"})
        if prior and prior["version"]==version: raise HTTPException(409,detail={"error":"mapping_version_must_change"})
        normalized=json.loads(_json(config)); digest=hashlib.sha256(_json(normalized).encode()).hexdigest(); now=db.execute("SELECT strftime('%Y-%m-%dT%H:%M:%fZ','now')").fetchone()[0]
        db.execute("UPDATE mapping_versions SET retired_at=? WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL",(now,location_id))
        db.execute("INSERT INTO mapping_versions(id,location_id,version,rules_hash,activated_at,config_json) VALUES(?,?,?,?,?,?)",(version_id,location_id,version,digest,now,_json(normalized)))
        db.execute("INSERT INTO rulebook_publications(id,mapping_version_id,location_id,content_hash,publisher,confirmed_at) VALUES(?,?,?,?,?,?)",(version_id,version_id,location_id,digest,actor,now))
        db.execute("DELETE FROM mapping_drafts WHERE location_id=?",(location_id,)); _audit(db,actor,"publish","rulebook",location_id,{"previous_version":prior["version"] if prior else None,"published_version":version,"content_hash":digest,"publication_provenance":"admin_self_published"},actor_display); db.commit()
        return {"location_id":location_id,"mapping_version":version,"published_at":now,"config":normalized}
    except sqlite3.IntegrityError:
        if db.in_transaction: db.rollback()
        raise HTTPException(409,detail={"error":"mapping_version_conflict"})
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()

def history(location_id):
    db=connect_database()
    try: return [dict(r) for r in db.execute("SELECT mv.id,mv.location_id,mv.version,mv.rules_hash,mv.activated_at,mv.retired_at,mv.config_json,p.publisher,p.confirmed_at,CASE WHEN p.id IS NULL THEN 'legacy_unknown' ELSE 'admin_self_published' END AS publication_provenance FROM mapping_versions mv LEFT JOIN rulebook_publications p ON p.mapping_version_id=mv.id WHERE mv.location_id=? ORDER BY mv.activated_at DESC,mv.version DESC",(location_id,))]
    finally: db.close()

def bootstrap_published(location_id,config):
    validate_location_config(config,expected_location_id=location_id); db=connect_database()
    try:
        db.execute("BEGIN IMMEDIATE"); row=db.execute("SELECT config_json FROM mapping_versions WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL",(location_id,)).fetchone()
        if not row: raise RuntimeError("No seeded published mapping version")
        if row["config_json"] is None: db.execute("UPDATE mapping_versions SET config_json=? WHERE location_id=? AND activated_at IS NOT NULL AND retired_at IS NULL",(_json(config),location_id))
        db.commit()
    except Exception:
        if db.in_transaction: db.rollback()
        raise
    finally: db.close()
    return load_published(location_id)

def load_published(location_id):
    db=connect_database()
    try:
        row=db.execute("SELECT mv.config_json,l.active FROM mapping_versions mv JOIN locations l ON l.id=mv.location_id WHERE mv.location_id=? AND mv.activated_at IS NOT NULL AND mv.retired_at IS NULL",(location_id,)).fetchone()
        if not row or not row["config_json"] or not row["active"]: raise RuntimeError(f"No active published mapping configuration for {location_id}")
        config=json.loads(row["config_json"]); validate_location_config(config,expected_location_id=location_id); return config
    finally: db.close()

def _safe_audit_detail(raw):
    allowed={"actor_display","previous","new","name","active","location_id","mapping_version","previous_version","published_version","provider","model","timeout_seconds","version","ok","blocked_reason","bin_number","display_order","color","timezone","description","waste_stream","content_hash","publication_provenance","configuration_version_id","revision"}
    hidden=re.compile(r"secret|token|password|credential|authorization|api.?key",re.I)
    def clean(value,depth=0):
        if depth>4:return None
        if isinstance(value,dict):return {str(k):v for k,x in value.items() if k in allowed and not hidden.search(str(k)) and (v:=clean(x,depth+1)) is not None}
        if isinstance(value,list):return [v for x in value[:50] if (v:=clean(x,depth+1)) is not None]
        if isinstance(value,(str,int,float,bool)) or value is None:return value[:500] if isinstance(value,str) else value
        return None
    try:return clean(json.loads(raw)) or {}
    except (TypeError,ValueError):return {}

def audit_history(limit=100,offset=0):
    db=connect_database()
    try:
        rows=db.execute("SELECT id,version,actor,action,detail_json,resource_type,resource_id,created_at FROM configuration_audit ORDER BY id DESC LIMIT ? OFFSET ?",(limit,offset)).fetchall()
        items=[]
        for row in rows:
            item=dict(row); item["details"]=_safe_audit_detail(item.pop("detail_json")); items.append(item)
        return {"items":items,"limit":limit,"offset":offset}
    finally: db.close()
