"""Selective reuse of Backend/azure-poc/internal_api/azure_tags.py.

Source SHA-256: 659e130389c7715e7cdf433cf8f7f4426b0075484e17c7bd1e1fbb9f38ea77d2.
Prompt, central crop, Azure API-key client, validation and redaction are reused.
Main-app additions: explicit external-approval guard, bounded/no-redirect HTTP,
TLS-context injection, truncation/ranking/enum validation. POC stays untouched.
"""

from __future__ import annotations

import base64
import io
import json
import math
import re
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, quote, urlencode, urlsplit, urlunsplit

from .provider_policy import require_azure_approval

from PIL import Image

try:  # Supports both ``python -m internal_api...`` and the Docker working dir.
    from .mapping_config import SUPPORTED_MATERIAL_SUBTYPES, SUPPORTED_WASTE_CATEGORIES
except ImportError:  # pragma: no cover - exercised when running from internal_api/
    from mapping_config import SUPPORTED_MATERIAL_SUBTYPES, SUPPORTED_WASTE_CATEGORIES


_SECRET_KEY_PARTS = ("key", "token", "authorization", "password", "secret", "credential")
CENTRAL_SCAN_ZONE = (0.20, 0.15, 0.80, 0.85)

# Adapted from the original Qwen classification prompt (recovered from git
# history at HEAD:Backend/internal_api/app.py). Drops the wireless-earbud-case and
# resin-identification-code concepts, which existed only to feed a
# Qwen-specific heuristic correction layer that this path does not port.
PROMPT = (
    "Classify the main foreground item from visible evidence only; ignore hands, people, "
    "background, labels/caps as the main material, and minor accessories. Do not infer "
    "unseen details or any bin/disposal decision.\n\n"
    "Contents inside transparent packaging: When an item, toy, or product is visible inside a "
    "transparent bag, pouch, or wrapper, classify the contained item as the main object and "
    "treat the outer bag only as packaging. Name the contained item, not its packaging. Never "
    "classify that surrounding bag or wrapper as the waste item or as a top candidate. All "
    "top_candidates must refer to the contained item, not its packaging. If the contained item "
    "is not a supported waste category/subtype or cannot be identified confidently, return "
    "waste_category=\"unknown\" and material_subtype=\"unknown\" with "
    "classification_reason=\"unsupported_product_in_transparent_packaging\"; do not force general, plastic, "
    "or stretch_plastic from the bag's material. The bag itself may be classified as waste "
    "only when it is clearly the discarded item and no product is inside. For an unclear "
    "visible item, used household item, toy, or ordinary discarded rubbish outside such "
    "packaging, use waste_category=\"general\" and material_subtype=\"general\" so the "
    "rulebook recommends Bin 1.\n\n"
    "Set visible_object_detected to false only for a genuinely absent-object frame (empty, "
    "hand-only, or unusably occluded): classification_reason=\"no_object_visible\", Thai "
    "object_name_th=\"ไม่พบวัตถุสำหรับคัดแยกในภาพ\", category/subtype=\"unknown\", confidence "
    "0.0-0.2, unknown condition, and 3 consistent unknown candidates. If an object is visible "
    "but unsupported inside transparent packaging, set visible_object_detected=true and use "
    "classification_reason=\"unsupported_product_in_transparent_packaging\" with unknown "
    "category/subtype. For other visible but unclear or ordinary waste, name it briefly in Thai "
    "and use general category/subtype.\n\n"
    "Use waste_category from general, pet_bottle, plastic, paper, glass, metal, ewaste, fuel, "
    "hazardous, infectious, unknown. Use material_subtype from pet_bottle, stretch_plastic, "
    "rigid_plastic, plastic_straw, plastic_spoon, multilayer_packaging, medicine_blister_pack, "
    "snack_sachet, coffee_sachet, refill_pouch, non_recyclable_foam, plastic_coated_paper, "
    "non_recyclable_dry_plastic, paper, cardboard, glass, metal, e_waste, hazardous, "
    "infectious, general, unknown. Medicine blister packs: prioritize visible evidence that "
    "the item is a medicine package over the plastic/foil material. Evidence can include "
    "readable medicine brand/product text (for example Tylenol), dosage text (for example "
    "500 mg), medicine names (for example paracetamol), and the foil blister structure with "
    "tablets visibly present. When those clues identify a medicine blister pack, classify it "
    "as waste_category=\"hazardous\", material_subtype=\"medicine_blister_pack\", and "
    "medicine_remaining=\"present\" when tablets remain; use \"empty\" only when clearly no "
    "medicine remains, otherwise \"unknown\". A medicine blister pack with visible tablets "
    "must not be called generic plastic or multilayer_packaging even though its packaging is "
    "mixed plastic and foil. Printed product text alone on generic packaging is not enough: "
    "require visual evidence of the medicine blister pack. Generic multilayer packaging "
    "without medicine evidence remains plastic/multilayer_packaging. These are classification "
    "labels only: never choose a bin or disposal route. For all other items set "
    "medicine_remaining=\"unknown\".\n\n"
    "Material-first decision order for bottles: decide the material before judging liquid or "
    "cleanliness. First inspect only material evidence: wall thickness/rigidity, glass-like "
    "reflections, neck and base geometry, seams, dents, squeeze deformation, and overall "
    "rigidity. For glass versus PET, use these material cues. Do not use the presence, "
    "absence, color, or amount of water/liquid as evidence for PET or glass. A bottle with "
    "liquid can still be glass; a dry bottle can still be PET. If material evidence is "
    "insufficient or contradictory, use unknown and lower confidence rather than forcing PET "
    "from shape, label, transparency, or beverage context. Only after setting "
    "waste_category/material_subtype, independently set has_food_scraps, has_liquid, and "
    "visible_condition from visible residue/liquid and cleanliness. Never let has_liquid or "
    "visible_condition change the material classification.\n\n"
    "Set visible_condition to clean_dry only when visibly clean and dry, "
    "food_or_liquid_contaminated only for visible residue/liquid, otherwise unknown. Set "
    "has_food_scraps/has_liquid true only when visible.\n\n"
    "PET beverage bottle rule: when the image shows a standard disposable beverage bottle and "
    "its visible packaging/body supports a plastic beverage bottle, set "
    "waste_category=\"pet_bottle\" and material_subtype=\"pet_bottle\" only from material "
    "evidence. Do not label that same beverage bottle as plastic/rigid_plastic. Reserve "
    "plastic/rigid_plastic for rigid plastic containers that are not beverage bottles (such "
    "as tubs or other packaging); do not convert every rigid_plastic item to PET. Do not call "
    "a glass bottle, metal bottle, tumbler, or reusable/insulated container PET based on "
    "shape, label, beverage identity, or liquid. If the image does not distinguish plastic "
    "beverage packaging from glass, metal, or a reusable container, use the evidence-supported "
    "material or unknown; do not infer PET from the object name alone. Distinguish PET from "
    "glass using visible material evidence: glass is often more transparent, has thicker "
    "rigid reflective walls, and shows glass-like neck/base geometry; PET is typically "
    "thinner-walled and may show plastic deformation, dents, seams, or squeeze distortion. Do "
    "not treat transparency, bottle shape, label, beverage contents, or liquid as proof of "
    "PET. If PET versus glass remains visually ambiguous, lower confidence and use unknown "
    "rather than confidently forcing PET. Keep stretch_plastic for visibly flexible bags/film "
    "only.\n\n"
    "For a clearly identifiable smartphone, name it exactly \"โทรศัพท์มือถือ\", set "
    "waste_category to \"ewaste\", and set material_subtype to \"e_waste\". A front-facing "
    "smartphone with its screen visible is phone-specific evidence. A rear-facing smartphone "
    "in a black case remains a smartphone when its camera module or overall phone form is "
    "identifiable. A generic black rectangle or plastic container with no phone-specific "
    "feature is not enough; keep category/subtype \"unknown\". Do not infer ewaste from "
    "rectangular shape or black color.\n\n"
    "Return compact JSON only: one complete JSON object on one line, with no prose, markdown, "
    "explanations, analysis, or reasoning in content. Required top-level keys: object_name_th, "
    "waste_category, material_subtype, medicine_remaining (present, empty, or unknown), "
    "visible_object_detected (boolean), classification_reason, visible_condition, confidence "
    "(number 0-1), top_candidates, has_food_scraps (boolean), has_liquid (boolean). "
    "top_candidates must contain exactly 3 complete valid objects, each with non-empty string "
    "object_name_th, valid waste_category, valid material_subtype, and numeric confidence "
    "0-1. Candidate 1 must match the primary classification; rank all 3 in non-increasing "
    "confidence order. Do not omit, truncate, or add text around the JSON."
)

