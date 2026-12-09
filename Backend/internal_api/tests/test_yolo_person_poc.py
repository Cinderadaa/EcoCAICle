import csv
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

from internal_api.evaluations import yolo_person_poc as poc


class Boxes:
    def __init__(self, classes, confidences):
        self.cls = classes
        self.conf = confidences


class Result:
    def __init__(self, classes, confidences):
        self.boxes = Boxes(classes, confidences)


class MockModel:
    def __init__(self, results):
        self.results = results
        self.calls = []

    def predict(self, **kwargs):
        self.calls.append(kwargs)
        return self.results


class PersonPocTests(unittest.TestCase):
    def test_labels_require_exact_image_set(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "one.jpg").touch()
            labels = root / "labels.csv"
            labels.write_text("filename,has_person\n", encoding="utf-8")
            with self.assertRaisesRegex(poc.PocError, "missing"):
                poc.load_labels(labels, {"one.jpg"})

            labels.write_text("filename,has_person\none.jpg,1\ntwo.jpg,0\n", encoding="utf-8")
            with self.assertRaisesRegex(poc.PocError, "not found"):
                poc.load_labels(labels, {"one.jpg"})

    def test_labels_parse_correctly(self):
        with tempfile.TemporaryDirectory() as directory:
            labels = Path(directory) / "labels.csv"
            labels.write_text("filename,has_person\none.jpg,yes\ntwo.jpg,0\n", encoding="utf-8")
            self.assertEqual(poc.load_labels(labels, {"one.jpg", "two.jpg"}), {"one.jpg": True, "two.jpg": False})

    def test_person_class_is_filtered_after_inference(self):
        model = MockModel([Result([0, 1], [0.81, 0.99])])
        detected, confidence, latency, _ = poc.detect_person(model, Path("image.jpg"), 0.15)
        self.assertTrue(detected)
        self.assertEqual(confidence, 0.81)
        self.assertGreaterEqual(latency, 0)
        self.assertEqual(model.calls[0]["conf"], 0.15)

        empty_model = MockModel([Result([1], [0.99])])
        detected, confidence, _, _ = poc.detect_person(empty_model, Path("image.jpg"), 0.15)
        self.assertFalse(detected)
        self.assertIsNone(confidence)

    def test_run_writes_expected_csv_without_real_image_or_weight(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            images = root / "images"
            images.mkdir()
            (images / "person.jpg").touch()
            (images / "empty.jpg").touch()
            labels = root / "labels.csv"
            labels.write_text("filename,has_person\nperson.jpg,1\nempty.jpg,0\n", encoding="utf-8")
            output = root / "result.csv"
            args = Namespace(images_dir=str(images), labels=str(labels), output_csv=str(output), overlay_dir=None, weights=None, conf=0.15)
            model = MockModel([Result([0], [0.8])])
            summary = poc.run(args, model=model)
            self.assertEqual(summary["image_count"], 2)
            with output.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            self.assertEqual(rows[0]["detected_person"], "1")
            self.assertEqual(rows[1]["detected_person"], "1")

    def test_metrics_recall_fpr_and_percentiles(self):
        rows = [
            {"has_person": True, "detected_person": 1, "latency_ms": 10},
            {"has_person": True, "detected_person": 0, "latency_ms": 20},
            {"has_person": False, "detected_person": 1, "latency_ms": 30},
            {"has_person": False, "detected_person": 0, "latency_ms": 40},
        ]
        summary = poc.summarize(rows)
        self.assertEqual(summary["recall"], 0.5)
        self.assertEqual(summary["fpr"], 0.5)
        self.assertEqual(summary["p50_latency_ms"], 20)
        self.assertEqual(summary["p95_latency_ms"], 40)

    def test_missing_ultralytics_has_clear_error(self):
        with tempfile.TemporaryDirectory() as directory:
            weights = Path(directory) / "person.pt"
            weights.touch()
            with patch.object(poc.importlib, "import_module", side_effect=ImportError("missing")):
                with self.assertRaisesRegex(poc.PocError, "Ultralytics is not installed"):
                    poc.load_person_model(weights)


if __name__ == "__main__":
    unittest.main()
