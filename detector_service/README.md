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

## Backend contract

The backend (`internal_api/yolo_detector.py`) calls `YOLO_DETECTOR_URL`
(default `http://127.0.0.1:8002/detect`). The crop is used only when there is
exactly one detection with confidence ≥ 0.50. Every other outcome sends the
original image to Qwen.

## Tests

```bash
cd detector_service && PYTHONPATH=. /path/to/python -m unittest tests.test_app
```

The tests use mocked inference. They do not import Torch or Ultralytics weights.
