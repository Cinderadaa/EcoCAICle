"""Optional YOLO detector step in front of Qwen, reached over HTTP only.

This module never imports Torch or Ultralytics. The detector runs as a separate
service (see detector_service/) on 127.0.0.1. The scan path is fail-closed:
Qwen receives an image only after exactly one eligible central detection.

The detector is always used in crop mode for production scans. Rejected and
error results retain the original bytes only as an implementation detail; the
caller must not send them to Qwen or persist them as scans.

The stored original image is never touched here; callers keep the original bytes.
"""

from __future__ import annotations

import io
import json
import logging
import math
import os
import socket
import urllib.error
import urllib.request
import dataclasses
from dataclasses import dataclass
from typing import Callable, Mapping, Optional

from PIL import Image, ImageDraw

LOGGER = logging.getLogger("ecoalcle.yolo_detector")

DEFAULT_URL = "http://127.0.0.1:8002/detect"
DEFAULT_PADDING = 0.10
DEFAULT_TIMEOUT_SECONDS = 2.0
ELIGIBLE_CONFIDENCE = 0.50
MODES = ("crop",)
DETECTOR_MIME_TYPES = ("image/jpeg", "image/png")
MAX_RESPONSE_BYTES = 256 * 1024
DEFAULT_DETECT_MAX_PIXELS = 12_000_000
DETECTOR_HARD_MAX_PIXELS = 16_000_000  # detector_service rejects larger images with 413
CROP_MIME_TYPE = "image/jpeg"
# Normalized (x, y) ranges for a box CENTER to count as the central scan zone (inclusive).
# Boxes whose center falls outside (e.g. keyboard at the frame's lower-left edge) never crop.
DEFAULT_SCAN_ZONE = ((0.20, 0.80), (0.15, 0.85))

Opener = Callable[[urllib.request.Request, float], object]


@dataclass(frozen=True)
class DetectorSettings:
    enabled: bool = True
    mode: str = "crop"
    url: str = DEFAULT_URL
    padding: float = DEFAULT_PADDING
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    detect_max_pixels: int = DEFAULT_DETECT_MAX_PIXELS
    # Person-only COCO route on the detector service. Empty disables the check.
    person_url: str = ""
    scan_zone: tuple = DEFAULT_SCAN_ZONE

    @classmethod
    def from_env(cls, environ: Optional[Mapping[str, str]] = None) -> "DetectorSettings":
        env = os.environ if environ is None else environ
        enabled = str(env.get("YOLO_DETECTOR_ENABLED", "1")).strip().lower() in ("1", "true")

        mode = str(env.get("YOLO_DETECTOR_MODE", "crop")).strip().lower()
        if mode not in MODES:
            LOGGER.warning("Unknown YOLO_DETECTOR_MODE; falling back to crop")
            mode = "crop"

        url = str(env.get("YOLO_DETECTOR_URL", DEFAULT_URL)).strip() or DEFAULT_URL

        padding = _float_or_default(env.get("YOLO_CROP_PADDING"), DEFAULT_PADDING, "YOLO_CROP_PADDING")
        if not 0 <= padding <= 1:
            LOGGER.warning("YOLO_CROP_PADDING outside [0, 1]; using default")
            padding = DEFAULT_PADDING

        timeout = _float_or_default(
            env.get("YOLO_DETECTOR_TIMEOUT_SECONDS"), DEFAULT_TIMEOUT_SECONDS, "YOLO_DETECTOR_TIMEOUT_SECONDS",
        )
        if timeout <= 0:
            LOGGER.warning("YOLO_DETECTOR_TIMEOUT_SECONDS must be positive; using default")
            timeout = DEFAULT_TIMEOUT_SECONDS

        max_pixels = DEFAULT_DETECT_MAX_PIXELS
        raw_max_pixels = env.get("YOLO_DETECT_MAX_PIXELS")
        if raw_max_pixels not in (None, ""):
            try:
                parsed = int(raw_max_pixels)
            except (TypeError, ValueError):
                parsed = 0
            if parsed > 0:
                max_pixels = min(parsed, DETECTOR_HARD_MAX_PIXELS)
            else:
                LOGGER.warning("YOLO_DETECT_MAX_PIXELS must be a positive integer; using default")

        person_url = str(env.get("YOLO_PERSON_DETECTOR_URL", "")).strip()

        return cls(enabled=enabled, mode=mode, url=url, padding=padding,
                   timeout_seconds=timeout, detect_max_pixels=max_pixels, person_url=person_url)


