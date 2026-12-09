from __future__ import annotations

import asyncio
import hmac
import json
import logging
import mimetypes
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping, Optional
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response

try:  # Supports both Docker's working directory and package-style imports.
    from .azure_tags import (
        AzureErrorDiagnostic,
        AzureTagsClient,
        AzureTagsError,
        crop_image_to_scan_zone,
        redacted_chat_completions_url,
        validate_classification_response,
    )
    from .database import initialize_database, persist_scan_record, seed_reference_data
    from .mapping_config import DEFAULT_CONFIG_DIRECTORY, MappingConfigError, load_location_config
    from .mapping_service import LocationMismatchError, MappingService
    from .inference_storage import (
        DEFAULT_STORAGE_ROOT,
        ImageValidationError,
        InferenceStorage,
        StorageConfig,
        StorageConfigurationError,
        StorageFailure,
        StoredImage,
        validate_image_bytes,
    )
    from .review_service import ReviewService, ReviewServiceError
    from .scan_history import ScanHistoryService, ScanNotFoundError, ScanHistoryUnavailableError
    from .historical_poc import GROUND_TRUTH_SOURCES, build_poc_dataset, public_row
    from .inference_storage import REQUEST_ID_PATTERN
except ImportError:  # pragma: no cover - exercised when running app.py directly
    from azure_tags import (
        AzureErrorDiagnostic,
        AzureTagsClient,
        AzureTagsError,
        crop_image_to_scan_zone,
        redacted_chat_completions_url,
        validate_classification_response,
    )
    from database import initialize_database, persist_scan_record, seed_reference_data
    from mapping_config import DEFAULT_CONFIG_DIRECTORY, MappingConfigError, load_location_config
    from mapping_service import LocationMismatchError, MappingService
    from inference_storage import (
        DEFAULT_STORAGE_ROOT,
        ImageValidationError,
        InferenceStorage,
        StorageConfig,
        StorageConfigurationError,
        StorageFailure,
        StoredImage,
        validate_image_bytes,
    )
    from review_service import ReviewService, ReviewServiceError
    from scan_history import ScanHistoryService, ScanNotFoundError, ScanHistoryUnavailableError
    from historical_poc import GROUND_TRUTH_SOURCES, build_poc_dataset, public_row
    from inference_storage import REQUEST_ID_PATTERN

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - uvicorn[standard] normally provides this
    load_dotenv = None

if load_dotenv is not None:
    load_dotenv()


AZURE_OPENAI_ENDPOINT = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip()
AZURE_OPENAI_API_KEY = os.environ.get("AZURE_OPENAI_API_KEY", "")
AZURE_OPENAI_API_VERSION = os.environ.get("AZURE_OPENAI_API_VERSION", "2024-08-01-preview").strip()
AZURE_OPENAI_DEPLOYMENT = os.environ.get("AZURE_OPENAI_DEPLOYMENT", "").strip()
AZURE_REQUEST_TIMEOUT_SECONDS = 60
AZURE_PROVIDER = "azure-openai"
AZURE_MODEL_IDENTIFIER = AZURE_OPENAI_DEPLOYMENT or "azure-openai-vision"
AZURE_TAGS_CLIENT = AzureTagsClient(
    endpoint=AZURE_OPENAI_ENDPOINT,
    api_key=AZURE_OPENAI_API_KEY,
    api_version=AZURE_OPENAI_API_VERSION,
    deployment=AZURE_OPENAI_DEPLOYMENT,
    timeout_seconds=AZURE_REQUEST_TIMEOUT_SECONDS,
)
REVIEWER_TOKEN = os.environ.get("ECOCAICLE_REVIEWER_TOKEN")
LOGGER = logging.getLogger(__name__)
if not logging.getLogger().handlers:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")


def _log_azure_configuration_diagnostics() -> None:
    required_variables = (
        "AZURE_OPENAI_ENDPOINT",
        "AZURE_OPENAI_API_KEY",
        "AZURE_OPENAI_DEPLOYMENT",
        "AZURE_OPENAI_API_VERSION",
    )
    presence = " ".join(
        f"{name}={'set' if os.environ.get(name, '').strip() else 'not set'}"
        for name in required_variables
    )
    LOGGER.info("Azure OpenAI environment status: %s", presence)
    LOGGER.info(
        "Azure OpenAI request URL (redacted): %s",
        redacted_chat_completions_url(
            AZURE_OPENAI_ENDPOINT,
            AZURE_OPENAI_DEPLOYMENT,
            AZURE_OPENAI_API_VERSION,
        ),
    )


def _trace_scan_event(event: str, cycle_id: str, **details: object) -> None:
    if os.environ.get("ECOCAICLE_SCAN_TRACE") != "1":
        return
    entry = {
        "event": event,
        "cycleId": cycle_id,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        **details,
    }
    print(f"[ScanTrace] {json.dumps(entry, sort_keys=True)}", flush=True)


def _model_details() -> dict[str, str]:
    return {
        "provider": AZURE_PROVIDER,
        "identifier": AZURE_MODEL_IDENTIFIER,
        "version": AZURE_OPENAI_API_VERSION,
    }


app = FastAPI(title="EcoCAICle API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:3002",
        "http://127.0.0.1:3002",
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)


