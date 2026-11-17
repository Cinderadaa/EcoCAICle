"""Crop files are stored beside their original and exposed by scan history. Originals never change."""
import tempfile
import unittest
import uuid
from pathlib import Path

from internal_api.inference_storage import (
    ImageMetadata,
    InferenceStorage,
    StorageConfig,
    StorageFailure,
    StoredImage,
)
from internal_api.scan_history import ScanHistoryService, ScanNotFoundError

ORIGINAL = b"\xff\xd8\xff original-jpeg-bytes"
CROP = b"\x89PNG\r\n\x1a\n crop-bytes"
METADATA = ImageMetadata(mime_type="image/jpeg", extension="jpg")


class CropStorageTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.storage = InferenceStorage(StorageConfig(root=self.root))
        self.storage.initialize()
        self.request_id = str(uuid.uuid4())

    def tearDown(self):
        self._tmp.cleanup()

    def _record(self, stored: StoredImage):
        self.storage.append_inference_record({
            "request_id": self.request_id,
            "timestamp": "2026-11-17T10:00:00+00:00",
            "status": "confirmed",
            "waste_category": "plastic",
            "image_id": stored.image_id,
        })

    def test_crop_is_saved_beside_original_and_original_is_unchanged(self):
        stored = self.storage.save_image(self.request_id, ORIGINAL, METADATA)
        crop_id = self.storage.save_crop(stored, self.request_id, CROP)

        self.assertEqual(Path(crop_id).parent, Path(stored.image_id).parent)
        self.assertEqual((self.root / crop_id).read_bytes(), CROP)
        self.assertEqual((self.root / stored.image_id).read_bytes(), ORIGINAL)

    def test_scan_history_reports_and_serves_crop(self):
        stored = self.storage.save_image(self.request_id, ORIGINAL, METADATA)
        self.storage.save_crop(stored, self.request_id, CROP)
        self._record(stored)
        service = ScanHistoryService(self.storage)

        item = service.list_scans()["items"][0]
        self.assertTrue(item["image_available"])
        self.assertTrue(item["crop_available"])
        self.assertEqual(service.image_path(self.request_id).read_bytes(), ORIGINAL)
        self.assertEqual(service.image_path(self.request_id, kind="crop").read_bytes(), CROP)

    def test_scan_without_crop_reports_unavailable(self):
        stored = self.storage.save_image(self.request_id, ORIGINAL, METADATA)
        self._record(stored)
        service = ScanHistoryService(self.storage)

        self.assertFalse(service.list_scans()["items"][0]["crop_available"])
        with self.assertRaises(ScanNotFoundError):
            service.image_path(self.request_id, kind="crop")

    def test_boxed_overlay_is_saved_and_reported(self):
        stored = self.storage.save_image(self.request_id, ORIGINAL, METADATA)
        self._record(stored)
        service = ScanHistoryService(self.storage)
        self.assertFalse(service.list_scans()["items"][0]["boxed_available"])

        boxed_id = self.storage.save_sidecar(stored, self.request_id, "_boxed", "jpg", b"\xff\xd8boxed")
        self.assertEqual((self.root / boxed_id).read_bytes(), b"\xff\xd8boxed")
        self.assertTrue(service.list_scans()["items"][0]["boxed_available"])
        self.assertEqual(service.image_path(self.request_id, kind="boxed").read_bytes(), b"\xff\xd8boxed")
        self.assertEqual(service.image_path(self.request_id).read_bytes(), ORIGINAL)

    def test_sidecar_rejects_unknown_type(self):
        stored = self.storage.save_image(self.request_id, ORIGINAL, METADATA)
        with self.assertRaises(StorageFailure):
            self.storage.save_sidecar(stored, self.request_id, "_evil", "jpg", b"x")

    def test_crop_rejects_unsafe_original_path(self):
        unsafe = StoredImage(image_id="../outside.jpg", image_path="../outside.jpg",
                             mime_type="image/jpeg", extension="jpg")
        with self.assertRaises(StorageFailure):
            self.storage.save_crop(unsafe, self.request_id, CROP)


if __name__ == "__main__":
    unittest.main()