@dataclass(frozen=True)
class QwenImage:
    """Image to send to Qwen, plus a short audit summary for logs."""

    image_bytes: bytes
    mime_type: str
    status: str  # disabled | shadow | crop | fallback
    reason: str
    detection_count: Optional[int] = None
    confidence: Optional[float] = None
    crop_box: Optional[tuple] = None
    # Every valid detection, mapped to original pixels, for structured observability.
    detections: tuple = ()
    yolo_latency_ms: Optional[float] = None
    selected_box: Optional[tuple] = None
    crop_dimensions: Optional[tuple] = None
    qwen_input_dimensions: Optional[tuple] = None
    qwen_input_source: Optional[str] = None

    @property
    def cropped(self) -> bool:
        return self.status == "crop"


class DetectorError(Exception):
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _float_or_default(raw: object, default: float, name: str) -> float:
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        LOGGER.warning("%s is not a number; using default", name)
        return default
    if not math.isfinite(value):
        LOGGER.warning("%s is not finite; using default", name)
        return default
    return value


def _default_opener(request: urllib.request.Request, timeout: float):
    # Empty ProxyHandler: never route the loopback detector call through an HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    return opener.open(request, timeout=timeout)


def _post_for_detections(image_bytes: bytes, mime_type: str, settings: DetectorSettings,
                         opener: Opener) -> dict:
    request = urllib.request.Request(
        settings.url,
        data=image_bytes,
        headers={"Content-Type": mime_type},
        method="POST",
    )
    try:
        response = opener(request, settings.timeout_seconds)
        try:
            body = response.read(MAX_RESPONSE_BYTES + 1)
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
    except urllib.error.URLError as exc:
        if isinstance(exc, urllib.error.HTTPError) and exc.code == 413:
            raise DetectorError("image_too_large") from None
        if isinstance(exc.reason, (socket.timeout, TimeoutError)):
            raise DetectorError("timeout") from None
        raise DetectorError("detector_error") from None
    except (socket.timeout, TimeoutError):
        raise DetectorError("timeout") from None
    except Exception:
        raise DetectorError("detector_error") from None

    if len(body) > MAX_RESPONSE_BYTES:
        raise DetectorError("invalid_response")
    try:
        payload = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise DetectorError("invalid_response") from None
    if not isinstance(payload, dict):
        raise DetectorError("invalid_response")
    return payload


def _validated_detections(payload: dict) -> list:
    detections = payload.get("detections")
    width = payload.get("image_width")
    height = payload.get("image_height")
    if not isinstance(detections, list) or not isinstance(width, int) or not isinstance(height, int):
        raise DetectorError("invalid_response")
    if width <= 0 or height <= 0:
        raise DetectorError("invalid_response")
    if payload.get("detection_count") != len(detections):
        raise DetectorError("invalid_response")

    validated = []
    for item in detections:
        if not isinstance(item, dict):
            raise DetectorError("invalid_response")
        confidence = item.get("confidence")
        box = item.get("box_xyxy")
        if not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
            raise DetectorError("invalid_response")
        if not math.isfinite(confidence) or not 0 <= confidence <= 1:
            raise DetectorError("invalid_response")
        if not isinstance(box, list) or len(box) != 4:
            raise DetectorError("invalid_response")
        coords = []
        for value in box:
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not math.isfinite(value):
                raise DetectorError("invalid_response")
            coords.append(float(value))
        x1, y1, x2, y2 = coords
        if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
            raise DetectorError("invalid_response")
        validated.append({"confidence": float(confidence), "box_xyxy": tuple(coords)})
    return validated