_REQUIRED_KEYS = frozenset({
    "object_name_th",
    "waste_category",
    "material_subtype",
    "visible_object_detected",
    "classification_reason",
    "visible_condition",
    "confidence",
    "top_candidates",
    "has_food_scraps",
    "has_liquid",
})
_CANDIDATE_FIELDS = frozenset({"object_name_th", "waste_category", "material_subtype", "confidence"})
_MEDICINE_REMAINING_VALUES = frozenset({"present", "empty", "unknown"})


@dataclass(frozen=True)
class AzureErrorDiagnostic:
    status_code: int | None
    request_id: str | None = None
    correlation_id: str | None = None
    error_code: str | None = None
    error_message: str | None = None


class AzureTagsError(RuntimeError):
    """Raised when Azure OpenAI vision cannot produce a safe, valid classification."""

    def __init__(
        self,
        message: str,
        *,
        diagnostic: AzureErrorDiagnostic | None = None,
    ):
        super().__init__(message)
        self.diagnostic = diagnostic


@dataclass(frozen=True)
class CentralScanCrop:
    image_bytes: bytes = field(repr=False)
    mime_type: str
    original_width: int
    original_height: int
    left: int
    top: int
    width: int
    height: int


def crop_image_to_scan_zone(image_bytes: bytes, mime_type: str) -> CentralScanCrop:
    """Return the in-memory central JPEG and geometry sent to the vision model."""
    del mime_type  # The crop is encoded consistently for the vision request.
    try:
        with Image.open(io.BytesIO(image_bytes)) as image:
            width, height = image.size
            left = round(width * CENTRAL_SCAN_ZONE[0])
            top = round(height * CENTRAL_SCAN_ZONE[1])
            right = round(width * CENTRAL_SCAN_ZONE[2])
            bottom = round(height * CENTRAL_SCAN_ZONE[3])
            if right <= left or bottom <= top:
                raise ValueError("central crop has invalid dimensions")
            cropped = image.crop((left, top, right, bottom)).convert("RGB")
            output = io.BytesIO()
            cropped.save(output, format="JPEG", quality=90)
            cropped.close()
            return CentralScanCrop(
                image_bytes=output.getvalue(),
                mime_type="image/jpeg",
                original_width=width,
                original_height=height,
                left=left,
                top=top,
                width=right - left,
                height=bottom - top,
            )
    except (OSError, ValueError) as exc:
        raise AzureTagsError("Azure input crop failed") from exc


