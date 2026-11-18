# YOLO detector service

Standalone, CPU-only HTTP detector used by the backend's optional crop step.
It returns detection metadata only. It never writes uploads, crops, or predictions.

## Run (no Docker)

From the existing YOLO runtime, with weights mounted by path:

```bash
cd /var/www/YOLO-TRAIN/EcoAlCle_RADA/detector_service
YOLO_MODEL_PATH=/var/www/YOLO-TRAIN/EcoAlCle_YOLO/runs/detect/waste_yolo11n_20261116_091947/weights/best.pt \
YOLO_DEVICE=cpu \
PYTHONPATH=. \
/var/www/YOLO-TRAIN/EcoAlCle_YOLO/.venv-yolo/bin/uvicorn app:app --host 127.0.0.1 --port 8002
```

- `GET /health` returns 200 once weights are loaded.
- `POST /detect` accepts a raw `image/jpeg` or `image/png` body.

## Environment

| Variable | Default | Notes |
| --- | --- | --- |
| `YOLO_MODEL_PATH` | `/models/best.pt` | Path to the detector weights. |
| `YOLO_CONFIDENCE` | `0.50` | Inference confidence floor. |
| `YOLO_DEVICE` | `cpu` | Any other value is rejected at startup. |
| `YOLO_PERSON_MODEL_PATH` | empty | Optional COCO weights (e.g. `yolo11n.pt`, class 0 = person). Empty disables `/detect-person`. |

## Backend contract

The backend (`internal_api/yolo_detector.py`) calls `YOLO_DETECTOR_URL`
(default `http://127.0.0.1:8002/detect`). The crop is used only when there is exactly one central detection with
confidence ≥ 0.50. Zero, off-zone, low-confidence, multiple, malformed,
timeout, and unavailable outcomes fail closed: Qwen is not called and no scan
image/history record is created.

Person check: when Qwen reports no object, the backend calls
`POST /detect-person` on the original image (only if the backend sets
`YOLO_PERSON_DETECTOR_URL=http://127.0.0.1:8002/detect-person`). A person with
confidence ≥ 0.50 returns `person_detected: true`, and the kiosk shows the
face message. The waste detector (`/detect`) is unchanged and never reports people.

## Tests

```bash
cd detector_service && PYTHONPATH=. /path/to/python -m unittest tests.test_app
```

The tests use mocked inference. They do not import Torch or Ultralytics weights.