def _padded_box(box: tuple, width: int, height: int, padding: float) -> tuple:
    x1, y1, x2, y2 = box
    pad_x = padding * (x2 - x1)
    pad_y = padding * (y2 - y1)
    left = max(0, math.floor(x1 - pad_x))
    top = max(0, math.floor(y1 - pad_y))
    right = min(width, math.ceil(x2 + pad_x))
    bottom = min(height, math.ceil(y2 + pad_y))
    return (left, top, right, bottom)


MAX_QWEN_IMAGE_SIDE = 768
QWEN_JPEG_QUALITY = 85


def _crop_for_qwen(image_bytes: bytes, width: int, height: int, box: tuple) -> tuple[bytes, tuple, tuple]:
    """Crop, downscale without upscaling, and JPEG-encode entirely in memory."""
    # Same decode convention as the detector: no EXIF transpose, RGB after load.
    with Image.open(io.BytesIO(image_bytes)) as source:
        source.load()
        if source.size != (width, height):
            raise DetectorError("size_mismatch")
        with source.convert("RGB") as rgb:
            cropped = rgb.crop(box)
            crop_dimensions = cropped.size
            longest_side = max(cropped.size)
            if longest_side > MAX_QWEN_IMAGE_SIDE:
                scale = MAX_QWEN_IMAGE_SIDE / longest_side
                resized = cropped.resize(
                    (max(1, round(cropped.width * scale)), max(1, round(cropped.height * scale))),
                    Image.LANCZOS,
                )
            else:
                resized = cropped
            qwen_dimensions = resized.size
            buffer = io.BytesIO()
            resized.save(buffer, format="JPEG", quality=QWEN_JPEG_QUALITY)
            return buffer.getvalue(), crop_dimensions, qwen_dimensions


def _scaled_dims(width: int, height: int, max_pixels: int) -> tuple:
    if width * height <= max_pixels:
        return width, height
    scale = math.sqrt(max_pixels / (width * height))
    return max(1, math.floor(width * scale)), max(1, math.floor(height * scale))


def _detection_input(image_bytes: bytes, mime_type: str, max_pixels: int) -> tuple:
    """Return (bytes, mime, width, height, detect_width, detect_height).

    Oversized images are downscaled to JPEG for detection only. Boxes are mapped
    back to original pixels, and the crop is always taken from the original bytes.
    """
    with Image.open(io.BytesIO(image_bytes)) as source:
        source.load()
        width, height = source.size
        det_width, det_height = _scaled_dims(width, height, max_pixels)
        if (det_width, det_height) == (width, height):
            return image_bytes, mime_type, width, height, width, height
        with source.convert("RGB") as rgb:
            resized = rgb.resize((det_width, det_height), Image.LANCZOS)
            buffer = io.BytesIO()
            resized.save(buffer, format="JPEG", quality=92)
    return buffer.getvalue(), "image/jpeg", width, height, det_width, det_height


def detect_person(image_bytes: bytes, mime_type: str, settings: DetectorSettings, *,
                  request_id: str = "unknown", opener: Optional[Opener] = None) -> Optional[bool]:
    """Return True/False when the person detector answered, None when disabled or failed.

    Called only after Qwen reports no object, so it never changes the bin decision.
    Never raises.
    """
    if not settings.person_url or mime_type not in DETECTOR_MIME_TYPES:
        return None
    try:
        detect_bytes, detect_mime, width, height, det_width, det_height = _detection_input(
            image_bytes, mime_type, settings.detect_max_pixels)
        person_settings = dataclasses.replace(settings, enabled=True, url=settings.person_url)
        payload = _post_for_detections(detect_bytes, detect_mime, person_settings, opener or _default_opener)
        detections = _validated_detections(payload)
        if payload["image_width"] != det_width or payload["image_height"] != det_height:
            raise DetectorError("size_mismatch")
    except Exception as exc:
        reason = exc.reason if isinstance(exc, DetectorError) else type(exc).__name__
        LOGGER.warning("Person detector unavailable request_id=%s reason=%s", request_id, reason)
        return None

    person_detected = any(d["confidence"] >= ELIGIBLE_CONFIDENCE for d in detections)
    LOGGER.info("Person detector request_id=%s person_detected=%s detection_count=%s",
                request_id, person_detected, len(detections))
    return person_detected


