"""Phase 2 tests: temporary SQLite/storage, approved ICT fixture in ICT only.

No external providers, production data, new disposal policy or second approver.
"""
from __future__ import annotations
import asyncio
import copy
import io
import json
import os
import runpy
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from PIL import Image
from fastapi import HTTPException, UploadFile
from internal_api import app, ai_configuration as ai, back_office_config as rules, kiosk_configuration as kiosk
from internal_api.database import initialize_database, connect_database, seed_reference_data, mapping_version_row_id, SCHEMA_PATH
from internal_api.mapping_config import validate_location_config
from internal_api.inference_storage import InferenceStorage, StorageConfig
from internal_api.scan_history import ScanHistoryService
from tests.backend.integration.test_request_local_mapping import model_payload, envelope


class KioskConfigurationTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ecoaicle-phase2-")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        env = patch.dict(os.environ, {
            "ECOAICLE_ENVIRONMENT":"test", "ECOAICLE_DATABASE_PATH":str(self.root/"test.sqlite3"),
            "ECOAICLE_STORAGE_ROOT":str(self.root/"storage"),
            "ECOAICLE_AI_MODELS":json.dumps({"litellm":["qwen-fixture-a","qwen-fixture-b"]}),
            "ECOAICLE_AI_DEFAULT_PROVIDER":"litellm", "ECOAICLE_AI_DEFAULT_MODEL":"qwen-fixture-a",
            "QWEN_TIMEOUT_SECONDS":"60",
        })
        env.start(); self.addCleanup(env.stop)
        initialize_database(); ai.initialize()
        self.path = Path("Backend/internal_api/config/locations/ICT-001.json")
        self.raw = json.loads(self.path.read_text())
        seed_reference_data(validate_location_config(self.raw), self.path)
        rules.bootstrap_published("ICT-001",self.raw)
        self.storage = InferenceStorage(StorageConfig(root=self.root/"storage")); self.storage.initialize()
        for key,value in [("PHASE4_STORAGE",self.storage),("SQLITE_READY",True),
                          ("RUNTIME_CONFIG_READY",True),("MAPPING_LOCATION_ID","ICT-001")]:
            p=patch.object(app,key,value);p.start();self.addCleanup(p.stop)
        image=io.BytesIO();Image.new("RGB",(40,40),"white").save(image,format="PNG");self.image=image.getvalue()

    def draft(self, mapping=None, ai_version=1):
        endpoint=kiosk.get("ICT-001")["endpoint"]
        revision=endpoint["draft_revision"] if endpoint else 0
        kiosk.save_draft("ICT-001",mapping or self.raw["mapping_version"],ai_version,revision,"issuer:admin")
        return kiosk.validate_draft("ICT-001")

    def activate(self, validation=None):
        v=validation or self.draft()
        return kiosk.publish("ICT-001",v["draft_revision"],v["activation_revision"],v["content_hash"],True,"issuer:admin")

    def new_rulebook(self):
        raw=copy.deepcopy(self.raw);raw["mapping_version"]="ict-phase2-v2";raw["mapping_rulebook"]["version"]="ict-phase2-rules-v2"
        raw["mapping_rulebook"]["ordered_rules"].insert(5,{"id":"custom_paper_marker","rule_type":"custom",
            "conditions":{"waste_categories":["paper"]},"bin_id":"ICT-001-B04","mapping_reason":"phase2_marker"})
        rules.publish("ICT-001",raw,"issuer:admin",confirmed=True,
                      expected_previous_version=self.raw["mapping_version"],content_hash=kiosk.content_hash(raw))
        return raw

    async def invoke(self, ident):
        request=SimpleNamespace(url=SimpleNamespace(path="/predict"),state=SimpleNamespace(request_id=ident),headers={})
        file=UploadFile(filename="fixture.png",file=io.BytesIO(self.image))
        try:return await app.snapshot_runtime_ai(request,lambda req:app.predict(req,file))
        finally:await file.close()

    def payload(self, name="กระดาษ", category="paper", subtype="paper", confidence=0.9):
        value=model_payload();value.update(object_name_th=name,waste_category=category,material_subtype=subtype,
                                          confidence=confidence,has_food_scraps=False)
        for i,c in enumerate(value["top_candidates"]):
            c.update(object_name_th=name,waste_category=category,material_subtype=subtype,confidence=confidence/(i+1))
        return value

    def call(self, name, value=None, provider_error=None):
        with patch.object(app.provider_router,"complete",side_effect=provider_error,
                          return_value=envelope(value or self.payload())):
            return asyncio.run(self.invoke(name))

    def test_first_and_every_publication_requires_content_bound_confirmation(self):
        v=self.draft()
        for confirmed,digest,status in [(False,v["content_hash"],422),(True,"0"*64,409)]:
            with self.assertRaises(HTTPException) as raised:
                kiosk.publish("ICT-001",v["draft_revision"],0,digest,confirmed,"issuer:admin")
            self.assertEqual(raised.exception.status_code,status)
        first=self.activate(v)
        self.assertEqual(first["revision"],1)
        second=self.draft()
        with self.assertRaises(HTTPException):
            kiosk.publish("ICT-001",second["draft_revision"],1,second["content_hash"],False,"issuer:admin")
        self.assertEqual(kiosk.get("ICT-001")["endpoint"]["active_version_id"],first["configuration_version_id"])

    def test_identity_is_stable_and_not_activated_by_draft(self):
        v=self.draft();before=kiosk.get("ICT-001")["endpoint"]
        self.assertEqual(before["status"],"reserved");self.assertIsNone(before["active_version_id"])
        first=self.activate(v);self.activate(self.draft())
        after=kiosk.get("ICT-001")["endpoint"]
        self.assertEqual(before["id"],first["kiosk_id"]);self.assertEqual(before["id"],after["id"])
        self.assertNotIn("ICT-001",before["id"])
        rules.save_location({"id":"EMPTY-OTHER","name":"Empty fixture"},"issuer:admin")
        db=connect_database()
        try:
            other=kiosk._endpoint(db,"EMPTY-OTHER",True)
            self.assertNotEqual(other["id"],before["id"])
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("UPDATE kiosk_endpoints SET active_version_id=?,status='active' WHERE id=?",(first["configuration_version_id"],other["id"]))
        finally:db.close()
        with self.assertRaises(HTTPException):kiosk.save_draft("EMPTY-OTHER",self.raw["mapping_version"],1,0,"issuer:admin")

    def test_snapshots_and_audit_are_immutable_and_preserve_metadata(self):
        published=self.activate();version=kiosk.versions("ICT-001")[0]
        self.assertEqual(version["publisher"],"issuer:admin");self.assertIsNotNone(version["published_at"])
        snapshot=json.loads(version["snapshot_json"])
        self.assertEqual(snapshot["ai"]["version"],1)
        self.assertEqual(kiosk.content_hash(snapshot),version["content_hash"])
        rules.save_location({"name":"Renamed ICT"},"issuer:admin",location_id="ICT-001")
        self.assertEqual(kiosk.resolve_active("ICT-001")[1]["location"]["name"],self.raw["location_name"])
        db=connect_database()
        try:
            for sql in ["UPDATE kiosk_configuration_versions SET content_hash='changed'", "DELETE FROM kiosk_configuration_versions",
                        "UPDATE kiosk_activation_events SET publisher='forged'", "DELETE FROM kiosk_activation_events",
                        "UPDATE mapping_versions SET config_json='{}'", "UPDATE ai_configuration SET model='qwen-fixture-b' WHERE version=1",
                        "UPDATE kiosk_endpoints SET location_id='OTHER'"]:
                with self.subTest(sql=sql),self.assertRaises(sqlite3.IntegrityError):db.execute(sql)
            event=db.execute("SELECT * FROM kiosk_activation_events").fetchone()
            self.assertEqual(event["configuration_version_id"],published["configuration_version_id"])
            self.assertEqual(event["publisher"],"issuer:admin");self.assertEqual(event["content_hash"],version["content_hash"])
        finally:db.close()

    def test_drafts_and_global_ai_edits_do_not_change_active_inference(self):
        first=self.activate();ai.save("litellm","qwen-fixture-b",60,1,"issuer:admin")
        self.draft(ai_version=2)
        result=self.call("pinned-ai")
        self.assertEqual(result["model"],"qwen-fixture-a")
        self.assertEqual(result["kiosk_configuration_version_id"],first["configuration_version_id"])
        row=json.loads(self.storage.inference_log_path.read_text().splitlines()[-1])
        self.assertEqual(row["configuration_version"],1)

    def test_atomic_publish_failure_leaves_pointer_versions_draft_and_audit_unchanged(self):
        first=self.activate();v=self.draft()
        with patch.object(kiosk,"_event",side_effect=sqlite3.IntegrityError("injected")):
            with self.assertRaises(sqlite3.IntegrityError):self.activate(v)
        self.assertEqual(kiosk.get("ICT-001")["endpoint"]["active_version_id"],first["configuration_version_id"])
        self.assertEqual(len(kiosk.versions("ICT-001")),1)
        self.assertIsNotNone(kiosk.get("ICT-001")["draft"])

    def test_concurrent_publications_have_one_winner(self):
        v=self.draft()
        def publish():
            try:return self.activate(v)["revision"]
            except HTTPException as exc:return exc.status_code
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:publish(),range(2)))
        self.assertEqual(sorted(results),[1,409]);self.assertEqual(len(kiosk.versions("ICT-001")),1)

    def test_stale_draft_active_revision_and_changed_content_are_rejected(self):
        old=self.draft();self.draft()
        with self.assertRaises(HTTPException):self.activate(old)
        current=kiosk.validate_draft("ICT-001")
        db=connect_database();db.execute("UPDATE bins SET instructions='metadata changed' WHERE id='ICT-001-B04'");db.close()
        with self.assertRaises(HTTPException) as raised:self.activate(current)
        self.assertEqual(raised.exception.status_code,409)
        first=self.activate(kiosk.validate_draft("ICT-001"))
        with self.assertRaises(HTTPException):self.activate(current)
        self.assertEqual(first["revision"],1)

    def test_rollback_requires_confirmation_and_rechecks_current_validity(self):
        first=self.activate();second=self.activate(self.draft())
        for confirmed in [False,True]:
            if not confirmed:
                with self.assertRaises(HTTPException):kiosk.transition("ICT-001",first["configuration_version_id"],2,first["content_hash"],False,"issuer:admin")
            else:
                result=kiosk.transition("ICT-001",first["configuration_version_id"],2,first["content_hash"],True,"issuer:admin")
                self.assertEqual(result["kiosk_id"],second["kiosk_id"])
        self.assertEqual(kiosk.get("ICT-001")["endpoint"]["active_version_id"],first["configuration_version_id"])
        rules.deactivate_bin("ICT-001","ICT-001-B04","issuer:admin")
        with self.assertRaises(HTTPException):kiosk.transition("ICT-001",second["configuration_version_id"],3,second["content_hash"],True,"issuer:admin")

    def test_deactivation_blocks_inference_without_legacy_fallback(self):
        v=self.activate()
        kiosk.transition("ICT-001",v["configuration_version_id"],1,v["content_hash"],True,"issuer:admin","deactivate")
        with patch.object(app.back_office_config,"load_published",side_effect=AssertionError("No fallback")):
            response=self.call("disabled")
        self.assertEqual(response.status_code,503);self.assertFalse(self.storage.inference_log_path.exists())

    def test_provider_removal_is_fail_closed_without_substitution(self):
        self.activate()
        with patch.dict(os.environ,{"ECOAICLE_AI_MODELS":json.dumps({"litellm":["qwen-fixture-b"]})}),patch.object(app.provider_router,"complete") as complete:
            response=asyncio.run(self.invoke("revoked"))
        self.assertEqual(response.status_code,503);complete.assert_not_called()

    def test_invalid_incomplete_and_draft_rulebooks_cannot_activate(self):
        incomplete=copy.deepcopy(self.raw);del incomplete["category_mapping"]["paper"]
        db=connect_database()
        try:
            with self.assertRaises(HTTPException):kiosk.validate_mapping(db,"ICT-001",dict(self.raw,ai_endpoint="https://unapproved.invalid"))
            with self.assertRaises(HTTPException):kiosk.validate_mapping(db,"ICT-001",incomplete)
        finally:db.close()
        rules.save_draft("ICT-001",dict(self.raw,mapping_version="draft-only"),"issuer:admin")
        with self.assertRaises(HTTPException):self.draft("draft-only")
        broken=copy.deepcopy(self.raw);broken["mapping_rulebook"]["ordered_rules"][0]["bin_id"]="missing"
        with self.assertRaises(HTTPException):rules.publish("ICT-001",broken,"issuer:admin",confirmed=True,expected_previous_version=self.raw["mapping_version"],content_hash=kiosk.content_hash(broken))
        self.assertIsNone(kiosk.get("ICT-001")["endpoint"])

    def test_first_rulebook_self_publication_and_legacy_provenance(self):
        self.assertEqual(rules.history("ICT-001")[0]["publication_provenance"],"legacy_unknown")
        db=connect_database();db.execute("DELETE FROM mapping_versions");db.close()
        for confirmed in [False,True]:
            if not confirmed:
                with self.assertRaises(HTTPException):rules.publish("ICT-001",self.raw,"issuer:admin",confirmed=False,content_hash=kiosk.content_hash(self.raw))
            else:rules.publish("ICT-001",self.raw,"issuer:admin",confirmed=True,content_hash=kiosk.content_hash(self.raw))
        history=rules.history("ICT-001")[0]
        self.assertEqual(history["publisher"],"issuer:admin");self.assertEqual(history["publication_provenance"],"admin_self_published")
        with self.assertRaises(HTTPException):rules.publish("ICT-001",dict(self.raw,mapping_version="next"),"issuer:admin",confirmed=True,content_hash=kiosk.content_hash(dict(self.raw,mapping_version="next")))

    def test_legacy_observation_is_not_approval_or_historical_backfill(self):
        result=self.call("legacy-new")
        version=kiosk.versions("ICT-001")[0]
        self.assertEqual(version["id"],result["kiosk_configuration_version_id"])
        self.assertEqual(version["provenance"],"legacy_unknown");self.assertIsNone(version["publisher"])
        self.assertIsNone(kiosk.get("ICT-001")["endpoint"])
        self.activate()
        with self.assertRaises(HTTPException) as raised:
            kiosk.transition("ICT-001",version["id"],1,version["content_hash"],True,"issuer:admin")
        self.assertEqual(raised.exception.detail["error"],"legacy_version_requires_explicit_republication")

    def test_scan_provenance_is_consistent_in_response_jsonl_sqlite_and_history(self):
        v=self.activate();result=self.call("scan-bound")
        self.assertEqual(result["kiosk_configuration_version_id"],v["configuration_version_id"])
        history=ScanHistoryService(self.storage).list_scans()["items"][0]
        self.assertEqual(history["kiosk_configuration_version_id"],v["configuration_version_id"])
        self.assertEqual(history["kiosk_configuration_hash"],v["content_hash"])
        self.assertEqual(history["configuration_provenance"],"admin_self_published")
        db=connect_database()
        try:
            row=db.execute("SELECT s.*,v.ai_configuration_version FROM scans s JOIN kiosk_configuration_versions v ON v.id=s.kiosk_configuration_version_id").fetchone()
            self.assertEqual(row["kiosk_configuration_version_id"],v["configuration_version_id"])
            self.assertEqual(row["ai_configuration_version"],history["configuration_version"])
            with self.assertRaises(sqlite3.IntegrityError):db.execute("UPDATE scans SET kiosk_configuration_version_id=NULL WHERE id='scan-bound'")
            rules.save_location({"id":"OTHER","name":"Other"},"issuer:admin")
            with self.assertRaises(sqlite3.IntegrityError):
                db.execute("INSERT INTO scans(id,location_id,mapping_version_id,captured_at,status,classification_status,source,kiosk_configuration_version_id) VALUES('cross','OTHER',?,'now','ok','ok','test',?)",(mapping_version_row_id("ICT-001",self.raw["mapping_version"]),v["configuration_version_id"]))
        finally:db.close()

    def test_publication_during_inference_keeps_the_entire_original_snapshot(self):
        first=self.activate();raw=self.new_rulebook();ai.save("litellm","qwen-fixture-b",60,1,"issuer:admin")
        pending=self.draft(raw["mapping_version"],2)
        def complete(settings,*args):
            self.assertEqual(settings.model,"qwen-fixture-a")
            self.activate(pending)
            return envelope(self.payload())
        with patch.object(app.provider_router,"complete",side_effect=complete):old=asyncio.run(self.invoke("inflight"))
        new=self.call("after-publication")
        self.assertEqual(old["kiosk_configuration_version_id"],first["configuration_version_id"])
        self.assertEqual(old["model"],"qwen-fixture-a");self.assertEqual(old["mapping_version"],self.raw["mapping_version"])
        self.assertEqual(new["model"],"qwen-fixture-b");self.assertEqual(new["mapping_reason"],"phase2_marker")
        self.assertNotEqual(old["kiosk_configuration_version_id"],new["kiosk_configuration_version_id"])

    def test_infectious_alias_parser_and_mapping_follow_existing_policy(self):
        for name,score in [("หน้ากากอนามัยใช้แล้ว",0.6),("ชุดตรวจ ATK",0.9)]:
            with self.subTest(name=name):
                result=self.call("infectious-"+str(score).replace(".",""),self.payload(name,"unknown","unknown",score))
                self.assertEqual(result["waste_category"],"infectious");self.assertEqual(result["material_subtype"],"infectious")
                self.assertEqual(result["bin_number"],10);self.assertFalse(result["mapping_fallback"])
                self.assertFalse(result["preparation"]["required"])
        # Preserve, rather than invent a replacement for, the existing low-score
        # policy. It must be explicitly flagged as fallback, never confirmed.
        low=self.call("infectious-low",self.payload("หน้ากากอนามัยใช้แล้ว","unknown","unknown",0.4))
        self.assertTrue(low["mapping_fallback"]);self.assertEqual(low["classification_status"],"low_confidence")
        self.assertFalse(low["preparation"]["required"])

    def test_every_configured_infectious_alias_parses_and_maps_without_missing_helper(self):
        # The Phase 1 working tree already replaced the missing helper with the
        # validated request-local override. Protect that fix; invent no aliases.
        aliases = next(x for x in self.raw["object_name_overrides"] if x["id"] == "infectious_waste")["object_name_th_aliases"]
        for index, name in enumerate(aliases):
            with self.subTest(alias=name):
                result = self.call("infectious-alias-" + str(index), self.payload(name, "unknown", "unknown"))
                self.assertEqual(result["waste_category"], "infectious")
                self.assertEqual(result["material_subtype"], "infectious")
                self.assertEqual(result["bin_id"], "ICT-001-B10")
                self.assertEqual(result["mapping_reason"], "local_object_name_override_infectious")

    def test_infectious_category_without_alias_uses_existing_category_rule_only(self):
        result=self.call("generic-infectious",self.payload("ขยะติดเชื้อ","infectious","unknown"))
        self.assertEqual(result["waste_category"],"infectious")
        self.assertEqual(result["material_subtype"],"unknown")
        self.assertEqual(result["bin_number"],10)
        self.assertEqual(result["mapping_reason"],"infectious_waste")
        self.assertFalse(result["object_name_override_applied"])

    def test_invalid_infectious_output_or_provider_error_never_recommends_a_bin(self):
        invalid=self.payload("หน้ากากอนามัยใช้แล้ว","infectious","infectious");invalid["confidence"]="invalid"
        response=self.call("invalid-infectious",invalid)
        body=json.loads(response.body);self.assertTrue(body["needs_review"]);self.assertNotIn("bin_id",body)
        response=self.call("error-infectious",provider_error=TimeoutError("fixture timeout"))
        body=json.loads(response.body);self.assertEqual(response.status_code,504);self.assertIsNone(body["bin_id"])
        self.assertFalse(body["preparation"]["required"])