@app.middleware("http")
async def trace_prediction_requests(request: Request, call_next):
    if request.method != "POST" or request.url.path != "/predict":
        return await call_next(request)

    request_id = str(uuid.uuid4())
    request.state.request_id = request_id
    scan_cycle_id = request.headers.get("x-scan-cycle-id", "unknown")
    reset_cycle_id = request.headers.get("x-reset-cycle-id", scan_cycle_id)
    started_at = time.perf_counter()
    LOGGER.info(
        "POST /predict ingress request_id=%s reset_cycle_id=%s content_length=%s",
        request_id,
        reset_cycle_id,
        request.headers.get("content-length"),
    )
    _trace_scan_event(
        "FastAPI prediction request received",
        scan_cycle_id,
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        resetCycleId=reset_cycle_id,
        contentLength=request.headers.get("content-length"),
        azureTimeoutSeconds=AZURE_REQUEST_TIMEOUT_SECONDS,
    )
    try:
        response = await call_next(request)
    except Exception as exc:
        elapsed_ms = round((time.perf_counter() - started_at) * 1000, 3)
        LOGGER.exception(
            "POST /predict failed request_id=%s http_status=500 elapsed_ms=%s",
            request_id,
            elapsed_ms,
        )
        _trace_scan_event(
            "FastAPI prediction request failed",
            scan_cycle_id,
            request_id=request_id,
            name=type(exc).__name__,
            message=str(exc),
            resetCycleId=reset_cycle_id,
            elapsedMs=elapsed_ms,
        )
        raise
    elapsed_ms = round((time.perf_counter() - started_at) * 1000, 3)
    response.headers["X-Request-ID"] = request_id
    LOGGER.info(
        "POST /predict completed request_id=%s http_status=%s elapsed_ms=%s",
        request_id,
        response.status_code,
        elapsed_ms,
    )
    _trace_scan_event(
        "FastAPI prediction request completed",
        scan_cycle_id,
        request_id=request_id,
        status=response.status_code,
        resetCycleId=reset_cycle_id,
        elapsedMs=elapsed_ms,
    )
    return response


# Load and validate the location mapping at startup, then use the immutable
# configuration for /predict resolution. A process restart is intentionally
# required after a JSON configuration change; there is no watcher or hot-reload
# path.
MAPPING_LOCATION_ID = os.environ.get("ECOCAICLE_LOCATION_ID", "ICT-001")
MAPPING_CONFIG_DIRECTORY = os.environ.get("ECOCAICLE_MAPPING_CONFIG_DIR")
MAPPING_CONFIG = None
MAPPING_SERVICE = None
REVIEW_SERVICE = None
SCAN_HISTORY_SERVICE = None
SQLITE_READY = False


def _default_storage() -> InferenceStorage:
    return InferenceStorage(StorageConfig(root=Path(DEFAULT_STORAGE_ROOT)))


try:
    PHASE4_STORAGE = InferenceStorage(StorageConfig.from_environment())
except StorageConfigurationError as exc:
    # Keep imports available for local tooling; startup revalidates the
    # configured root and fails before serving requests if it is unsafe.
    LOGGER.warning(
        "Phase 4 storage configuration unavailable error_type=%s; temporary import fallback selected",
        type(exc).__name__,
    )
    PHASE4_STORAGE = _default_storage()


@app.on_event("startup")
async def load_mapping_foundation() -> None:
    global MAPPING_CONFIG, MAPPING_SERVICE, PHASE4_STORAGE, REVIEW_SERVICE, SCAN_HISTORY_SERVICE, SQLITE_READY
    _log_azure_configuration_diagnostics()
    endpoint_parts = urlsplit(AZURE_OPENAI_ENDPOINT)
    if (
        not AZURE_OPENAI_ENDPOINT
        or not AZURE_OPENAI_API_KEY
        or not AZURE_OPENAI_API_VERSION
        or not AZURE_OPENAI_DEPLOYMENT
        or endpoint_parts.scheme != "https"
        or not endpoint_parts.netloc
    ):
        raise RuntimeError("Azure OpenAI configuration is incomplete or invalid")
    try:
        MAPPING_CONFIG = load_location_config(
            location_id=MAPPING_LOCATION_ID,
            config_dir=MAPPING_CONFIG_DIRECTORY,
        )
        MAPPING_SERVICE = MappingService(MAPPING_CONFIG)
    except MappingConfigError:
        LOGGER.exception(
            "Mapping configuration failed validation for location %s",
            MAPPING_LOCATION_ID,
        )
        raise
    LOGGER.info(
        "Loaded mapping configuration location=%s version=%s",
        MAPPING_CONFIG.location_id,
        MAPPING_CONFIG.mapping_version,
    )
    try:
        initialize_database()
        config_directory = Path(MAPPING_CONFIG_DIRECTORY or DEFAULT_CONFIG_DIRECTORY)
        seed_reference_data(
            MAPPING_CONFIG,
            config_directory / f"{MAPPING_CONFIG.location_id}.json",
        )
        SQLITE_READY = True
        LOGGER.info("SQLite reference data initialized")
    except Exception as exc:
        SQLITE_READY = False
        LOGGER.warning(
            "SQLite startup persistence unavailable error_type=%s",
            type(exc).__name__,
        )
    try:
        # Do not serve prediction traffic unless its configured storage root
        # is available. Each scan requires a persisted image and inference row.
        PHASE4_STORAGE = InferenceStorage(StorageConfig.from_environment())
        PHASE4_STORAGE.initialize()
        LOGGER.info(
            "Phase 4 storage initialized root=%s retention_days=%s",
            PHASE4_STORAGE.config.root,
            PHASE4_STORAGE.config.retention_days,
        )
    except (StorageConfigurationError, StorageFailure):
        LOGGER.exception("Phase 4 storage is unavailable; prediction service cannot start")
        raise
    REVIEW_SERVICE = ReviewService(PHASE4_STORAGE, MAPPING_CONFIG)
    SCAN_HISTORY_SERVICE = ScanHistoryService(PHASE4_STORAGE)