def _chat_completions_url(endpoint: str, deployment: str, api_version: str) -> str:
    parts = urlsplit(endpoint)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query["api-version"] = api_version
    path = f"/openai/deployments/{quote(deployment, safe='')}/chat/completions"
    return urlunsplit((parts.scheme, parts.netloc, path, urlencode(query), parts.fragment))


def redacted_chat_completions_url(endpoint: str, deployment: str, api_version: str) -> str:
    """Describe the Azure request target without exposing host, deployment, or query values."""
    request_url = urlsplit(_chat_completions_url(endpoint, deployment, api_version))
    scheme = request_url.scheme if request_url.scheme in {"http", "https"} else "<redacted-scheme>"
    query = "api-version=<redacted>" if request_url.query else "<redacted>"
    return (
        f"{scheme}://<redacted-host>/openai/deployments/<redacted-deployment>/chat/completions"
        f"?{query}"
    )


def _redact_azure_error_text(
    value: object,
    *,
    endpoint: str,
    api_key: str,
    deployment: str,
    limit: int = 512,
) -> str | None:
    if not isinstance(value, str):
        return None
    text = " ".join(value.split())
    endpoint_parts = urlsplit(endpoint)
    secret_values = [api_key, endpoint_parts.netloc, deployment]
    secret_values.extend(secret for _, secret in parse_qsl(endpoint_parts.query) if secret)
    for secret in sorted((item for item in secret_values if item), key=len, reverse=True):
        text = text.replace(secret, "<redacted>")
    text = re.sub(r"(?i)https?://[^\s\"'<>]+", "<redacted-url>", text)
    text = re.sub(
        r"(?i)([?&][^=\s&]*(?:key|token|sig|secret|auth)[^=\s&]*=)[^&\s]+",
        r"\1<redacted>",
        text,
    )
    text = re.sub(r"(?i)\bBearer\s+\S+", "Bearer <redacted>", text)
    text = re.sub(
        r"(?i)\b(api[-_ ]?key|authorization|access[-_ ]?token|token|password|secret)\b\s*[:=]\s*[^,\s;]+",
        r"\1=<redacted>",
        text,
    )
    return text[:limit]