class PopulatedV4MigrationTest(unittest.TestCase):
    def make_v4(self, path):
        db=sqlite3.connect(path)
        for v in range(1,5):
            db.executescript(SCHEMA_PATH.with_name(f"v{v}.sql").read_text())
            db.execute("INSERT INTO schema_migrations(version,name) VALUES(?,?)",(v,f"fixture_v{v}"));db.commit()
        db.execute("INSERT INTO locations(id,name,timezone) VALUES('ICT-001','Legacy ICT','UTC')")
        db.execute("INSERT INTO mapping_versions(id,location_id,version,rules_hash,activated_at,config_json) VALUES('legacy-map','ICT-001','legacy-v1','old-hash','2020','{}')")
        db.execute("INSERT INTO scans(id,location_id,mapping_version_id,captured_at,status,classification_status,source) VALUES('old-scan','ICT-001','legacy-map','2020','unknown','unknown','legacy')")
        db.commit();db.close()

    def test_populated_v4_upgrade_preserves_rows_without_fabricated_approvals(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"copy.sqlite3";self.make_v4(path)
            initialize_database(path);initialize_database(path)
            db=connect_database(path)
            try:
                row=db.execute("SELECT * FROM scans WHERE id='old-scan'").fetchone()
                self.assertIsNone(row["kiosk_configuration_version_id"]);self.assertEqual(row["mapping_version_id"],"legacy-map")
                self.assertEqual(db.execute("SELECT config_json FROM mapping_versions").fetchone()[0],"{}")
                for table in ["rulebook_publications","kiosk_configuration_versions","kiosk_endpoints","kiosk_activation_events"]:
                    self.assertEqual(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0],0)
                self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0],5)
                self.assertEqual(db.execute("PRAGMA quick_check").fetchone()[0],"ok")
                self.assertEqual(db.execute("PRAGMA foreign_key_check").fetchall(),[])
            finally:db.close()

    def test_operator_migration_requires_explicit_flags_and_preserves_populated_data(self):
        tool=runpy.run_path("ci/migrate-v5.py")["main"]
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"copy.sqlite3";self.make_v4(path)
            with patch.dict(os.environ,{"ECOAICLE_DATABASE_PATH":str(path),"ECOAICLE_APPROVE_V5_MIGRATION":"0","ECOAICLE_V5_BACKUP_VERIFIED":"0"}):
                with self.assertRaises(RuntimeError):tool()
                db=sqlite3.connect(path);self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0],4);db.close()
                with patch.dict(os.environ,{"ECOAICLE_APPROVE_V5_MIGRATION":"1","ECOAICLE_V5_BACKUP_VERIFIED":"1"}):tool()
            db=sqlite3.connect(path);self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0],5);db.close()

    def test_old_v4_operator_tool_refuses_new_release_before_any_writes(self):
        with patch("internal_api.database.initialize_database") as initialize:
            tool=runpy.run_path("ci/migrate-v4.py")["main"]
            with self.assertRaisesRegex(RuntimeError,"requires a schema-v4 release"):tool()
            initialize.assert_not_called()

    def test_failed_additive_migration_rolls_back(self):
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"copy.sqlite3";self.make_v4(path)
            (Path(temp)/"v5.sql").write_text("CREATE TABLE must_rollback(id); INVALID SQL;")
            with patch("internal_api.database.SCHEMA_PATH",Path(temp)/"v1.sql"):
                with self.assertRaises(sqlite3.Error):initialize_database(path)
            db=sqlite3.connect(path)
            self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone()[0],4)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='must_rollback'").fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM scans").fetchone()[0],1);db.close()


class KioskAuthorizationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from tests.backend.integration.test_back_office import BackOfficeTest
        BackOfficeTest.setUpClass()

    def setUp(self):
        from tests.backend.integration.test_back_office import BackOfficeTest
        self.h=BackOfficeTest();self.h.setUp();self.addCleanup(self.h.tearDown)

    def test_authorized_admin_can_self_publish_with_server_derived_identity(self):
        path=Path("Backend/internal_api/config/locations/ICT-001.json")
        raw=json.loads(path.read_text())
        seed_reference_data(validate_location_config(raw),path);rules.bootstrap_published("ICT-001",raw)
        self.h.login()
        updated=copy.deepcopy(raw);updated["mapping_version"]="http-rulebook-v2";updated["mapping_rulebook"]["version"]="http-rulebook-v2"
        body={"config":updated,"confirmed":True,"content_hash":kiosk.content_hash(updated),"expected_previous_version":raw["mapping_version"]}
        self.assertEqual(self.h.call("POST","/admin/locations/ICT-001/publish",body)[0],200)
        self.assertEqual(self.h.call("PUT","/admin/locations/ICT-001/kiosk/draft",{
            "mapping_version":"http-rulebook-v2","ai_configuration_version":1,"expected_revision":0})[0],200)
        status,_,validation=self.h.call("POST","/admin/locations/ICT-001/kiosk/validate",{})
        self.assertEqual(status,200)
        request={"confirmed":True,"content_hash":validation["content_hash"],"expected_revision":0,"expected_draft_revision":1}
        self.assertEqual(self.h.call("POST","/admin/locations/ICT-001/kiosk/publish",request)[0],200)
        db=connect_database()
        try:
            ident=db.execute("SELECT id FROM admin_users WHERE username='dev.admin'").fetchone()[0]
            event=db.execute("SELECT publisher FROM kiosk_activation_events").fetchone()[0]
            self.assertEqual(event,"local-development:"+str(ident))
            self.assertEqual(db.execute("SELECT publisher FROM rulebook_publications").fetchone()[0],event)
        finally:db.close()
        _,_,state=self.h.call("GET","/admin/locations/ICT-001/kiosk")
        self.assertEqual(state["authorization_scope"],"existing_global_administrator")

    def test_new_routes_preserve_admin_origin_csrf_and_strict_payload_boundary(self):
        self.assertEqual(self.h.call("GET","/admin/locations/ICT-001/kiosk")[0],401)
        self.h.login()
        self.assertEqual(self.h.call("POST","/admin/locations/ICT-001/kiosk/publish",{},headers={"cookie":self.h.headers["cookie"],"origin":"http://localhost:3002"})[0],403)
        from internal_api.authorization import Principal
        user=Principal("user","ordinary",frozenset(),"csrf","test")
        with patch("internal_api.authorization.authenticate",return_value=user):
            self.assertEqual(self.h.call("GET","/admin/locations/ICT-001/kiosk")[0],403)
        self.assertEqual(self.h.call("POST","/admin/locations/ICT-001/publish",{"config":{}})[0],422)
        forged={"confirmed":True,"content_hash":"0"*64,"expected_revision":0,"expected_draft_revision":1,"publisher":"forged"}
        self.assertEqual(self.h.call("POST","/admin/locations/ICT-001/kiosk/publish",forged)[0],422)


