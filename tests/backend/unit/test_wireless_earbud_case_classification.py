import json
import unittest
from pathlib import Path

from internal_api import app
from internal_api.mapping_config import load_location_config
from internal_api.mapping_service import MappingService
from internal_api.model_request import CLASSIFICATION_JSON_SCHEMA


ROOT = Path(__file__).resolve().parents[3] / "Backend"


class WirelessEarbudCaseClassificationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapper = MappingService(load_location_config(
            location_id="ICT-001",
            config_dir=ROOT / "internal_api/config/locations",
        ))

    def response(self, *, case_type, category, subtype, name="กล่องเก็บหูฟังไร้สาย", confidence=0.9):
        primary = {
            "object_name_th": name,
            "waste_category": category,
            "material_subtype": subtype,
            "confidence": confidence,
        }
        candidates = [
            primary,
            {**primary, "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.4},
            {**primary, "waste_category": "unknown", "material_subtype": "unknown", "confidence": 0.1},
        ]
        return {
            **primary,
            "wireless_earbud_case_type": case_type,
            "medicine_remaining": "unknown",
            "visible_object_detected": True,
            "classification_reason": "visible_evidence",
            "resin_identification_code": "unknown",
            "visible_condition": "clean_dry",
            "top_candidates": candidates,
            "has_food_scraps": False,
            "has_liquid": False,
        }

    def classify_and_map(self, payload):
        raw = json.dumps(payload, ensure_ascii=False)
        app._validate_model_content(raw)
        parsed = app._parse_model_response(raw)
        decision = self.mapper.resolve(
            location_id="ICT-001",
            waste_category=parsed[0],
            confidence=parsed[7],
            object_name_th=parsed[1],
            material_subtype=parsed[2],
            visible_condition=parsed[4],
        )
        return parsed, decision

    def test_charging_case_with_electronic_evidence_classifies_as_ewaste_bin_7(self):
        parsed, decision = self.classify_and_map(self.response(
            case_type="wireless_earbud_charging_case",
            category="ewaste",
            subtype="e_waste",
        ))
        self.assertEqual(parsed[0], "ewaste")
        self.assertEqual(parsed[2], "e_waste")
        self.assertEqual(decision.bin_number, 7)
        self.assertEqual(decision.mapping_reason, "electronic_waste")

    def test_non_electronic_storage_case_keeps_existing_rigid_plastic_policy(self):
        parsed, decision = self.classify_and_map(self.response(
            case_type="non_electronic_storage_case",
            category="plastic",
            subtype="rigid_plastic",
        ))
        self.assertEqual(parsed[0], "plastic")
        self.assertEqual(parsed[2], "rigid_plastic")
        self.assertEqual(decision.bin_number, 8)
        self.assertEqual(decision.mapping_reason, "clean_dry_rigid_plastic_rdf")

    def test_ambiguous_case_stays_unknown_and_uses_bin_one_fallback(self):
        parsed, decision = self.classify_and_map(self.response(
            case_type="unknown",
            category="unknown",
            subtype="unknown",
            confidence=0.5,
        ))
        self.assertEqual(parsed[0], "unknown")
        self.assertEqual(parsed[2], "unknown")
        self.assertEqual(decision.bin_number, 1)
        self.assertTrue(decision.mapping_fallback)
        self.assertFalse(decision.object_name_override_applied)

    def test_prompt_and_schema_require_evidence_based_case_distinction(self):
        for evidence in ("charging port", "electrical charging contacts", "LED indicator", "battery/electronic housing", "earbuds visibly docked"):
            self.assertIn(evidence, app.PROMPT)
        self.assertIn('"หูฟัง"', app.PROMPT)
        self.assertIn("alone do not establish charging electronics", app.PROMPT)
        self.assertEqual(
            CLASSIFICATION_JSON_SCHEMA["properties"]["wireless_earbud_case_type"]["enum"],
            ["wireless_earbud_charging_case", "non_electronic_storage_case", "unknown"],
        )


if __name__ == "__main__":
    unittest.main()