def _safe_azure_identifier(value: object, *, secrets: tuple[str, ...]) -> str | None:
    if not isinstance(value, str):
        return None
    value = value.strip()
    if (
        not value
        or len(value) > 128
        or any(secret and secret in value for secret in secrets)
        or re.fullmatch(r"[A-Za-z0-9._:-]+", value) is None
    ):
        return None
    return value


def _azure_http_error_diagnostic(
    error: urllib.error.HTTPError,
    *,
    endpoint: str,
    api_key: str,
    deployment: str,
) -> AzureErrorDiagnostic:
    endpoint_parts = urlsplit(endpoint)
    secrets = (api_key, endpoint_parts.netloc, deployment)
    headers = getattr(error, "headers", None)

    def header(names: tuple[str, ...]) -> str | None:
        for name in names:
            value = headers.get(name) if headers is not None else None
            identifier = _safe_azure_identifier(value, secrets=secrets)
            if identifier:
                return identifier
        return None

    try:
        payload = json.loads(error.read(4096).decode("utf-8"))
    except (AttributeError, OSError, UnicodeDecodeError, json.JSONDecodeError):
        payload = None
    finally:
        error.close()
    error_payload = payload.get("error", payload) if isinstance(payload, Mapping) else {}
    if not isinstance(error_payload, Mapping):
        error_payload = {}

    return AzureErrorDiagnostic(
        status_code=error.code,
        request_id=header(("apim-request-id", "x-ms-request-id", "x-request-id")),
        correlation_id=header(("x-ms-correlation-request-id", "x-correlation-id")),
        error_code=_safe_azure_identifier(error_payload.get("code"), secrets=secrets),
        error_message=_redact_azure_error_text(
            error_payload.get("message"),
            endpoint=endpoint,
            api_key=api_key,
            deployment=deployment,
        ),
    )


def _azure_transport_error_diagnostic(
    error_code: str,
    error_message: object,
    *,
    endpoint: str,
    api_key: str,
    deployment: str,
) -> AzureErrorDiagnostic:
    safe_message = str(error_message) if error_message is not None else None
    return AzureErrorDiagnostic(
        status_code=None,
        error_code=error_code,
        error_message=_redact_azure_error_text(
            safe_message,
            endpoint=endpoint,
            api_key=api_key,
            deployment=deployment,
        ),
    )


