import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from internal_api.evaluations import qwen_model_benchmark as benchmark


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self):
        return self.payload


def make_dataset(root: Path, nested_unmapped: bool = False) -> None:
    """Synthetic layout: empty placeholder files only, no real image data.

    With nested_unmapped=True, adds a PNG in a sub-subfolder of a class folder,
    which must be rejected (JPEG-only, immediate class folder required).
    """
    for folder, names in {
        "cardboard": ["c1.jpg"],
        "paper": ["p1.JPG", "p2.jpeg"],
        "trash": ["t1.jpg"],
        "other": ["o1.jpg"],
    }.items():
        (root / folder).mkdir(parents=True, exist_ok=True)
        for name in names:
            (root / folder / name).touch()
    (root / "paper" / "notes.txt").touch()
    if nested_unmapped:
        (root / "paper" / "sub").mkdir()
        (root / "paper" / "sub" / "p3.jpg").touch()


class QwenModelBenchmarkTests(unittest.TestCase):
    def test_recursive_collection_uses_jpeg_only_and_class_mapping(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_dataset(root, nested_unmapped=True)
            with self.assertRaisesRegex(benchmark.BenchmarkError, "unmapped class folder: sub"):
                benchmark.collect_images(root)
            (root / "paper" / "sub" / "p3.jpg").unlink()
            (root / "paper" / "sub").rmdir()
            images = benchmark.collect_images(root)
            self.assertEqual(len(images), 5)
            self.assertEqual(benchmark.image_format_counts(images), {"jpeg": 1, "jpg": 4})
            self.assertEqual(
                benchmark.class_counts(images),
                {"general_waste": 1, "paper_cardboard": 3, "rdf_plastic_candidate": 1},
            )
            self.assertEqual(benchmark.image_key(images[0]), "cardboard/c1.jpg")

    def test_image_directly_in_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "loose.jpg").touch()
            with self.assertRaisesRegex(benchmark.BenchmarkError, "root directory"):
                benchmark.collect_images(root)

    def test_prediction_and_ground_truth_are_mapped_before_accuracy(self):
        truth = {"a/1.jpg": "paper_cardboard", "b/2.jpg": "pet_bottle", "c/3.jpg": "general_waste"}
        rows = [
            {"filename": "a/1.jpg", "prediction": "cardboard", "latency_ms": 1},  # mapped -> paper_cardboard, correct
            {"filename": "b/2.jpg", "prediction": "glass", "latency_ms": 2},      # wrong
            {"filename": "c/3.jpg", "prediction": "trash", "latency_ms": 3},      # mapped -> general_waste, correct
        ]
        self.assertEqual(benchmark.accuracy(rows, truth), 2 / 3)
        self.assertIsNone(benchmark.accuracy(rows, None))

    def test_mocked_model_response_returns_prediction_confidence_and_latency(self):
        response = {"choices": [{"message": {"content": '{"waste_category":"paper","confidence":0.91}'}}]}
        with patch.object(benchmark.urllib.request, "urlopen", return_value=FakeResponse(response)) as urlopen:
            result = benchmark.call_model("https://example.test/v1", "secret", "model-a", "prompt", b"image", 1)
        self.assertEqual(result["prediction"], "paper")
        self.assertEqual(result["confidence"], 0.91)
        self.assertGreaterEqual(result["latency_ms"], 0)
        request = urlopen.call_args.args[0]
        payload = json.loads(request.data.decode("utf-8"))
        self.assertEqual(payload["model"], "model-a")
        self.assertIn("base64", payload["messages"][0]["content"][1]["image_url"]["url"])

    def test_percentiles(self):
        self.assertEqual(benchmark.percentile([10, 20, 30], 0.5), 20)
        self.assertEqual(benchmark.percentile([10, 20, 30], 0.95), 30)
        self.assertIsNone(benchmark.percentile([], 0.5))

    def test_output_must_be_outside_repository(self):
        with self.assertRaises(benchmark.BenchmarkError):
            benchmark.outside_repo(Path("internal_api/evaluations/results"), "--output-dir")
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(benchmark.outside_repo(Path(directory), "--output-dir"), Path(directory).resolve())

    def test_count_only_reports_counts_without_calling_any_model(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_dataset(root)
            out = io.StringIO()
            with patch.object(benchmark.urllib.request, "urlopen") as urlopen, redirect_stdout(out):
                code = benchmark.main(["--images-dir", str(root), "--count-only"])
        self.assertEqual(code, 0)
        urlopen.assert_not_called()
        self.assertIn("images=5", out.getvalue())
        self.assertNotIn(str(root), out.getvalue())

    def test_main_requires_exactly_three_models_before_any_request(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_dataset(root)
            with patch.object(benchmark.urllib.request, "urlopen") as urlopen, redirect_stdout(io.StringIO()):
                code = benchmark.main([
                    "--images-dir", str(root), "--models", "a,b",
                    "--output-dir", directory, "--api-url", "https://example.test/v1",
                ])
        self.assertEqual(code, 2)
        urlopen.assert_not_called()

    def test_missing_images_dir_reports_without_embedding_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            missing = Path(directory) / "no_such_images"
            out = io.StringIO()
            with redirect_stdout(out):
                code = benchmark.main(["--images-dir", str(missing), "--count-only"])
        self.assertEqual(code, 2)
        self.assertNotIn(str(missing), out.getvalue())


if __name__ == "__main__":
    unittest.main()
