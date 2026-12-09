import unittest
from pathlib import Path

from internal_api.mapping_config import load_location_config
from internal_api.mapping_service import MappingService
from internal_api.scan_history import SCAN_METADATA_FIELDS


ROOT = Path(__file__).resolve().parents[2]


class ICT001MappingPolicyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = load_location_config(
            location_id="ICT-001",
            config_dir=ROOT / "internal_api" / "config" / "locations",
        )
        cls.mapper = MappingService(cls.config)

    def resolve(self, category, subtype, *, confidence=0.9, condition="clean_dry", **signals):
        return self.mapper.resolve(
            location_id="ICT-001",
            waste_category=category,
            confidence=confidence,
            object_name_th="fixture item",
            material_subtype=subtype,
            visible_condition=condition,
            **signals,
        )

    def test_confirmed_material_routes_remain_rulebook_owned(self):
        self.assertEqual(self.resolve("pet_bottle", "pet_bottle").bin_number, 2)
        self.assertEqual(self.resolve("plastic", "stretch_plastic").bin_number, 3)
        self.assertEqual(self.resolve("plastic", "rigid_plastic").bin_number, 8)
        self.assertEqual(self.resolve("plastic", "plastic_straw").bin_number, 8)

    def test_unknown_condition_has_no_destination(self):
        decision = self.resolve("glass", "glass", condition="unknown")
        self.assertEqual(decision.classification_status, "condition_unknown")
        self.assertIsNone(decision.bin_id)
        self.assertFalse(decision.mapping_fallback)

    def test_unknown_classification_has_no_destination(self):
        decision = self.resolve("unknown", "unknown", condition="unknown")
        self.assertEqual(decision.classification_status, "unknown")
        self.assertIsNone(decision.bin_number)
        self.assertFalse(decision.mapping_fallback)

    def test_low_confidence_known_classification_falls_back_to_bin_one(self):
        decision = self.resolve("general", "general", confidence=0.63, condition="unknown")
        self.assertEqual(decision.classification_status, "low_confidence")
        self.assertEqual(decision.bin_number, 1)
        self.assertTrue(decision.mapping_fallback)
        self.assertEqual(decision.mapping_reason, "low_confidence_fallback")

    def test_low_confidence_plastic_straw_falls_back_instead_of_going_to_rdf(self):
        decision = self.resolve("plastic", "plastic_straw", confidence=0.69, condition="clean_dry")
        self.assertEqual(decision.classification_status, "low_confidence")
        self.assertEqual(decision.bin_number, 1)
        self.assertTrue(decision.mapping_fallback)

    def test_low_confidence_pet_bottle_never_guesses_bin_two(self):
        decision = self.resolve("pet_bottle", "pet_bottle", confidence=0.65, condition="clean_dry")
        self.assertEqual(decision.classification_status, "low_confidence")
        self.assertNotEqual(decision.bin_number, 2)

    def test_low_confidence_hazardous_and_infectious_keep_their_configured_bins(self):
        for category, subtype, expected_bin in (
            ("hazardous", "hazardous", 9),
            ("infectious", "infectious", 10),
        ):
            with self.subTest(category=category):
                decision = self.resolve(category, subtype, confidence=0.63, condition="unknown")
                self.assertEqual(decision.classification_status, "low_confidence")
                self.assertEqual(decision.bin_number, expected_bin)
                self.assertFalse(decision.mapping_fallback)

    def test_explicit_contamination_keeps_existing_bin_one_safety_rule(self):
        decision = self.resolve("plastic", "rigid_plastic", condition="clean_dry", has_liquid=True)
        self.assertEqual(decision.bin_number, 1)
        self.assertTrue(decision.mapping_fallback)

    def test_policy_versions_and_audit_fields(self):
        self.assertEqual(self.config.mapping_version, "ICT-10-bin-v7")
        self.assertEqual(self.config.mapping_rulebook["version"], "ICT-physical-bin-rules-v5")
        self.assertIn("azure_tags", SCAN_METADATA_FIELDS)
        self.assertIn("azure_raw_response", SCAN_METADATA_FIELDS)


if __name__ == "__main__":
    unittest.main()