class AzureTagsClient:
    """Call an Azure OpenAI vision-capable deployment with the cropped scan image."""

    def __init__(
        self,
        endpoint: str,
        api_key: str,
        api_version: str,
        deployment: str,
        timeout_seconds: int = 60,
        ssl_context=None,
    ):
        self.endpoint = endpoint.strip()
        self.api_key = api_key
        self.api_version = api_version.strip()
        self.deployment = deployment.strip()
        self.timeout_seconds = timeout_seconds
        self.ssl_context = ssl_context

    def analyze(self, image_bytes: bytes, mime_type: str) -> dict[str, object]:
        require_azure_approval(self.deployment)
        encoded_image = base64.b64encode(image_bytes).decode("ascii")
        body = json.dumps({
            "messages": [
                {"role": "system", "content": PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "Classify the waste item in this scan crop image."},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{encoded_image}"},
                        },
                    ],
                },
            ],
            "temperature": 0,
            "max_completion_tokens": 700,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        return self._request_completion(body)

    def check_connection(self) -> bool:
        """Explicit gated synthetic TEXT probe using the verified chat endpoint.

        Never sends an image. Unlike metadata listing, this may incur token cost.
        It establishes deployment chat access, not vision/rulebook accuracy.
        """
        body = json.dumps({
            "messages": [{"role": "user", "content": 'Return only this JSON object: {"ok":true}'}],
            "temperature": 0, "max_completion_tokens": 16,
            "response_format": {"type": "json_object"},
        }).encode("utf-8")
        return self._request_completion(body).get("ok") is True

    def _request_completion(self, body: bytes) -> dict[str, object]:
        require_azure_approval(self.deployment)
        parts = urlsplit(self.endpoint)
        if (parts.scheme != "https" or not parts.netloc or parts.username or parts.password
                or parts.query or parts.fragment or not self.api_key or not self.api_version):
            raise AzureTagsError("Azure OpenAI configuration is incomplete or invalid")
        request = urllib.request.Request(
            _chat_completions_url(self.endpoint, self.deployment, self.api_version),
            data=body,
            headers={
                "api-key": self.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            method="POST",
        )
        try:
            class NoRedirect(urllib.request.HTTPRedirectHandler):
                def redirect_request(self, req, fp, code, msg, headers, newurl):
                    return None
            handlers = [NoRedirect()]
            if self.ssl_context is not None:
                handlers.append(urllib.request.HTTPSHandler(context=self.ssl_context))
            opener = urllib.request.build_opener(*handlers)
            with opener.open(request, timeout=self.timeout_seconds) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    raise AzureTagsError("Azure response exceeds size limit")
                payload = json.loads(raw.decode("utf-8"))
        except urllib.error.HTTPError as exc:
            diagnostic = _azure_http_error_diagnostic(
                exc,
                endpoint=self.endpoint,
                api_key=self.api_key,
                deployment=self.deployment,
            )
            raise AzureTagsError(
                f"Azure OpenAI request failed with HTTP {exc.code}",
                diagnostic=diagnostic,
            ) from exc
        except urllib.error.URLError as exc:
            diagnostic = _azure_transport_error_diagnostic(
                "Timeout" if isinstance(exc.reason, TimeoutError) else "NetworkError",
                exc.reason,
                endpoint=self.endpoint,
                api_key=self.api_key,
                deployment=self.deployment,
            )
            raise AzureTagsError("Azure OpenAI request failed", diagnostic=diagnostic) from exc
        except TimeoutError as exc:
            diagnostic = _azure_transport_error_diagnostic(
                "Timeout",
                str(exc),
                endpoint=self.endpoint,
                api_key=self.api_key,
                deployment=self.deployment,
            )
            raise AzureTagsError("Azure OpenAI request failed", diagnostic=diagnostic) from exc
        except (json.JSONDecodeError, UnicodeDecodeError) as exc:
            diagnostic = _azure_transport_error_diagnostic(
                "InvalidResponse",
                "Azure OpenAI returned invalid JSON",
                endpoint=self.endpoint,
                api_key=self.api_key,
                deployment=self.deployment,
            )
            raise AzureTagsError("Azure OpenAI response was invalid", diagnostic=diagnostic) from exc
        if not isinstance(payload, dict):
            raise AzureTagsError("Azure OpenAI response was not a JSON object")
        try:
            choice = payload["choices"][0]
            if choice.get("finish_reason") != "stop":
                raise AzureTagsError("Azure completion is truncated, filtered or incomplete")
            content = choice["message"]["content"]
            parsed = json.loads(content)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise AzureTagsError("Azure OpenAI response did not contain parsable JSON content") from exc
        if not isinstance(parsed, dict):
            raise AzureTagsError("Azure OpenAI response content was not a JSON object")
        return parsed


def _is_secret_key(key: object) -> bool:
    normalized = "".join(str(key).casefold().split()).replace("_", "").replace("-", "")
    return any(part in normalized for part in _SECRET_KEY_PARTS)


def redact_response(value: object) -> object:
    """Copy a vision response while redacting secret-like mapping values."""
    if isinstance(value, Mapping):
        return {
            key: "[REDACTED]" if _is_secret_key(key) else redact_response(item)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [redact_response(item) for item in value]
    return value


def _validate_confidence(value: object, *, field_name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise AzureTagsError(f"Model {field_name} is invalid")
    return float(value)


def validate_classification_response(raw_response: object) -> dict[str, object]:
    """Validate the GPT-4o classification JSON; mirrors Qwen's fail-closed rules.

    Required keys, exactly-3 ranked top_candidates, and per-field type/enum
    checks all raise AzureTagsError on any violation so the caller never
    feeds an unvalidated classification into MappingService.
    """
    if not isinstance(raw_response, Mapping):
        raise AzureTagsError("Model content must be a JSON object")

    missing = sorted(_REQUIRED_KEYS - raw_response.keys())
    if missing:
        raise AzureTagsError(f"Model JSON is missing required fields: {','.join(missing)}")

    candidates = raw_response.get("top_candidates")
    if not isinstance(candidates, list) or len(candidates) != 3:
        raise AzureTagsError("Model JSON must contain exactly 3 top_candidates")
    normalized_candidates: list[dict[str, object]] = []
    for index, candidate in enumerate(candidates):
        if not isinstance(candidate, Mapping) or not _CANDIDATE_FIELDS.issubset(candidate.keys()):
            raise AzureTagsError(f"Model top_candidate_{index + 1} is incomplete")
        name = candidate["object_name_th"]
        if not isinstance(name, str) or not name.strip():
            raise AzureTagsError(f"Model top_candidate_{index + 1} invalid field=object_name_th")
        if not isinstance(candidate["waste_category"], str) or candidate["waste_category"] not in SUPPORTED_WASTE_CATEGORIES:
            raise AzureTagsError(f"Model top_candidate_{index + 1} invalid field=waste_category")
        if not isinstance(candidate["material_subtype"], str) or candidate["material_subtype"] not in SUPPORTED_MATERIAL_SUBTYPES:
            raise AzureTagsError(f"Model top_candidate_{index + 1} invalid field=material_subtype")
        candidate_confidence = _validate_confidence(
            candidate["confidence"], field_name=f"top_candidate_{index + 1}.confidence"
        )
        normalized_candidates.append({
            "object_name_th": name.strip(),
            "waste_category": candidate["waste_category"],
            "material_subtype": candidate["material_subtype"],
            "confidence": candidate_confidence,
        })

    object_name_th = raw_response["object_name_th"]
    if not isinstance(object_name_th, str) or not object_name_th.strip():
        raise AzureTagsError("Model object_name_th is empty")
    if not isinstance(raw_response["waste_category"], str) or not isinstance(raw_response["material_subtype"], str):
        raise AzureTagsError("Model classification fields are invalid")
    if not isinstance(raw_response["visible_condition"], str):
        raise AzureTagsError("Model visible_condition is invalid")
    if not isinstance(raw_response["classification_reason"], str) or not isinstance(
        raw_response["visible_object_detected"], bool
    ):
        raise AzureTagsError("Model visibility fields are invalid")
    if not isinstance(raw_response["has_food_scraps"], bool) or not isinstance(raw_response["has_liquid"], bool):
        raise AzureTagsError("Model condition fields are invalid")
    confidence = _validate_confidence(raw_response["confidence"], field_name="confidence")

    medicine_remaining = raw_response.get("medicine_remaining", "unknown")
    if not isinstance(medicine_remaining, str) or medicine_remaining not in _MEDICINE_REMAINING_VALUES:
        raise AzureTagsError("Model medicine_remaining must be present, empty, or unknown")
    if raw_response["material_subtype"] == "medicine_blister_pack" and "medicine_remaining" not in raw_response:
        raise AzureTagsError("medicine_blister_pack requires medicine_remaining")

    if raw_response["waste_category"] not in SUPPORTED_WASTE_CATEGORIES or raw_response["material_subtype"] not in SUPPORTED_MATERIAL_SUBTYPES:
        raise AzureTagsError("Model classification enum is invalid")
    if raw_response["visible_condition"] not in {"clean_dry", "food_or_liquid_contaminated", "unknown"}:
        raise AzureTagsError("Model visible_condition enum is invalid")
    primary = normalized_candidates[0]
    if any(primary[key] != raw_response[key] for key in _CANDIDATE_FIELDS):
        raise AzureTagsError("Primary candidate does not match classification")
    if any(normalized_candidates[i]["confidence"] < normalized_candidates[i + 1]["confidence"] for i in range(2)):
        raise AzureTagsError("Model candidates are not ranked")

    return {
        "object_name_th": object_name_th.strip(),
        "waste_category": raw_response["waste_category"],
        "material_subtype": raw_response["material_subtype"],
        "visible_condition": raw_response["visible_condition"],
        "confidence": confidence,
        "has_liquid": raw_response["has_liquid"],
        "has_food_scraps": raw_response["has_food_scraps"],
        "medicine_remaining": medicine_remaining,
        "visible_object_detected": raw_response["visible_object_detected"],
        "classification_reason": raw_response["classification_reason"],
        "top_candidates": normalized_candidates,
        "raw_response": redact_response(dict(raw_response)),
    }
