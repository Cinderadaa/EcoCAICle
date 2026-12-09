import unittest

from internal_api.evaluations.summarize_latency import parse_lines, summarize


class LatencySummaryTests(unittest.TestCase):
    def test_groups_sources_and_reports_median_and_p95(self):
        groups = parse_lines([
            "Image validated request_id=a capture_ms=10",
            "Qwen image prepared request_id=a source=original_resized resize_ms=3",
            "Qwen timing request_id=a upload_ms=20 inference_ms=100 parse_ms=4",
            "Image validated request_id=b capture_ms=12",
            "Qwen image prepared request_id=b source=original_resized resize_ms=5",
            "Qwen timing request_id=b upload_ms=30 inference_ms=200 parse_ms=6",
            "Qwen image prepared request_id=c source=original resize_ms=0",
            "Qwen timing request_id=c upload_ms=40 inference_ms=300 parse_ms=8",
        ])
        self.assertEqual(groups["original_resized"]["resize"], [3.0, 5.0])
        output = summarize(groups)
        self.assertIn("source=original_resized", output)
        self.assertIn("resize: n=2 median_ms=3 p95_ms=5", output)
        self.assertIn("inference: n=2 median_ms=100 p95_ms=200", output)
        self.assertIn("source=original", output)
        self.assertIn("upload: n=1 median_ms=40 p95_ms=40", output)


if __name__ == "__main__":
    unittest.main()
