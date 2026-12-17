import json, os, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from internal_api import ai_configuration
from internal_api.back_office_config import bootstrap_published, publish, save_draft, validate_draft, history, save_location, save_bin, audit_history
from internal_api.database import initialize_database, seed_reference_data, connect_database
from internal_api.mapping_config import load_location_config

class BackOfficeConfigurationTest(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.env=patch.dict(os.environ,{'ECOAICLE_DATABASE_PATH':str(Path(self.tmp.name)/'db.sqlite3'),'QWEN_PROVIDER':'litellm','QWEN_MODEL':'qwen3.8:27b','ECOAICLE_AI_MODELS':'{"litellm":["qwen3.8:27b"]}'})
  self.env.start(); initialize_database(); ai_configuration.initialize()
  self.raw=json.loads(Path('Backend/internal_api/config/locations/ICT-001.json').read_text())
  self.valid=load_location_config('ICT-001'); seed_reference_data(self.valid,'Backend/internal_api/config/locations/ICT-001.json'); bootstrap_published('ICT-001',self.raw)
 def tearDown(self): self.env.stop(); self.tmp.cleanup()
 def test_draft_simulation_publish_history_and_rollback_are_atomic(self):
  draft=json.loads(json.dumps(self.raw)); draft['mapping_version']='ict-test-v2'; draft['mapping_rulebook']['version']='ict-test-v2'
  save_draft('ICT-001',draft,'test-admin'); self.assertTrue(validate_draft('ICT-001',draft)['valid'])
  decision=validate_draft('ICT-001',draft,{'waste_category':'pet_bottle','confidence':0.9,'material_subtype':'pet_bottle'})['decision']
  self.assertEqual(decision['mapping_version'],'ict-test-v2')
  from internal_api.kiosk_configuration import content_hash
  result=publish('ICT-001',draft,'test-admin',confirmed=True,expected_previous_version=self.raw['mapping_version'],content_hash=content_hash(draft)); self.assertEqual(result['mapping_version'],'ict-test-v2')
  versions=history('ICT-001'); self.assertEqual(len(versions),2)
  self.assertEqual(versions[0]['config_json'] and json.loads(versions[0]['config_json'])['mapping_version'],'ict-test-v2')
  db=connect_database(); current=db.execute("SELECT version FROM mapping_versions WHERE location_id='ICT-001' AND retired_at IS NULL").fetchone()[0]; db.close()
  self.assertEqual(current,'ict-test-v2')
  initialize_database()  # same existing file models a process/container restart
  restored=bootstrap_published('ICT-001',self.raw)
  self.assertEqual(restored['mapping_version'],'ict-test-v2')
 def test_location_bin_crud_records_persistent_data_and_audit(self):
  loc=save_location({'id':'TEST-001','name':'Test location','active':True},'test-admin')
  self.assertEqual(loc['id'],'TEST-001')
  b=save_bin('TEST-001',{'id':'TEST-001-B01','bin_number':'1','name':'General','waste_stream':['general'],'active':True},'test-admin')
  self.assertEqual(b['id'],'TEST-001-B01')
  db=connect_database(); self.assertGreaterEqual(db.execute("SELECT count(*) FROM configuration_audit WHERE resource_type IN ('location','bin')").fetchone()[0],2); db.close()
 def test_audit_details_keep_verified_display_and_hide_secret_fields(self):
  save_location({'id':'AUDIT-001','name':'Before'},'issuer:immutable-subject',actor_display='Verified User')
  save_location({'id':'AUDIT-001','name':'After'},'issuer:immutable-subject',location_id='AUDIT-001',actor_display='Verified User')
  row=audit_history(1,0)['items'][0]
  self.assertEqual(row['actor'],'issuer:immutable-subject')
  self.assertEqual(row['details']['actor_display'],'Verified User')
  self.assertEqual(row['details']['previous']['name'],'Before')
  self.assertEqual(row['details']['new']['name'],'After')
  from internal_api.back_office_config import _safe_audit_detail
  safe=_safe_audit_detail('{"api_key":"do-not-show","new":{"name":"ok","password":"hidden"}}')
  self.assertNotIn('api_key',safe); self.assertNotIn('password',safe['new'])

 def test_custom_visual_rule_uses_full_engine_conditions_and_reports_duplicate(self):
  draft=json.loads(json.dumps(self.raw)); draft['mapping_version']='custom-v1'; draft['mapping_rulebook']['version']='custom-v1'
  rule={'id':'custom_general_clean','rule_type':'custom','conditions':{'waste_categories':['general'],'material_subtypes':['general'],'visible_conditions':['clean_dry']},'bin_id':'ICT-001-B01','mapping_reason':'custom_general'}
  rules=draft['mapping_rulebook']['ordered_rules']; rules.insert(5,rule)
  duplicate=dict(rule,id='custom_general_clean_copy'); rules.insert(6,duplicate)
  report=validate_draft('ICT-001',draft,{'waste_category':'general','material_subtype':'general','visible_condition':'clean_dry','confidence':0.95})
  self.assertEqual(report['decision']['mapping_rule_name'],'custom_general_clean')
  self.assertEqual(report['decision']['bin_id'],'ICT-001-B01')
  self.assertTrue(any(w['code']=='duplicate_rule' for w in report['warnings']))

 def test_failed_publish_leaves_prior_active_snapshot_unchanged(self):
  broken=json.loads(json.dumps(self.raw)); broken['mapping_version']='broken-v2'; broken['bins'][0]['bin_name']='wrong'
  from internal_api.kiosk_configuration import content_hash
  with self.assertRaises(Exception): publish('ICT-001',broken,'test-admin',confirmed=True,expected_previous_version=self.raw['mapping_version'],content_hash=content_hash(broken))
  db=connect_database(); row=db.execute("SELECT version FROM mapping_versions WHERE location_id='ICT-001' AND retired_at IS NULL").fetchone(); db.close()
  self.assertEqual(row['version'],self.raw['mapping_version'])

if __name__=='__main__': unittest.main()
