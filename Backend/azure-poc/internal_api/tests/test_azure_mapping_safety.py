import unittest
from pathlib import Path

from internal_api.mapping_config import load_location_config
from internal_api.mapping_service import MappingService


ROOT = Path(__file__).resolve().parents[2]


class AzureMappingSafetyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        config = load_location_config(
            location_id="ICT-001",
            config_dir=ROOT / "internal_api" / "config" / "locations",
        )
        cls.mapper = MappingService(config)

    def test_unknown_condition_does_not_match_clean_rule_or_bin_one(self):
        decision = self.mapper.resolve(
            location_id="ICT-001",
            waste_category="glass",
            material_subtype="glass",
            confidence=0.94,
            object_name_th="ขวดแก้ว",
            visible_condition="unknown",
            has_food_scraps=None,
            has_liquid=None,
        )

        self.assertEqual(decision.classification_status, "condition_unknown")
        self.assertIsNone(decision.bin_id)
        self.assertIsNone(decision.bin_number)
        self.assertFalse(decision.mapping_fallback)
        self.assertEqual(decision.mapping_reason, "condition_assessment_unsupported")

    def test_true_condition_signal_remains_contaminated_not_clean(self):
        decision = self.mapper.resolve(
            location_id="ICT-001",
            waste_category="plastic",
            material_subtype="rigid_plastic",
            confidence=0.94,
            object_name_th="ขวดพลาสติก",
            visible_condition="unknown",
            has_food_scraps=None,
            has_liquid=True,
        )

        self.assertNotEqual(decision.mapping_reason, "clean_dry_rigid_plastic_rdf")
        self.assertEqual(decision.bin_number, 1)
        self.assertTrue(decision.mapping_fallback)

    def test_unknown_classification_never_uses_bin_one_fallback(self):
        decision = self.mapper.resolve(
            location_id="ICT-001",
            waste_category="unknown",
            material_subtype="unknown",
            confidence=0.0,
            object_name_th="unknown",
            visible_condition="unknown",
            has_food_scraps=None,
            has_liquid=None,
        )

        self.assertEqual(decision.classification_status, "unknown")
        self.assertIsNone(decision.bin_id)
        self.assertIsNone(decision.bin_number)
        self.assertFalse(decision.mapping_fallback)


if __name__ == "__main__":
    unittest.main()