def _safe_azure_api_error_code(diagnostic: AzureErrorDiagnostic | None) -> str:
    if diagnostic is None:
        return "azure_upstream_error"
    if diagnostic.status_code == 401:
        return "azure_auth_failed"
    if diagnostic.status_code == 403:
        message = f"{diagnostic.error_code or ''} {diagnostic.error_message or ''}".casefold()
        if any(marker in message for marker in (
            "firewall",
            "virtual network",
            "vnet",
            "private endpoint",
            "network rule",
            "network access",
            "ip address",
            "public network access",
        )):
            return "azure_network_denied"
        if any(marker in message for marker in (
            "invalid api key",
            "invalid key",
            "api key is invalid",
            "key is invalid",
            "invalid subscription key",
            "authentication failed",
            "unauthorized",
        )):
            return "azure_auth_failed"
        return "azure_access_denied"
    if diagnostic.status_code == 404:
        return "azure_deployment_not_found"
    if diagnostic.status_code == 429:
        return "azure_rate_limited"
    if diagnostic.status_code is None and diagnostic.error_code in {"NetworkError", "Timeout"}:
        return "azure_network_error"
    return "azure_upstream_error"


def _api_error_response(request_id: str, detail: object, *, status_code: int) -> JSONResponse:
    content = {
        "request_id": request_id,
        "location_id": MAPPING_LOCATION_ID,
        "model": _model_details(),
        "prediction": None,
        "object_name_th": None,
        "waste_category": None,
        "material_subtype": None,
        "visible_condition": None,
        "has_food_scraps": None,
        "has_liquid": None,
        "top_candidates": [],
        "confidence": None,
        "mappedBin": None,
        "bin_id": None,
        "bin_number": None,
        "bin_name": None,
        "mapping_version": MAPPING_CONFIG.mapping_version if MAPPING_CONFIG else None,
        "classification_status": "api_error",
        "mapping_fallback": False,
        "mapping_reason": "mapping_not_resolved",
        "status": "api_error",
        "valid_prediction": False,
        "detail": detail,
    }
    return JSONResponse(status_code=status_code, content=content)


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _elapsed_ms(started_at: Optional[float], finished_at: Optional[float] = None) -> Optional[float]:
    if started_at is None:
        return None
    finished = time.perf_counter() if finished_at is None else finished_at
    return round(max(0.0, (finished - started_at) * 1000), 3)


def _storage_diagnostic(request_id: str, operation: str, exc: Exception) -> None:
    LOGGER.warning(
        "Plan B storage operation failed request_id=%s operation=%s error_type=%s",
        request_id,
        operation,
        type(exc).__name__,
    )


def _safe_ground_truth_seed(request_id: str, timestamp: str, stored_image: Optional[StoredImage]) -> None:
    if stored_image is None:
        return
    review_record = {
        "request_id": request_id,
        "image_id": stored_image.image_id,
        "image_path": stored_image.image_path,
        "created_at": timestamp,
        "review_status": "unreviewed",
        "ground_truth_object_name_th": None,
        "ground_truth_waste_category": None,
        "ground_truth_has_food_scraps": None,
        "reviewer_id": None,
        "reviewed_at": None,
        "notes": None,
    }
    try:
        PHASE4_STORAGE.append_ground_truth_seed(review_record)
    except Exception as exc:
        _storage_diagnostic(request_id, "ground_truth_seed", exc)


