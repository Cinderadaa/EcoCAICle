"""Versioned non-secret settings for internal Qwen/LiteLLM and gated Azure OpenAI.
Endpoints, credential resolution and approval gates remain server-owned. Native
Ollama is retained only behind a development compatibility opt-in.
"""
from __future__ import annotations

import json
import os
import urllib.request
from contextvars import ContextVar
from dataclasses import asdict, dataclass

from fastapi import HTTPException

from .database import connect_database
from .provider_policy import azure_models, azure_status, legacy_ollama_enabled, ProviderBlocked
from .server_credentials import resolve_secret


@dataclass(frozen=True)
class AISettings:
    version: int
    provider: str
    model: str
    timeout_seconds: int


request_settings: ContextVar[AISettings | None] = ContextVar("ai_settings", default=None)


def approved_models() -> dict[str, list[str]]:
    raw = os.environ.get("ECOAICLE_AI_MODELS")
    if raw:
        try:
            models = json.loads(raw)
        except ValueError as exc:
            raise ValueError("ECOAICLE_AI_MODELS must be a JSON object") from exc
    else:
        models = {os.environ.get("QWEN_PROVIDER", "litellm").strip().lower():
                  [os.environ.get("QWEN_MODEL", "qwen3.8:27b").strip() or "qwen3.8:27b"]}
    if not isinstance(models, dict) or not models or set(models) - {"litellm", "ollama_native"}:
        raise ValueError("Only existing internal Qwen transports may be enabled")
    for names in models.values():
        if (not isinstance(names, list) or not names or len(names) > 50
                or any(not isinstance(n, str) or not n.strip() or len(n) > 150
                       or not n.rsplit("/", 1)[-1].lower().startswith("qwen")
                       or any(ord(c) < 32 for c in n) for n in names)):
            raise ValueError("MVP model catalog accepts Qwen identifiers only; external OpenAI remains disabled")
    if not legacy_ollama_enabled():
        models.pop("ollama_native", None)
    deployments = azure_models()
    if deployments:
        models["azure_openai"] = deployments
    return models


def provider_catalog() -> dict:
    models = approved_models()
    azure = azure_status()
    providers = [
        {"id": "litellm", "label": "Qwen — internal LiteLLM", "models": models.get("litellm", []),
         "enabled": bool(models.get("litellm")), "selectable": bool(models.get("litellm")),
         "status": "available" if models.get("litellm") else "not_configured",
         "reason": "Approved internal model catalog." if models.get("litellm") else "No internal model is configured."},
        {"id": "azure_openai", "label": "Azure OpenAI", "models": azure_models(),
         "enabled": azure["enabled"], "selectable": True, "status": azure["status"],
         "reason_code": azure["reason_code"], "reason": azure["reason"]},
    ]
    if legacy_ollama_enabled() and models.get("ollama_native"):
        providers.append({"id": "ollama_native", "label": "Ollama (legacy development only)",
                          "models": models["ollama_native"], "enabled": True, "legacy": True})
    return {"providers": providers, "external_openai": azure}


def validate(provider: str, model: str, timeout_seconds: int) -> None:
    if provider not in approved_models() or model not in approved_models()[provider]:
        raise HTTPException(422, detail={"error": "provider_or_model_not_approved"})
    if type(timeout_seconds) is not int or not 5 <= timeout_seconds <= 180:
        raise HTTPException(422, detail={"error": "timeout_must_be_5_to_180_seconds"})


def current() -> AISettings:
    connection = connect_database()
    try:
        row = connection.execute("SELECT * FROM ai_configuration ORDER BY version DESC LIMIT 1").fetchone()
        if not row:
            raise RuntimeError("Runtime AI configuration is not initialized")
        settings = AISettings(row["version"], row["provider"], row["model"], row["timeout_seconds"])
        # Keep a previously saved development-only Ollama revision readable so
        # administrators can switch back to an MVP provider without editing SQL.
        # The runtime router still refuses to execute disabled legacy transport.
        if settings.provider == "ollama_native" and not legacy_ollama_enabled():
            if not 5 <= settings.timeout_seconds <= 180:
                raise RuntimeError("Invalid persisted timeout")
            return settings
        validate(settings.provider, settings.model, settings.timeout_seconds)
        return settings
    finally:
        connection.close()


def initialize() -> None:
    provider = os.environ.get("ECOAICLE_AI_DEFAULT_PROVIDER", os.environ.get("QWEN_PROVIDER", "litellm")).strip().lower()
    model = os.environ.get("ECOAICLE_AI_DEFAULT_MODEL", os.environ.get("QWEN_MODEL", "qwen3.8:27b")).strip() or "qwen3.8:27b"
    raw_timeout = os.environ.get("QWEN_TIMEOUT_SECONDS", "60")
    try:
        timeout = int(raw_timeout)
    except ValueError as exc:
        raise ValueError("QWEN_TIMEOUT_SECONDS must be an integer from 5 to 180") from exc
    if not 5 <= timeout <= 180:
        raise ValueError("QWEN_TIMEOUT_SECONDS must be an integer from 5 to 180")
    connection = connect_database()
    try:
        connection.execute("BEGIN IMMEDIATE")
        if not connection.execute("SELECT 1 FROM ai_configuration LIMIT 1").fetchone():
            validate(provider, model, timeout)
            connection.execute("INSERT INTO ai_configuration(version,provider,model,timeout_seconds,actor) VALUES (1,?,?,?,'bootstrap')",
                               (provider, model, timeout))
            connection.execute("INSERT INTO configuration_audit(version,actor,action,detail_json) VALUES (1,'bootstrap','seed',?)",
                               (json.dumps(dict(provider=provider, model=model, timeout_seconds=timeout)),))
        connection.commit()
    finally:
        connection.close()
    current()  # Fail closed if an operator removed the persisted selection from the catalog.


