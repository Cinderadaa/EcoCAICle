"""Shared provider interface/router; no automatic cross-provider fallback.

Qwen delegates to the existing LiteLLM request builder/transport in app.py.
Azure reuses the selective POC module, then adapts its validated JSON to the
same classifier schema consumed by the existing deterministic mapping pipeline.
"""
from __future__ import annotations
import hashlib
import json
import ssl
import os
import time
from typing import Callable, Protocol

from . import azure_openai
from .provider_policy import ProviderBlocked, azure_profile, legacy_ollama_enabled


class InferenceProvider(Protocol):
    input_source: str
    def prepare(self, image: bytes, mime: str, qwen_preprocessor: Callable) -> tuple: ...
    def complete(self, image: bytes, mime: str, settings, qwen_completion: Callable) -> dict: ...


class QwenProvider:
    input_source = "original_resized"

    def prepare(self, image, mime, qwen_preprocessor):
        return qwen_preprocessor(image, mime)

    def complete(self, image, mime, settings, qwen_completion):
        return qwen_completion(image, mime, settings)


class AzureOpenAIProvider:
    input_source = "azure_central_crop"

    def prepare(self, image, mime, qwen_preprocessor):
        started = time.perf_counter()
        crop = azure_openai.crop_image_to_scan_zone(image, mime)
        return (crop.image_bytes, crop.mime_type, (crop.original_width, crop.original_height),
                (crop.width, crop.height), len(image), len(crop.image_bytes),
                round((time.perf_counter() - started) * 1000, 3))

    def complete(self, image, mime, settings, qwen_completion):
        client = azure_client(settings)
        validated = azure_openai.validate_classification_response(client.analyze(image, mime))
        # The POC intentionally omits resin/earbud evidence. Unknown is the only
        # defensible adapter value; do not manufacture observations from labels.
        canonical = {key: value for key, value in validated.items() if key != "raw_response"}
        canonical["resin_identification_code"] = "unknown"
        canonical["wireless_earbud_case_type"] = "unknown"
        return {"choices": [{"message": {"content": json.dumps(canonical, ensure_ascii=False)},
                             "finish_reason": "stop"}]}


def azure_client(settings, *, health_check: bool = False):
    profile = azure_profile(settings.model)
    context = ssl.create_default_context(cafile=os.environ.get("QWEN_CA_BUNDLE") or None)
    return azure_openai.AzureTagsClient(profile.endpoint, profile.api_key, profile.api_version,
                                       profile.deployment, min(settings.timeout_seconds, 10) if health_check else settings.timeout_seconds,
                                       ssl_context=context)


_PROVIDERS: dict[str, InferenceProvider] = {
    "litellm": QwenProvider(),
    "azure_openai": AzureOpenAIProvider(),
    # Retained legacy transport, not part of the production MVP provider catalog.
    "ollama_native": QwenProvider(),
}


def get_provider(provider: str) -> InferenceProvider:
    if provider not in _PROVIDERS:
        raise ProviderBlocked("provider_not_supported", 422)
    return _PROVIDERS[provider]


def ensure_inference_allowed(settings) -> None:
    get_provider(settings.provider)
    if settings.provider == "azure_openai":
        azure_profile(settings.model)  # Must precede preprocessing/network calls.
    elif settings.provider == "ollama_native" and not legacy_ollama_enabled():
        raise ProviderBlocked("legacy_ollama_disabled", 403)


def complete(settings, image: bytes, mime: str, qwen_completion: Callable) -> dict:
    ensure_inference_allowed(settings)
    return get_provider(settings.provider).complete(image, mime, settings, qwen_completion)


def prompt_version(provider: str, qwen_version: str) -> str:
    if provider == "azure_openai":
        return "azure-poc-" + hashlib.sha256(azure_openai.PROMPT.encode()).hexdigest()[:16]
    return qwen_version
