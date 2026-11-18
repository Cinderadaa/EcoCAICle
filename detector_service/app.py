"""Standalone metadata-only detector. Never writes uploads, crops, or predictions."""
import asyncio
import io
import math
import os
import threading
import warnings
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

MAX_BODY_BYTES = 8 * 1024 * 1024
MAX_IMAGE_PIXELS = 16_000_000
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


@dataclass(frozen=True)
class Settings:
    model_path: str = '/models/best.pt'
    confidence: float = 0.50
    device: str = 'cpu'
    # Optional COCO detector (class 0 = person). Empty disables the /detect-person route.
    person_model_path: str = ''

    @classmethod
    def from_env(cls):
        settings = cls(
            model_path=os.getenv('YOLO_MODEL_PATH', '/models/best.pt'),
            confidence=float(os.getenv('YOLO_CONFIDENCE', '0.50')),
            device=os.getenv('YOLO_DEVICE', 'cpu'),
            person_model_path=os.getenv('YOLO_PERSON_MODEL_PATH', '').strip(),
        )
        if not math.isfinite(settings.confidence) or not 0 <= settings.confidence <= 1:
            raise ValueError('YOLO_CONFIDENCE must be finite and between 0 and 1')
        if settings.device != 'cpu':
            raise ValueError('This CPU-only service requires YOLO_DEVICE=cpu')
        return settings


def load_detector(settings):
    return _load_weights(settings.model_path, settings.device)


def load_person_detector(settings):
    return _load_weights(settings.person_model_path, settings.device)


def _load_weights(model_path, device):
    """Called once at startup, not per request. No download fallback."""
    path = Path(model_path)
    if not path.is_file():
        raise RuntimeError('Mounted detector weights are missing')
    with path.open('rb') as weights:
        if not weights.read(1):
            raise RuntimeError('Mounted detector weights are empty')
    from ultralytics import YOLO

    detector = YOLO(str(path), task='detect')
    if detector.task != 'detect':
        raise RuntimeError('Weights must contain an object detector')
    detector.to(device)
    return detector


def decode_image(body, content_type):
    expected = {'image/jpeg': 'JPEG', 'image/png': 'PNG'}.get(content_type)
    if expected is None:
        raise HTTPException(415, 'Content-Type must be image/jpeg or image/png')
    try:
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(body)) as image:
                if image.format != expected:
                    raise HTTPException(415, 'Image format does not match Content-Type')
                if image.width * image.height > MAX_IMAGE_PIXELS:
                    raise HTTPException(413, 'Image pixel limit exceeded')
                if getattr(image, 'n_frames', 1) != 1:
                    raise HTTPException(415, 'Animated images are unsupported')
                image.load()
                # Coordinates refer to decoded pixel dimensions, without EXIF rotation.
                return image.convert('RGB')
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(413, 'Image pixel limit exceeded') from None
    except (UnidentifiedImageError, OSError, ValueError):
        raise HTTPException(400, 'Invalid or corrupt image') from None


def detection_metadata(results, width, height):
    if len(results) != 1:
        raise ValueError('Expected one detector result for one image')
    detections = []
    boxes = results[0].boxes
    if boxes is not None:
        for box in boxes:
            confidence = float(box.conf[0])
            coords = [float(v) for v in box.xyxy[0]]
            if len(coords) != 4 or not all(math.isfinite(v) for v in coords + [confidence]):
                raise ValueError('Non-finite or malformed detector result')
            if not 0 <= confidence <= 1:
                raise ValueError('Invalid detector confidence')
            x1, y1, x2, y2 = coords
            coords = [max(0.0, min(float(width), x1)), max(0.0, min(float(height), y1)),
                      max(0.0, min(float(width), x2)), max(0.0, min(float(height), y2))]
            if coords[2] <= coords[0] or coords[3] <= coords[1]:
                raise ValueError('Empty detector box')
            detections.append({'confidence': confidence, 'box_xyxy': coords})
    detections.sort(key=lambda d: d['confidence'], reverse=True)
    selected = detections[0] if detections else None
    return {
        'detection_count': len(detections),
        'highest_confidence': selected['confidence'] if selected else None,
        'selected_box_xyxy': selected['box_xyxy'] if selected else None,
        'one_object_eligible': len(detections) == 1 and selected['confidence'] >= 0.50,
        'detections': detections,
        'image_width': width,
        'image_height': height,
    }


def create_app(model_loader=load_detector, person_loader=load_person_detector):
    @asynccontextmanager
    async def lifespan(app):
        app.state.settings = Settings.from_env()
        app.state.model = await run_in_threadpool(model_loader, app.state.settings)
        app.state.model_lock = threading.Lock()
        app.state.person_model = None
        if app.state.settings.person_model_path:
            app.state.person_model = await run_in_threadpool(person_loader, app.state.settings)
        app.state.person_lock = threading.Lock()
        # Bound concurrent request decoding and avoid an unbounded inference queue.
        app.state.request_slots = asyncio.Semaphore(2)
        try:
            yield
        finally:
            app.state.model = None
            app.state.person_model = None

    application = FastAPI(title='YOLO detector metadata service', lifespan=lifespan)

    @application.get('/health')
    async def health():
        if getattr(application.state, 'model', None) is None:
            raise HTTPException(503, 'Detector not ready')
        return {'status': 'ok', 'model_loaded': True, 'device': application.state.settings.device}

    @application.post('/detect')
    async def detect(request: Request):
        if getattr(application.state, 'model', None) is None:
            raise HTTPException(503, 'Detector not ready')
        return await _detect_request(request, application.state.model, application.state.model_lock, None)

    @application.post('/detect-person')
    async def detect_person(request: Request):
        # Used only on the backend's no-object path: reports whether a person is in the frame.
        if getattr(application.state, 'person_model', None) is None:
            raise HTTPException(503, 'Person detector not ready')
        return await _detect_request(
            request, application.state.person_model, application.state.person_lock, [0],
        )

    async def _detect_request(request, model, lock, classes):
        content_type = request.headers.get('content-type', '').split(';', 1)[0].strip().lower()
        if content_type not in ('image/jpeg', 'image/png'):
            raise HTTPException(415, 'Content-Type must be image/jpeg or image/png')
        length = request.headers.get('content-length')
        if length is not None:
            try:
                size = int(length)
            except ValueError:
                raise HTTPException(400, 'Invalid Content-Length') from None
            if size < 0:
                raise HTTPException(400, 'Invalid Content-Length')
            if size > MAX_BODY_BYTES:
                raise HTTPException(413, 'Image body limit exceeded')
        async with application.state.request_slots:
            body = bytearray()
            async for chunk in request.stream():
                if len(body) + len(chunk) > MAX_BODY_BYTES:
                    raise HTTPException(413, 'Image body limit exceeded')
                body.extend(chunk)
            if not body:
                raise HTTPException(400, 'Empty image body')
            image = await run_in_threadpool(decode_image, bytes(body), content_type)
            try:
                def infer():
                    with lock:
                        results = model.predict(
                            source=image, conf=application.state.settings.confidence,
                            device=application.state.settings.device, imgsz=640,
                            save=False, save_txt=False, save_crop=False, save_conf=False,
                            show=False, verbose=False, stream=False, augment=False,
                            classes=classes,
                        )
                        return detection_metadata(results, image.width, image.height)
                return await run_in_threadpool(infer)
            except Exception:
                # Do not log request bytes, boxes, model exceptions, or image contents.
                raise HTTPException(503, 'Detector inference unavailable') from None
            finally:
                image.close()

    return application


app = create_app()