def save(provider: str, model: str, timeout_seconds: int, expected_version: int, actor: str, actor_display: str | None = None) -> AISettings:
    validate(provider, model, timeout_seconds)
    from .provider_router import ensure_inference_allowed
    ensure_inference_allowed(AISettings(expected_version, provider, model, timeout_seconds))
    connection = connect_database()
    try:
        connection.execute("BEGIN IMMEDIATE")
        previous = connection.execute("SELECT * FROM ai_configuration ORDER BY version DESC LIMIT 1").fetchone()
        if not previous or previous["version"] != expected_version:
            raise HTTPException(409, detail={"error": "configuration_version_conflict"})
        settings = AISettings(expected_version + 1, provider, model, timeout_seconds)
        connection.execute("INSERT INTO ai_configuration(version,provider,model,timeout_seconds,actor) VALUES (?,?,?,?,?)",
                           (*asdict(settings).values(), actor))
        detail = {"previous": {k: previous[k] for k in ("version", "provider", "model", "timeout_seconds")}, "new": asdict(settings)}
        if actor_display: detail["actor_display"] = str(actor_display)[:200]
        connection.execute("INSERT INTO configuration_audit(version,actor,action,detail_json) VALUES (?,?,'update',?)",
                           (settings.version, actor, json.dumps(detail)))
        connection.commit()
        return settings
    finally:
        connection.close()


def history(limit: int, offset: int) -> dict:
    connection = connect_database()
    try:
        rows = connection.execute("SELECT id,version,actor,action,detail_json,resource_type,resource_id,created_at FROM configuration_audit WHERE resource_type='ai_configuration' ORDER BY id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        from .back_office_config import _safe_audit_detail
        items=[]
        for row in rows:
            item=dict(row); item["details"]=_safe_audit_detail(item.pop("detail_json")); items.append(item)
        return {"items": items, "limit": limit, "offset": offset}
    finally:
        connection.close()


def test_connection(provider: str, model: str, timeout_seconds: int, actor: str, ssl_context=None, actor_display: str | None = None) -> dict:
    """Explicit operator action only: metadata GET, never inference/image transmission."""
    validate(provider, model, timeout_seconds)
    if provider == "azure_openai":
        from .provider_router import azure_client
        try:
            client = azure_client(AISettings(0, provider, model, timeout_seconds), health_check=True)
            ok = client.check_connection()
        except ProviderBlocked as exc:
            _audit_connection(provider, model, actor, False, exc.code, actor_display)
            raise
        except Exception:
            ok = False
        _audit_connection(provider, model, actor, ok, actor_display=actor_display)
        return {"ok": ok, "provider": provider, "model": model,
                "message": "Synthetic text-only Azure deployment check succeeded; no image sent." if ok
                else "Azure text-only connection could not be verified; no image sent."}
    if provider == "litellm":
        from urllib.parse import urlsplit, urlunsplit
        parts = urlsplit(os.environ.get("QWEN_API_URL", "https://genai-local.boonrawd.co.th/litellm/v1"))
        path = parts.path.rstrip("/").removesuffix("/chat/completions") + "/models"
        url = urlunsplit((parts.scheme, parts.netloc, path, "", ""))
        headers = {"Accept": "application/json"}
        key = resolve_secret("QWEN_API_KEY")
        if key:
            headers["Authorization"] = f"Bearer {key}"
    else:
        url = os.environ.get("OLLAMA_BASE_URL", "http://127.0.0.1:11434").rstrip("/") + "/api/tags"
        headers = {"Accept": "application/json"}
    ok = False
    try:
        # No redirect: never forward a credential to a redirected host.
        class NoRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None
        handlers = [NoRedirect()]
        if ssl_context:
            handlers.append(urllib.request.HTTPSHandler(context=ssl_context))
        opener = urllib.request.build_opener(*handlers)
        with opener.open(urllib.request.Request(url, headers=headers), timeout=min(timeout_seconds, 10)) as response:
            raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise ValueError("Metadata response too large")
            payload = json.loads(raw)
        entries = payload.get("data", []) if provider == "litellm" else payload.get("models", [])
        ok = any(isinstance(item, dict) and (item.get("id") if provider == "litellm" else item.get("name")) == model for item in entries)
    except Exception:
        # Never expose URL, credentials, response bodies or raw transport errors.
        ok = False
    _audit_connection(provider, model, actor, ok, actor_display=actor_display)
    return {"ok": ok, "provider": provider, "model": model,
            "message": "Approved model is listed by the provider." if ok else "Connection/model availability could not be verified. No inference was performed."}


def _audit_connection(provider: str, model: str, actor: str, ok: bool, blocked_reason: str | None = None, actor_display: str | None = None) -> None:
    detail = dict(provider=provider, model=model, ok=ok)
    if actor_display: detail["actor_display"] = str(actor_display)[:200]
    if blocked_reason:
        detail["blocked_reason"] = blocked_reason
    connection = connect_database()
    try:
        row = connection.execute("SELECT max(version) FROM ai_configuration").fetchone()
        connection.execute("INSERT INTO configuration_audit(version,actor,action,detail_json) VALUES (?,?,'connection_test',?)",
                           (row[0], actor, json.dumps(detail)))
    finally:
        connection.close()