class RulebookCreationRoutingTest(unittest.TestCase):
    setUp = KioskConfigurationTest.setUp
    draft = KioskConfigurationTest.draft
    activate = KioskConfigurationTest.activate
    payload = KioskConfigurationTest.payload

    def rows(self):
        from internal_api.rulebook_creation import HEADERS
        return [dict(zip(HEADERS, ['category',key,bin_id,''])) for key,bin_id in self.raw['category_mapping'].items()] + [
            dict(zip(HEADERS,['setting','fallback_bin_id','ICT-001-B01',''])),
            dict(zip(HEADERS,['setting','confidence_threshold','','0.7']))]

    def test_form_preview_requires_explicit_destinations_and_does_not_publish(self):
        from internal_api.rulebook_creation import preview
        result = preview('ICT-001', {'rows':self.rows()})
        self.assertTrue(result['preview_only'])
        self.assertNotIn('object_name_overrides', result['config'])
        self.assertEqual(result['config']['mapping_rulebook']['ordered_rules'][-2]['eligible_material_subtypes'], [])
        self.assertEqual(rules.load_published('ICT-001')['mapping_version'], self.raw['mapping_version'])
        for rows in [self.rows()[:-1],self.rows()+[self.rows()[0]],self.rows()+[{'kind':'category','key':'made_up','bin_id':'B01','value':''}]]:
            with self.subTest(rows=rows),self.assertRaises(HTTPException): preview('ICT-001',{'rows':rows})

    def test_csv_json_xlsx_import_and_invalid_files(self):
        import base64,csv,zipfile
        from xml.sax.saxutils import escape
        from internal_api.rulebook_creation import preview,HEADERS
        rows=self.rows();table=[HEADERS]+[[r[h] for h in HEADERS] for r in rows]
        csv_file=io.StringIO();csv.writer(csv_file).writerows(table)
        archive=io.BytesIO()
        with zipfile.ZipFile(archive,'w',zipfile.ZIP_DEFLATED) as book:
            book.writestr('xl/workbook.xml','<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="Rules" sheetId="1" r:id="rId1"/></sheets></workbook>')
            book.writestr('xl/_rels/workbook.xml.rels','<Relationships><Relationship Id="rId1" Target="worksheets/sheet1.xml"/></Relationships>')
            content=''.join('<row>'+''.join('<c r="'+chr(65+i)+str(n+1)+'" t="inlineStr"><is><t>'+escape(v)+'</t></is></c>' for i,v in enumerate(row))+'</row>' for n,row in enumerate(table))
            book.writestr('xl/worksheets/sheet1.xml','<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'+content+'</sheetData></worksheet>')
        for name,data in [('rules.csv',csv_file.getvalue().encode()),('rules.json',json.dumps(rows).encode()),('rules.xlsx',archive.getvalue()),('full.json',json.dumps(self.raw).encode())]:
            with self.subTest(name=name):
                result=preview('ICT-001',{'filename':name,'content_base64':base64.b64encode(data).decode()})
                self.assertTrue(result['valid'])
        invalid=[('bad.csv',b'wrong,header\nx,y'),('bad.xlsx',b'not a workbook'),('bad.json',b'{'),('bad.txt',b'abc'),('huge.json',b' '*700001),('duplicate.json',b'{"location_id":"ICT-001","location_id":"OTHER"}')]
        with zipfile.ZipFile(io.BytesIO(archive.getvalue())) as book:
            members={name:book.read(name) for name in book.namelist()}
        for attack in ['formula','entity','expanded','multi-sheet']:
            changed=dict(members)
            if attack=='formula':
                changed['xl/worksheets/sheet1.xml']=changed['xl/worksheets/sheet1.xml'].replace(b'<is>',b'<f>1+1</f><is>',1)
            elif attack=='entity':
                changed['xl/workbook.xml']=b'<!DOCTYPE workbook [<!ENTITY test "unsafe">]>'+changed['xl/workbook.xml']
            elif attack=='expanded':changed['xl/padding.xml']=b'x'*4_000_001
            else:
                changed['xl/workbook.xml']=changed['xl/workbook.xml'].replace(b'</sheets>',b'<sheet name="Hidden" sheetId="2" r:id="rId2"/></sheets>')
            malicious=io.BytesIO()
            with zipfile.ZipFile(malicious,'w',zipfile.ZIP_DEFLATED) as book:
                for name,value in changed.items():book.writestr(name,value)
            invalid.append((attack+'.xlsx',malicious.getvalue()))
        for name,data in invalid:
            with self.subTest(name=name),self.assertRaises(HTTPException):preview('ICT-001',{'filename':name,'content_base64':base64.b64encode(data).decode()})

    def test_endpoint_routing_uses_immutable_snapshot_and_never_global_fallback(self):
        first=self.activate();endpoint=kiosk.get('ICT-001')['endpoint'];ident=endpoint['id']
        metadata=kiosk.public_endpoint(ident)
        self.assertEqual(metadata['configuration_version_id'],first['configuration_version_id'])
        self.assertEqual(set(metadata), {'kiosk_id','location_id','location_name','configuration_version_id','mapping_version'})
        request=SimpleNamespace(url=SimpleNamespace(path='/kiosks/'+ident+'/predict'),state=SimpleNamespace(),headers={})
        async def invoke():
            file=UploadFile(filename='fixture.png',file=io.BytesIO(self.image))
            try:return await app.kiosk_predict(ident,request,file)
            finally:await file.close()
        with patch.object(app.provider_router,'complete',return_value=envelope(self.payload())),patch.object(app,'MAPPING_LOCATION_ID','UNRELATED'):
            result=asyncio.run(invoke())
        self.assertEqual(result['location_id'],'ICT-001');self.assertEqual(result['bin_id'],'ICT-001-B04')
        self.assertEqual(result['kiosk_configuration_version_id'],first['configuration_version_id'])
        with self.assertRaises(HTTPException) as absent:kiosk.resolve_endpoint('missing')
        self.assertEqual(absent.exception.status_code,404)
        kiosk.transition('ICT-001',first['configuration_version_id'],1,first['content_hash'],True,'fixture','deactivate')
        with self.assertRaises(HTTPException):kiosk.resolve_endpoint(ident)
        self.assertEqual(kiosk.get('ICT-001')['endpoint']['id'],ident)


if __name__=="__main__":unittest.main()