def _safe_inference_record(
    *,
    request_id: str,
    timestamp: str,
    request_started_at: float,
    inference_started_at: Optional[float],
    stored_image: Optional[StoredImage],
    image_save_status: str,
    storage_error_type: Optional[str],
    object_name_th: Optional[str] = None,
    waste_category: Optional[str] = None,
    material_subtype: Optional[str] = None,
    resin_identification_code: Optional[str] = None,
    visible_condition: Optional[str] = None,
    confidence: Optional[float] = None,
    has_food_scraps: Optional[bool] = None,
    bin_id: Optional[str] = None,
    bin_number: Optional[int] = None,
    bin_name: Optional[str] = None,
    mapping_version: Optional[str] = None,
    classification_status: Optional[str] = None,
    mapping_fallback: Optional[bool] = None,
    status: str = "unknown",
    error_type: Optional[str] = None,
    top_candidates: Optional[list[dict[str, object]]] = None,
    review_flags: Optional[dict[str, object]] = None,
    has_liquid: Optional[bool] = None,
    visible_object_detected: Optional[bool] = None,
    classification_reason: Optional[str] = None,
    object_name_override_applied: bool = False,
    mapping_reason: Optional[str] = None,
    mapping_rule_name: Optional[str] = None,
    confidence_threshold_used: Optional[float] = None,
    disposal_state: Optional[str] = None,
    action_required: Optional[str] = None,
    azure_raw_response: Optional[Mapping[str, object]] = None,
    condition_assessment: str = "unsupported",
    liquid_assessment: str = "unsupported",
    food_scraps_assessment: str = "unsupported",
    azure_input_source: str = "original",
    azure_latency_ms: Optional[float] = None,
) -> None:
    record = {
        "request_id": request_id,
        "timestamp": timestamp,
        "location_id": MAPPING_LOCATION_ID,
        "image_id": stored_image.image_id if stored_image else None,
        "image_path": stored_image.image_path if stored_image else None,
        "image_save_status": image_save_status,
        "image_mime_type": stored_image.mime_type if stored_image else None,
        "confidence": confidence,
        "top_candidates": top_candidates or [],
        "review_flags": review_flags or {},
        "azure_raw_response": dict(azure_raw_response or {}),
        "bin_id": bin_id,
        "bin_number": bin_number,
        "bin_name": bin_name,
        "mapping_version": mapping_version,
        "classification_status": classification_status,
        "visible_object_detected": visible_object_detected,
        "classification_reason": classification_reason,
        "object_name_override_applied": object_name_override_applied,
        "mapping_fallback": mapping_fallback,
        "mapping_reason": mapping_reason or ("mapping_not_resolved" if status == "api_error" else None),
        "mapping_rule_name": mapping_rule_name,
        "confidence_threshold_used": confidence_threshold_used,
        "disposal_state": disposal_state,
        "action_required": action_required,
        "status": status,
        "model_provider": AZURE_PROVIDER,
        "model_identifier": AZURE_MODEL_IDENTIFIER,
        "inference_latency_ms": _elapsed_ms(inference_started_at),
        "azure_latency_ms": azure_latency_ms if azure_latency_ms is not None else _elapsed_ms(inference_started_at),
        "total_latency_ms": _elapsed_ms(request_started_at),
        "azure_input_source": azure_input_source,
        "azure_input_width": stored_image.width if stored_image else None,
        "azure_input_height": stored_image.height if stored_image else None,
        "error_type": error_type,
        "storage_error_type": storage_error_type,
    }
    if any(value is not None for value in (
        object_name_th,
        waste_category,
        material_subtype,
        resin_identification_code,
        visible_condition,
        has_food_scraps,
        has_liquid,
        top_candidates,
        review_flags,
        visible_object_detected,
        classification_reason,
    )):
        record.update({
            "object_name_th": object_name_th,
            "waste_category": waste_category,
            "normalized_waste_category": waste_category,
            "material_subtype": material_subtype or "unknown",
            "resin_identification_code": resin_identification_code or "unknown",
            "visible_condition": visible_condition or "unknown",
            "has_food_scraps": has_food_scraps,
            "has_liquid": has_liquid,
            "condition_assessment": condition_assessment,
            "liquid_assessment": liquid_assessment,
            "food_scraps_assessment": food_scraps_assessment,
            "top_candidates": top_candidates or [],
            "review_flags": review_flags or {},
        })
    try:
        PHASE4_STORAGE.append_inference_record(record)
    except Exception as exc:
        _storage_diagnostic(request_id, "inference_log", exc)
        raise HTTPException(
            status_code=503,
            detail={
                "status": "api_error",
                "error": "inference_record_storage_unavailable",
                "request_id": request_id,
            },
        ) from exc

    if SQLITE_READY:
        try:
            persist_scan_record(record, stored_image=stored_image, model_provider=AZURE_PROVIDER)
        except Exception as exc:
            LOGGER.warning("SQLite scan persistence failed error_type=%s", type(exc).__name__)


def _require_reviewer(request: Request) -> None:
    """Require the configured reviewer token for the internal web app."""

    if not REVIEWER_TOKEN:
        raise HTTPException(
            status_code=503,
            detail={"error": "reviewer_not_configured"},
        )
    provided_token = request.headers.get("X-Reviewer-Token", "")
    if not hmac.compare_digest(provided_token, REVIEWER_TOKEN):
        raise HTTPException(status_code=401, detail={"error": "reviewer_unauthorized"})


def _review_service_or_error() -> ReviewService:
    if REVIEW_SERVICE is None:
        raise HTTPException(
            status_code=503,
            detail={"error": "reviewer_service_unavailable"},
        )
    return REVIEW_SERVICE


def _raise_review_http_error(exc: ReviewServiceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.to_detail()) from exc


@app.get("/review/queue")
async def review_queue(
    request: Request,
    review_status: str = "all",
    predicted_category: Optional[str] = None,
    location_id: Optional[str] = None,
    date_from: Optional[str] = None,
    date_to: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, object]:
    _require_reviewer(request)
    try:
        return _review_service_or_error().queue(
            review_status=review_status,
            predicted_category=predicted_category,
            location_id=location_id,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
            offset=offset,
        )
    except ReviewServiceError as exc:
        _raise_review_http_error(exc)


@app.get("/review/metrics")
async def review_metrics(request: Request) -> dict[str, object]:
    _require_reviewer(request)
    try:
        return _review_service_or_error().metrics()
    except ReviewServiceError as exc:
        _raise_review_http_error(exc)


@app.get("/review/errors")
async def review_errors(
    request: Request,
    error_type: str = "all",
) -> dict[str, object]:
    _require_reviewer(request)
    try:
        return _review_service_or_error().errors(error_type=error_type)
    except ReviewServiceError as exc:
        _raise_review_http_error(exc)


@app.post("/review/annotations/{request_id}")
async def submit_review_annotation(
    request: Request,
    request_id: str,
    payload: dict[str, object] = Body(...),
) -> dict[str, object]:
    _require_reviewer(request)
    try:
        return _review_service_or_error().submit(request_id, payload)
    except ReviewServiceError as exc:
        _raise_review_http_error(exc)


