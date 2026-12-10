import json
import unittest
from pathlib import Path

from internal_api import app
from internal_api.mapping_config import load_location_config
from internal_api.mapping_service import MappingService


ROOT = Path(__file__).resolve().parents[3] / "Backend"
FIXTURE_PATH = ROOT.parent / "tests/backend/fixtures/e1fa2399-6bce-420a-9079-74e1c7f81bbd.json"


class MedicineBlisterPromptRegressionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
        cls.mapper = MappingService(load_location_config(
            location_id="ICT-001",
            config_dir=ROOT / "internal_api/config/locations",
        ))

    def model_response(self, *, category, subtype, medicine_remaining, name):
        candidate = {
            "object_name_th": name,
            "waste_category": category,
            "material_subtype": subtype,
            "confidence": 0.95,
        }
        alternatives = [
            {**candidate, "waste_category": "plastic", "material_subtype": "multilayer_packaging", "confidence": 0.4},
            {**candidate, "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.1},
        ]
        return json.dumps({
            **candidate,
            "medicine_remaining": medicine_remaining,
            "visible_object_detected": True,
            "classification_reason": "visible_evidence",
            "resin_identification_code": "unknown",
            "visible_condition": "clean_dry",
            "top_candidates": [candidate, *alternatives],
            "has_food_scraps": False,
            "has_liquid": False,
        }, ensure_ascii=False)

    def parse_and_map(self, response):
        parsed = app._parse_model_response(response)
        medicine_state = json.loads(response)["medicine_remaining"]
        decision = self.mapper.resolve(
            location_id="ICT-001",
            waste_category=parsed[0],
            confidence=parsed[7],
            object_name_th=parsed[1],
            material_subtype=parsed[2],
            visible_condition=parsed[4],
            medicine_remaining=medicine_state,
        )
        return parsed, decision

    def test_tylenol_blister_visible_tablets_take_classification_priority_and_use_existing_rule(self):
        expected = self.fixture["expected"]
        parsed, decision = self.parse_and_map(self.model_response(
            category=expected["waste_category"],
            subtype=expected["material_subtype"],
            medicine_remaining=expected["medicine_remaining"],
            name=expected["object_name_th"],
        ))

        self.assertEqual(parsed[0], "hazardous")
        self.assertEqual(parsed[2], "medicine_blister_pack")
        self.assertEqual(decision.bin_number, 9)
        self.assertEqual(decision.mapping_reason, "medicine_blister_hazardous_precaution")
        self.assertEqual(decision.mapping_rule_name, "medicine_blister_hazardous")
        self.assertIn("prioritize visible evidence", app.PROMPT)
        for evidence in ("Tylenol", "500 mg", "paracetamol", "foil blister structure", "tablets visibly present"):
            self.assertIn(evidence, app.PROMPT)
        self.assertIn("must not be called generic plastic or multilayer_packaging", app.PROMPT)

    def test_generic_multilayer_packaging_without_medicine_evidence_stays_generic(self):
        parsed, decision = self.parse_and_map(self.model_response(
            category="plastic",
            subtype="multilayer_packaging",
            medicine_remaining="unknown",
            name="ซองบรรจุภัณฑ์หลายชั้น",
        ))
        self.assertEqual(parsed[0], "plastic")
        self.assertEqual(parsed[2], "multilayer_packaging")
        self.assertEqual(decision.bin_number, 8)
        self.assertNotEqual(decision.mapping_reason, "medicine_blister_hazardous_precaution")


if __name__ == "__main__":
    unittest.main()