def _original(image_bytes: bytes, mime_type: str, status: str, reason: str, **details) -> QwenImage:
    return QwenImage(image_bytes=image_bytes, mime_type=mime_type, status=status, reason=reason, **details)


def prepare_qwen_image(
    image_bytes: bytes,
    mime_type: str,
    settings: Optional[DetectorSettings] = None,
    *,
    request_id: str = "unknown",
    opener: Optional[Opener] = None,
) -> QwenImage:
    """Run the mandatory detector gate and prepare the only permitted Qwen input."""
    settings = settings or DetectorSettings.from_env()
    if not settings.enabled:
        return _original(image_bytes, mime_type, "detector_error", "detector_disabled")

    try:
        result = _detect_and_decide(image_bytes, mime_type, settings, opener or _default_opener,
                                    request_id=request_id)
    except Exception as exc:  # Defensive: never bypass the detector on an unexpected failure.
        LOGGER.warning("YOLO detector step failed request_id=%s error_type=%s", request_id, type(exc).__name__)
        result = _original(image_bytes, mime_type, "detector_error", "detector_error")

    LOGGER.info(
        "YOLO detector request_id=%s mode=%s status=%s reason=%s detection_count=%s confidence=%s crop_box=%s",
        request_id, settings.mode, result.status, result.reason, result.detection_count,
        _round_or_none(result.confidence), result.crop_box,
    )
    return result


def _elapsed_ms(started_at: float) -> float:
    return round(max(0.0, (__import__('time').perf_counter() - started_at) * 1000), 3)