@app.get("/review/images/{image_id:path}")
async def review_image(request: Request, image_id: str) -> Response:
    _require_reviewer(request)
    try:
        image_path = _review_service_or_error().image_path(image_id)
        content = image_path.read_bytes()
    except ReviewServiceError as exc:
        _raise_review_http_error(exc)
    except OSError as exc:
        _raise_review_http_error(
            ReviewServiceError(
                "The review image could not be read",
                error_type=type(exc).__name__,
            )
        )
    media_type = mimetypes.guess_type(str(image_path))[0] or "application/octet-stream"
    return Response(
        content=content,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


def _require_local_scan_history(request: Request) -> None:
    if os.environ.get("ECOAICLE_SCAN_HISTORY_ENABLED") != "1":
        raise HTTPException(status_code=404, detail={"error": "scan_history_unavailable"})


def _scan_history_service_or_error() -> ScanHistoryService:
    if SCAN_HISTORY_SERVICE is None:
        raise HTTPException(status_code=503, detail={"error": "scan_history_unavailable"})
    return SCAN_HISTORY_SERVICE


@app.get("/scan-history")
async def scan_history(
    request: Request,
    limit: int = 20,
    offset: int = 0,
    status: Optional[str] = None,
    waste_category: Optional[str] = None,
    bin_number: Optional[str] = None,
    needs_glass_pet_review: bool = False,
) -> dict[str, object]:
    _require_local_scan_history(request)
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(status_code=400, detail={"error": "invalid_limit"})
    try:
        return _scan_history_service_or_error().list_scans(
            limit=limit,
            offset=offset,
            status=status,
            waste_category=waste_category,
            bin_number=bin_number,
            needs_glass_pet_review=needs_glass_pet_review,
        )
    except ScanHistoryUnavailableError as exc:
        raise HTTPException(status_code=503, detail={"error": "scan_history_unavailable"}) from exc


@app.get("/scan-history/images/{request_id}")
async def scan_history_image(request: Request, request_id: str) -> Response:
    return _scan_image_response(request, request_id, "original")


def _scan_image_response(request: Request, request_id: str, kind: str) -> Response:
    _require_local_scan_history(request)
    try:
        image_path = _scan_history_service_or_error().image_path(request_id, kind=kind)
        content = image_path.read_bytes()
    except ScanNotFoundError as exc:
        raise HTTPException(status_code=404, detail={"error": "scan_image_not_found"}) from exc
    except ScanHistoryUnavailableError as exc:
        raise HTTPException(status_code=503, detail={"error": "scan_history_unavailable"}) from exc
    except OSError as exc:
        raise HTTPException(status_code=404, detail={"error": "scan_image_not_found"}) from exc
    media_type = mimetypes.guess_type(str(image_path))[0] or "application/octet-stream"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


def _poc_sources() -> list[tuple[str, Path]]:
    """Read-only storage roots for the retrospective POC subset."""

    configured = PHASE4_STORAGE.config.root
    sources = [("configured_storage", configured)]
    legacy = Path(DEFAULT_STORAGE_ROOT)
    if legacy.is_dir() and legacy.resolve() != configured.resolve():
        sources.append(("legacy_storage", legacy))
    return sources


def _poc_dataset() -> dict[str, object]:
    if MAPPING_CONFIG is None:
        raise HTTPException(status_code=503, detail={"error": "scan_history_unavailable"})
    try:
        return build_poc_dataset(_poc_sources(), MAPPING_CONFIG)
    except OSError as exc:
        raise HTTPException(status_code=503, detail={"error": "scan_history_unavailable"}) from exc


@app.get("/scan-history/poc")
async def scan_history_poc(
    request: Request,
    limit: int = 20,
    offset: int = 0,
    ground_truth_source: Optional[str] = None,
    waste_category: Optional[str] = None,
    bin_number: Optional[str] = None,
) -> dict[str, object]:
    """Demo-only retrospective subset. Metrics cover human_verified rows only."""

    _require_local_scan_history(request)
    if limit < 1 or limit > 100 or offset < 0:
        raise HTTPException(status_code=400, detail={"error": "invalid_limit"})
    if ground_truth_source is not None and ground_truth_source not in GROUND_TRUTH_SOURCES:
        raise HTTPException(status_code=400, detail={"error": "invalid_ground_truth_source"})
    dataset = _poc_dataset()
    rows = [
        row for row in dataset["rows"]
        if (ground_truth_source is None or row["ground_truth_source"] == ground_truth_source)
        and (waste_category is None or row["historical_prediction"]["waste_category"] == waste_category)
        and (bin_number is None or str(row["historical_mapping"]["bin_number"]) == bin_number)
    ]
    page = rows[offset : offset + limit]
    summary = {key: value for key, value in dataset["summary"].items() if key != "source_fingerprints"}
    return {
        "items": [public_row(row) for row in page],
        "total": len(rows),
        "limit": limit,
        "offset": offset,
        "has_more": offset + len(page) < len(rows),
        "summary": summary,
    }


@app.get("/scan-history/poc/images/{request_id}")
async def scan_history_poc_image(request: Request, request_id: str) -> Response:
    _require_local_scan_history(request)
    if not REQUEST_ID_PATTERN.fullmatch(request_id):
        raise HTTPException(status_code=404, detail={"error": "scan_image_not_found"})
    dataset = _poc_dataset()
    row = next((item for item in dataset["rows"] if item["request_id"] == request_id), None)
    if row is None:
        raise HTTPException(status_code=404, detail={"error": "scan_image_not_found"})
    try:
        content = row["_image_path"].read_bytes()
    except OSError as exc:
        raise HTTPException(status_code=404, detail={"error": "scan_image_not_found"}) from exc
    media_type = mimetypes.guess_type(str(row["_image_path"]))[0] or "application/octet-stream"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )



@app.get("/health")
async def health() -> dict[str, object]:
    return {"status": "ok", "model": _model_details()}


