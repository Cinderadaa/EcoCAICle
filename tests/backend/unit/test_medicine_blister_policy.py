import unittest
from pathlib import Path

from internal_api.mapping_config import load_location_config, normalize_medicine_remaining
from internal_api.mapping_service import MappingService


ROOT = Path(__file__).resolve().parents[3] / "Backend"


class MedicineBlisterPolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapper = MappingService(load_location_config(
            location_id="ICT-001",
            config_dir=ROOT / "internal_api" / "config" / "locations",
        ))

    def resolve(self, medicine_remaining, *, category="plastic", subtype="medicine_blister_pack", name="แผงบรรจุภัณฑ์"):
        return self.mapper.resolve(
            location_id="ICT-001",
            waste_category=category,
            confidence=0.95,
            object_name_th=name,
            material_subtype=subtype,
            visible_condition="clean_dry",
            medicine_remaining=medicine_remaining,
        )

    def test_present_and_unknown_medicine_use_hazardous_bin(self):
        for state in ("present", "unknown", None):
            with self.subTest(state=state):
                result = self.resolve(state)
                self.assertEqual(result.bin_number, 9)
                self.assertEqual(result.mapping_reason, "medicine_blister_hazardous_precaution")
                self.assertEqual(result.mapping_rule_name, "medicine_blister_hazardous")
                self.assertNotIn(result.bin_number, {1, 3, 6, 8, 10})
                self.assertFalse(result.mapping_fallback)

    def test_clearly_empty_medicine_blister_uses_general_bin(self):
        result = self.resolve("empty")
        self.assertEqual(result.bin_number, 1)
        self.assertEqual(result.mapping_reason, "empty_medicine_blister_general_waste")
        self.assertEqual(result.mapping_rule_name, "medicine_blister_empty")
        self.assertNotIn(result.bin_number, {3, 6, 8, 9, 10})
        self.assertFalse(result.mapping_fallback)

    def test_generic_multilayer_packaging_does_not_use_medicine_rule(self):
        result = self.resolve(
            "unknown", category="general", subtype="multilayer_packaging",
            name="แผงบรรจุภัณฑ์ยา",
        )
        self.assertEqual(result.bin_number, 1)
        self.assertEqual(result.mapping_reason, "unsupported_material_fallback")
        self.assertTrue(result.mapping_fallback)

    def test_broad_medicine_name_without_narrow_subtype_does_not_use_hazardous_bin(self):
        result = self.resolve("present", category="general", subtype="multilayer_packaging", name="ยาและบรรจุภัณฑ์")
        self.assertEqual(result.bin_number, 1)
        self.assertTrue(result.mapping_fallback)

    def test_existing_material_routes_are_unchanged(self):
        cases = (
            ("plastic", "stretch_plastic", 3),
            ("plastic", "rigid_plastic", 8),
            ("metal", "metal", 6),
            ("infectious", "infectious", 10),
            ("hazardous", "hazardous", 9),
            ("plastic", "multilayer_packaging", 8),
        )
        for category, subtype, expected_bin in cases:
            with self.subTest(category=category, subtype=subtype):
                result = self.resolve("unknown", category=category, subtype=subtype)
                self.assertEqual(result.bin_number, expected_bin)

    def test_medicine_state_is_normalized_and_included_in_model_schema(self):
        from internal_api.app import _parse_model_response
        from internal_api.model_request import CLASSIFICATION_JSON_SCHEMA
        import json

        payload = {
            "object_name_th": "แผงยา",
            "waste_category": "plastic",
            "material_subtype": "medicine_blister_pack",
            "medicine_remaining": "present",
            "visible_object_detected": True,
            "classification_reason": "visible_medicine_blister_pack",
            "resin_identification_code": "unknown",
            "visible_condition": "clean_dry",
            "confidence": 0.95,
            "top_candidates": [
                {"object_name_th": "แผงยา", "waste_category": "plastic", "material_subtype": "medicine_blister_pack", "confidence": 0.95},
                {"object_name_th": "บรรจุภัณฑ์", "waste_category": "plastic", "material_subtype": "multilayer_packaging", "confidence": 0.4},
                {"object_name_th": "พลาสติก", "waste_category": "plastic", "material_subtype": "rigid_plastic", "confidence": 0.2},
            ],
            "has_food_scraps": False,
            "has_liquid": False,
        }
        parsed = _parse_model_response(json.dumps(payload, ensure_ascii=False))
        self.assertEqual(parsed[2], "medicine_blister_pack")
        self.assertEqual(normalize_medicine_remaining(payload["medicine_remaining"]), "present")
        self.assertEqual(CLASSIFICATION_JSON_SCHEMA["properties"]["medicine_remaining"]["enum"], ["present", "empty", "unknown"])


if __name__ == "__main__":
    unittest.main()