def _round_or_none(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(value, 4)


def _center_in_scan_zone(box: tuple, width: int, height: int, zone: tuple) -> bool:
    """True when the box center, normalized to the original image, lies inside the zone (inclusive)."""
    x1, y1, x2, y2 = box
    center_x = ((x1 + x2) / 2) / width
    center_y = ((y1 + y2) / 2) / height
    (x_low, x_high), (y_low, y_high) = zone
    return x_low <= center_x <= x_high and y_low <= center_y <= y_high


def _detect_and_decide(image_bytes: bytes, mime_type: str, settings: DetectorSettings,
                       opener: Opener, *, request_id: str = "unknown") -> QwenImage:
    detector_started_at = __import__('time').perf_counter()
    if mime_type not in DETECTOR_MIME_TYPES:
        # The detector accepts only JPEG and PNG; WebP and other types go to Qwen unchanged.
        return _original(image_bytes, mime_type, "detector_error", "unsupported_mime_type",
                         yolo_latency_ms=_elapsed_ms(detector_started_at))

    try:
        detect_bytes, detect_mime, width, height, det_width, det_height = _detection_input(
            image_bytes, mime_type, settings.detect_max_pixels)
    except Exception:
        return _original(image_bytes, mime_type, "detector_error", "unreadable_image",
                         yolo_latency_ms=_elapsed_ms(detector_started_at))

    try:
        payload = _post_for_detections(detect_bytes, detect_mime, settings, opener)
        detections = _validated_detections(payload)
    except DetectorError as exc:
        return _original(image_bytes, mime_type, "detector_error", exc.reason,
                         yolo_latency_ms=_elapsed_ms(detector_started_at))
    if payload["image_width"] != det_width or payload["image_height"] != det_height:
        return _original(image_bytes, mime_type, "detector_error", "size_mismatch",
                         yolo_latency_ms=_elapsed_ms(detector_started_at))

    scale_x = width / det_width
    scale_y = height / det_height
    mapped = tuple(
        {
            "confidence": d["confidence"],
            "box_xyxy": tuple(v * s for v, s in zip(d["box_xyxy"], (scale_x, scale_y, scale_x, scale_y))),
        }
        for d in detections
    )

    count = len(detections)
    if count == 0:
        return _original(image_bytes, mime_type, "rejected", "zero_detections", detection_count=0, detections=mapped,
                         yolo_latency_ms=_elapsed_ms(detector_started_at))

    # Only boxes whose center is in the central scan zone can be eligible for a crop.
    central = [d for d in mapped if _center_in_scan_zone(d["box_xyxy"], width, height, settings.scan_zone)]
    eligible = [d for d in central if d["confidence"] >= ELIGIBLE_CONFIDENCE]
    best_confidence = max(d["confidence"] for d in mapped)
    if len(eligible) > 1:
        return _original(image_bytes, mime_type, "rejected", "multiple_in_scan_zone",
                         detection_count=count, confidence=best_confidence, detections=mapped,
                         yolo_latency_ms=_elapsed_ms(detector_started_at))
    if not eligible:
        reason = "ineligible_detection" if central else "outside_scan_zone"
        return _original(image_bytes, mime_type, "rejected", reason,
                         detection_count=count, confidence=best_confidence, detections=mapped,
                         yolo_latency_ms=_elapsed_ms(detector_started_at))

    detection = eligible[0]
    confidence = detection["confidence"]

    # Map detector-space box back to original pixels before padding and cropping.
    original_box = detection["box_xyxy"]
    box = _padded_box(original_box, width, height, settings.padding)
    try:
        crop, crop_dimensions, qwen_input_dimensions = _crop_for_qwen(image_bytes, width, height, box)
    except DetectorError as exc:
        return _original(image_bytes, mime_type, "detector_error", exc.reason,
                         detection_count=count, confidence=confidence, detections=mapped,
                         yolo_latency_ms=_elapsed_ms(detector_started_at), selected_box=original_box)
    except Exception:
        return _original(image_bytes, mime_type, "detector_error", "crop_error",
                         detection_count=count, confidence=confidence, detections=mapped,
                         yolo_latency_ms=_elapsed_ms(detector_started_at), selected_box=original_box)

    return QwenImage(image_bytes=crop, mime_type=CROP_MIME_TYPE, status="crop", reason="single_eligible_detection",
                     detection_count=count, confidence=confidence, crop_box=box, selected_box=original_box,
                     crop_dimensions=crop_dimensions, qwen_input_dimensions=qwen_input_dimensions, detections=mapped,
                     yolo_latency_ms=_elapsed_ms(detector_started_at), qwen_input_source="yolo_crop_resized")


def render_boxed_jpeg(image_bytes: bytes, detections, crop_box=None) -> bytes:
    """Draw detections (red) and the crop region (green) on the original image for review."""
    with Image.open(io.BytesIO(image_bytes)) as source:
        source.load()
        canvas = source.convert("RGB")
    draw = ImageDraw.Draw(canvas)
    line = max(3, round(min(canvas.size) / 200))
    for detection in detections:
        x1, y1, x2, y2 = detection["box_xyxy"]
        draw.rectangle([x1, y1, x2, y2], outline=(230, 30, 30), width=line)
        draw.text((x1 + line * 2, y1 + line * 2), f'{detection["confidence"]:.2f}', fill=(230, 30, 30))
    if crop_box:
        draw.rectangle(list(crop_box), outline=(30, 200, 60), width=line)
    buffer = io.BytesIO()
    canvas.save(buffer, format="JPEG", quality=90)
    return buffer.getvalue()