@app.post("/predict")
async def predict(request: Request, file: UploadFile = File(...)) -> object:
    request_id = getattr(request.state, "request_id", None) or str(uuid.uuid4())
    reset_cycle_id = request.headers.get(
        "x-reset-cycle-id",
        request.headers.get("x-scan-cycle-id", "unknown"),
    )
    request_started_at = time.perf_counter()
    timestamp = _utc_timestamp()
    stored_image: Optional[StoredImage] = None
    image_save_status = "failed"
    storage_error_type: Optional[str] = None

    LOGGER.info(
        "Image upload received request_id=%s filename=%s content_type=%s",
        request_id,
        file.filename,
        file.content_type,
    )
    image_bytes = await file.read(PHASE4_STORAGE.config.max_image_bytes + 1)
    try:
        image_metadata = validate_image_bytes(
            image_bytes,
            declared_content_type=file.content_type,
            filename=file.filename,
            max_image_bytes=PHASE4_STORAGE.config.max_image_bytes,
        )
    except ImageValidationError as exc:
        LOGGER.warning(
            "Image validation failed request_id=%s http_status=%s error_type=%s",
            request_id,
            exc.status_code,
            type(exc).__name__,
        )
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc

    try:
        stored_image = PHASE4_STORAGE.save_image(request_id, image_bytes, image_metadata)
        image_save_status = "saved"
        _safe_ground_truth_seed(request_id, timestamp, stored_image)
    except Exception as exc:
        storage_error_type = type(exc).__name__
        _storage_diagnostic(request_id, "image_save", exc)
        _safe_inference_record(
            request_id=request_id,
            timestamp=timestamp,
            request_started_at=request_started_at,
            inference_started_at=None,
            stored_image=None,
            image_save_status=image_save_status,
            storage_error_type=storage_error_type,
            object_name_th=None,
            waste_category=None,
            confidence=None,
            has_food_scraps=None,
            has_liquid=None,
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=MAPPING_CONFIG.mapping_version if MAPPING_CONFIG else None,
            classification_status="api_error",
            mapping_fallback=False,
            status="api_error",
            error_type=type(exc).__name__,
        )
        return _api_error_response(
            request_id,
            {"error": "The uploaded image could not be persisted", "type": type(exc).__name__},
            status_code=503,
        )

    if MAPPING_CONFIG is None:
        response = _api_error_response(
            request_id,
            {"error": "Mapping configuration is not loaded", "type": "MappingConfigurationUnavailable"},
            status_code=503,
        )
        _safe_inference_record(
            request_id=request_id,
            timestamp=timestamp,
            request_started_at=request_started_at,
            inference_started_at=None,
            stored_image=stored_image,
            image_save_status=image_save_status,
            storage_error_type=storage_error_type,
            object_name_th=None,
            waste_category=None,
            confidence=None,
            has_food_scraps=None,
            has_liquid=None,
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=MAPPING_CONFIG.mapping_version if MAPPING_CONFIG else None,
            classification_status="api_error",
            mapping_fallback=False,
            status="api_error",
            error_type="MappingConfigurationUnavailable",
        )
        return response

    inference_started_at = time.perf_counter()
    azure_started_at = time.perf_counter()
    try:
        azure_crop = crop_image_to_scan_zone(
            image_bytes,
            image_metadata.mime_type,
        )
        raw_response = await asyncio.to_thread(
            AZURE_TAGS_CLIENT.analyze,
            azure_crop.image_bytes,
            azure_crop.mime_type,
        )
        azure_latency_ms = _elapsed_ms(azure_started_at)
        classification = validate_classification_response(raw_response)
    except AzureTagsError as exc:
        if exc.diagnostic is not None:
            LOGGER.warning(
                "Azure OpenAI classification failed request_id=%s error_type=%s "
                "azure_status_code=%s azure_request_id=%s azure_correlation_id=%s "
                "azure_error_code=%s azure_error_message=%s",
                request_id,
                type(exc).__name__,
                exc.diagnostic.status_code,
                exc.diagnostic.request_id or "not provided",
                exc.diagnostic.correlation_id or "not provided",
                exc.diagnostic.error_code or "not provided",
                exc.diagnostic.error_message or "not provided",
            )
        else:
            LOGGER.warning(
                "Azure OpenAI classification failed request_id=%s error_type=%s message=%s",
                request_id,
                type(exc).__name__,
                str(exc),
            )
        response = _api_error_response(
            request_id,
            {
                "error": "Azure OpenAI classification failed",
                "type": type(exc).__name__,
                "error_code": _safe_azure_api_error_code(exc.diagnostic),
            },
            status_code=502,
        )
        _safe_inference_record(
            request_id=request_id,
            timestamp=timestamp,
            request_started_at=request_started_at,
            inference_started_at=inference_started_at,
            stored_image=stored_image,
            image_save_status=image_save_status,
            storage_error_type=storage_error_type,
            object_name_th=None,
            waste_category=None,
            confidence=None,
            has_food_scraps=None,
            has_liquid=None,
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=MAPPING_CONFIG.mapping_version if MAPPING_CONFIG else None,
            classification_status="api_error",
            mapping_fallback=False,
            status="api_error",
            error_type=type(exc).__name__,
            classification_reason=str(exc),
            azure_input_source="central_crop",
        )
        return response

    waste_category = classification["waste_category"]
    material_subtype = classification["material_subtype"]
    visible_condition = classification["visible_condition"]
    confidence = classification["confidence"]
    has_liquid = classification["has_liquid"]
    has_food_scraps = classification["has_food_scraps"]
    medicine_remaining = classification["medicine_remaining"]
    object_name_th = classification["object_name_th"]
    classification_reason = classification["classification_reason"]
    top_candidates = classification["top_candidates"]
    azure_raw_response = classification["raw_response"]

    if classification["visible_object_detected"] is False:
        response = {
            "model": _model_details(),
            "request_id": request_id,
            "location_id": MAPPING_LOCATION_ID,
            "valid_prediction": False,
            "prediction": None,
            "object_name_th": object_name_th,
            "waste_category": waste_category,
            "material_subtype": material_subtype,
            "visible_condition": visible_condition,
            "confidence": confidence,
            "has_food_scraps": has_food_scraps,
            "has_liquid": has_liquid,
            "top_candidates": top_candidates,
            "classification_reason": classification_reason,
            "azure_raw_response": azure_raw_response,
            "mappedBin": None,
            "bin_id": None,
            "bin_number": None,
            "bin_name": None,
            "mapping_version": MAPPING_CONFIG.mapping_version,
            "classification_status": "no_object",
            "mapping_fallback": False,
            "mapping_reason": "no_object_visible",
            "action_required": None,
            "disposal": {
                "state": "unavailable",
                "bin": None,
                "mapping_reason": "no_object_visible",
                "mapping_rule_name": None,
                "message_th": "ยังไม่สามารถระบุถังได้",
                "action_required": None,
                "instruction_th": None,
                "preparation": None,
            },
            "status": "unknown",
            "azure_latency_ms": azure_latency_ms,
            "total_latency_ms": _elapsed_ms(request_started_at),
        }
        _safe_inference_record(
            request_id=request_id,
            timestamp=timestamp,
            request_started_at=request_started_at,
            inference_started_at=inference_started_at,
            stored_image=stored_image,
            image_save_status=image_save_status,
            storage_error_type=storage_error_type,
            object_name_th=object_name_th,
            waste_category=waste_category,
            material_subtype=material_subtype,
            visible_condition=visible_condition,
            confidence=confidence,
            has_food_scraps=has_food_scraps,
            has_liquid=has_liquid,
            top_candidates=top_candidates,
            visible_object_detected=False,
            classification_reason=classification_reason,
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=MAPPING_CONFIG.mapping_version,
            classification_status="no_object",
            mapping_fallback=False,
            mapping_reason="no_object_visible",
            disposal_state="unavailable",
            status="unknown",
            azure_input_source="central_crop",
            azure_raw_response=azure_raw_response,
            azure_latency_ms=azure_latency_ms,
        )
        _trace_scan_event(
            "Azure OpenAI classification: no object visible",
            reset_cycle_id,
            request_id=request_id,
        )
        return response

    try:
        mapping_decision = MAPPING_SERVICE.resolve(
            location_id=MAPPING_LOCATION_ID,
            waste_category=waste_category,
            confidence=confidence,
            object_name_th=object_name_th,
            material_subtype=material_subtype,
            visible_condition=visible_condition,
            has_food_scraps=has_food_scraps,
            has_liquid=has_liquid,
            medicine_remaining=medicine_remaining,
            classification_reason=classification_reason,
            enforce_configured_rulebook=True,
        )
        preparation_decision = MAPPING_SERVICE.resolve_preparation(
            location_id=MAPPING_LOCATION_ID,
            waste_category=waste_category,
            has_food_scraps=has_food_scraps,
            has_liquid=has_liquid,
            visible_condition=visible_condition,
            mapping_decision=mapping_decision,
            include_recyclable_rescan_action=True,
        )
    except (LocationMismatchError, KeyError, MappingConfigError) as exc:
        LOGGER.exception("Mapping resolution failed for request_id=%s", request_id)
        _safe_inference_record(
            request_id=request_id,
            timestamp=timestamp,
            request_started_at=request_started_at,
            inference_started_at=inference_started_at,
            stored_image=stored_image,
            image_save_status=image_save_status,
            storage_error_type=storage_error_type,
            object_name_th=object_name_th,
            waste_category=waste_category,
            material_subtype=material_subtype,
            visible_condition=visible_condition,
            confidence=confidence,
            has_food_scraps=has_food_scraps,
            has_liquid=has_liquid,
            top_candidates=top_candidates,
            bin_id=None,
            bin_number=None,
            bin_name=None,
            mapping_version=MAPPING_CONFIG.mapping_version if MAPPING_CONFIG else None,
            classification_status="api_error",
            mapping_fallback=False,
            status="api_error",
            error_type=type(exc).__name__,
            azure_input_source="central_crop",
            azure_raw_response=azure_raw_response,
            azure_latency_ms=azure_latency_ms,
        )
        return _api_error_response(
            request_id,
            {"error": "Mapping configuration could not resolve the prediction", "type": type(exc).__name__},
            status_code=500,
        )

    if mapping_decision.classification_status == "confirmed" or (
        mapping_decision.classification_status == "low_confidence"
        and mapping_decision.mapping_fallback
        and mapping_decision.bin_number == 1
    ):
        status = "success"
    elif mapping_decision.classification_status == "unavailable":
        status = "missing_mapping"
    else:
        status = "unknown"
    preparation = preparation_decision.to_dict()

    LOGGER.info(
        "Azure OpenAI classification mapped request_id=%s waste_category=%s material_subtype=%s "
        "confidence=%s classification_status=%s mapped_bin_number=%s mapping_fallback=%s "
        "mapping_reason=%s azure_latency_ms=%s",
        request_id,
        waste_category,
        material_subtype,
        confidence,
        mapping_decision.classification_status,
        json.dumps(mapping_decision.bin_number),
        mapping_decision.mapping_fallback,
        mapping_decision.mapping_reason,
        azure_latency_ms,
    )

    prediction_payload = {
        "waste_category": waste_category,
        "object_name_th": object_name_th,
        "material_subtype": material_subtype,
        "medicine_remaining": medicine_remaining,
        "visible_object_detected": True,
        "classification_reason": classification_reason,
        "object_name_override_applied": mapping_decision.object_name_override_applied,
        "visible_condition": visible_condition,
        "has_food_scraps": has_food_scraps,
        "has_liquid": has_liquid,
        "top_candidates": top_candidates,
        # Legacy frontend aliases.
        "wasteType": waste_category,
        "itemNameTh": object_name_th,
        "hasFoodScraps": has_food_scraps,
        "hasLiquid": has_liquid,
        "confidence": confidence,
    }
    mapped_bin = None
    if (
        status == "success"
        and mapping_decision.bin_id
        and mapping_decision.bin_number
        and mapping_decision.bin_name
    ):
        bin_definition = MAPPING_CONFIG.bins.get(mapping_decision.bin_id)
        mapped_bin = {
            "id": mapping_decision.bin_id,
            "number": mapping_decision.bin_number,
            "nameTh": mapping_decision.bin_name,
            "wasteType": "general" if mapping_decision.mapping_fallback else waste_category,
            "mappingVersion": mapping_decision.mapping_version,
            "fallback": mapping_decision.mapping_fallback,
            "imageUrl": bin_definition.icon if bin_definition else None,
            "stickerImageUrl": f"/New%20UI%20Mapping/{mapping_decision.bin_number}.png",
            "mappingReason": mapping_decision.mapping_reason,
            "mappingRuleName": mapping_decision.mapping_rule_name,
        }
    action_required = preparation.get("action_required")
    instruction_th = preparation.get("instruction_th")
    disposal_state = (
        "preparation_required" if preparation.get("required") is True
        else "ready" if status == "success" and mapped_bin is not None
        else "unavailable"
    )
    disposal = {
        "hasFoodScraps": has_food_scraps,
        "has_food_scraps": has_food_scraps,
        "hasLiquid": has_liquid,
        "has_liquid": has_liquid,
        "state": disposal_state,
        "bin": mapped_bin,
        "mapping_reason": mapping_decision.mapping_reason,
        "mapping_rule_name": mapping_decision.mapping_rule_name,
        "message_th": None if mapped_bin is not None else "ยังไม่สามารถระบุถังได้",
        "action_required": action_required,
        "instruction_th": instruction_th,
        "preparation": preparation,
    }
    response = {
        "model": _model_details(),
        "request_id": request_id,
        "location_id": MAPPING_LOCATION_ID,
        "valid_prediction": status == "success",
        "prediction": prediction_payload,
        "top_candidates": top_candidates,
        "preparation": preparation,
        "action_required": action_required,
        "disposal": disposal,
        "object_name_th": object_name_th,
        "waste_category": waste_category,
        "material_subtype": material_subtype,
        "visible_condition": visible_condition,
        "confidence": confidence,
        "has_food_scraps": has_food_scraps,
        "has_liquid": has_liquid,
        "azure_raw_response": azure_raw_response,
        "bin_id": mapping_decision.bin_id,
        "bin_number": mapping_decision.bin_number,
        "bin_name": mapping_decision.bin_name,
        "mappedBin": mapped_bin,
        "mappingDecision": {
            "normalizedWasteType": waste_category,
            "binNumber": mapping_decision.bin_number,
            "binName": mapping_decision.bin_name,
            "mappingFallback": mapping_decision.mapping_fallback,
            "classificationStatus": mapping_decision.classification_status,
            "mappingReason": mapping_decision.mapping_reason,
            "mappingRuleName": mapping_decision.mapping_rule_name,
            "confidenceThresholdUsed": mapping_decision.confidence_threshold_used,
            "objectNameOverrideApplied": mapping_decision.object_name_override_applied,
        },
        "mapping_version": MAPPING_CONFIG.mapping_version,
        "classification_status": mapping_decision.classification_status,
        "classificationStatus": mapping_decision.classification_status,
        "mapping_fallback": mapping_decision.mapping_fallback,
        "mappingFallback": mapping_decision.mapping_fallback,
        "mapping_reason": mapping_decision.mapping_reason,
        "mappingReason": mapping_decision.mapping_reason,
        "mapping_rule_name": mapping_decision.mapping_rule_name,
        "status": status,
        "azure_latency_ms": azure_latency_ms,
        "total_latency_ms": _elapsed_ms(request_started_at),
    }
    _safe_inference_record(
        request_id=request_id,
        timestamp=timestamp,
        request_started_at=request_started_at,
        inference_started_at=inference_started_at,
        stored_image=stored_image,
        image_save_status=image_save_status,
        storage_error_type=storage_error_type,
        object_name_th=object_name_th,
        waste_category=waste_category,
        material_subtype=material_subtype,
        visible_condition=visible_condition,
        confidence=confidence,
        has_food_scraps=has_food_scraps,
        has_liquid=has_liquid,
        top_candidates=top_candidates,
        visible_object_detected=True,
        classification_reason=classification_reason,
        object_name_override_applied=mapping_decision.object_name_override_applied,
        bin_id=mapping_decision.bin_id,
        bin_number=mapping_decision.bin_number,
        bin_name=mapping_decision.bin_name,
        mapping_version=MAPPING_CONFIG.mapping_version,
        classification_status=mapping_decision.classification_status,
        mapping_fallback=mapping_decision.mapping_fallback,
        status=status,
        error_type=None,
        mapping_reason=mapping_decision.mapping_reason,
        mapping_rule_name=mapping_decision.mapping_rule_name,
        confidence_threshold_used=mapping_decision.confidence_threshold_used,
        disposal_state=disposal_state,
        action_required=action_required,
        azure_input_source="central_crop",
        azure_raw_response=azure_raw_response,
        azure_latency_ms=azure_latency_ms,
    )
    _trace_scan_event(
        "Azure OpenAI classification mapped",
        reset_cycle_id,
        request_id=request_id,
        status=status,
        wasteCategory=waste_category,
        materialSubtype=material_subtype,
        confidence=confidence,
        mappingFallback=mapping_decision.mapping_fallback,
        mappingReason=mapping_decision.mapping_reason,
        matchedBinId=mapping_decision.bin_id,
        matchedBinNumber=mapping_decision.bin_number,
    )
    return response
