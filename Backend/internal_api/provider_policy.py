"""Server-owned provider policy. No enterprise endpoints or approvals are inferred."""
from __future__ import annotations
import json
import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from .server_credentials import resolve_secret


class ProviderBlocked(RuntimeError):
    def __init__(self, code: str, status_code: int = 503):
        super().__init__(code)
        self.code = code
        self.status_code = status_code


def azure_models() -> list[str]:
    # Do not infer organizational approval from a configured POC deployment.
    raw = os.environ.get("ECOAICLE_AZURE_MODELS", "[]")
    try:
        values = json.loads(raw)
    except ValueError as exc:
        raise ValueError("Invalid server Azure deployment catalog") from exc
    if (not isinstance(values, list) or len(values) > 50 or any(
            not isinstance(v, str) or not v.strip() or v != v.strip() or len(v) > 150
            or any(ord(c) < 32 for c in v) for v in values)):
        raise ValueError("Invalid server Azure deployment catalog")
    return values


def require_azure_approval(model: str) -> None:
    if os.environ.get("ECOAICLE_AZURE_INFERENCE_APPROVED") != "1":
        raise ProviderBlocked("external_inference_not_approved", 403)
    if model not in azure_models():
        raise ProviderBlocked("azure_deployment_not_approved", 403)


def legacy_ollama_enabled() -> bool:
    return (os.environ.get("ECOAICLE_ENABLE_LEGACY_OLLAMA") == "1"
            and os.environ.get("ECOAICLE_ENVIRONMENT", "development").strip().lower() in {"development", "test"})


@dataclass(frozen=True)
class AzureProfile:
    endpoint: str = field(repr=False)
    api_key: str = field(repr=False)
    api_version: str
    deployment: str


def azure_profile(model: str) -> AzureProfile:
    require_azure_approval(model)
    endpoint = os.environ.get("AZURE_OPENAI_ENDPOINT", "").strip()
    try:
        parts = urlsplit(endpoint)
        key = resolve_secret("AZURE_OPENAI_API_KEY") or ""
    except (OSError, ValueError):
        raise ProviderBlocked("azure_server_configuration_incomplete") from None
    version = os.environ.get("AZURE_OPENAI_API_VERSION", "2024-08-01-preview").strip()
    if (parts.scheme != "https" or not parts.netloc or parts.username or parts.password
            or parts.query or parts.fragment or not key or not version):
        raise ProviderBlocked("azure_server_configuration_incomplete")
    return AzureProfile(endpoint, key, version, model)


def azure_status() -> dict:
    """Return safe readiness metadata without exposing endpoint or credentials."""
    try:
        models = azure_models()
        if not models:
            return {"enabled": False, "status": "not_configured",
                    "reason_code": "azure_deployment_allowlist_missing",
                    "reason": "No Azure deployment is configured in ECOAICLE_AZURE_MODELS."}
        azure_profile(models[0])
        return {"enabled": True, "status": "available",
                "reason_code": "azure_configuration_present",
                "reason": "Server approval and credentials are configured; live connectivity is unverified."}
    except ProviderBlocked as exc:
        if exc.code == "external_inference_not_approved":
            reason = "Azure inference is blocked by the server approval gate."
            status = "restricted"
        elif exc.code == "azure_server_configuration_incomplete":
            reason = "Approved deployment exists, but server endpoint or credentials are not configured."
            status = "not_configured"
        else:
            reason = "Azure deployment is restricted by server policy."
            status = "restricted"
        return {"enabled": False, "status": status, "reason_code": exc.code, "reason": reason}
    except (ValueError, OSError):
        return {"enabled": False, "status": "restricted",
                "reason_code": "azure_server_configuration_invalid",
                "reason": "Azure deployment configuration is invalid; contact the platform administrator."}
