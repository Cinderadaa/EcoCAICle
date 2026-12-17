"""HTTP boundary for the development Back Office. Backend authorization is mandatory."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from typing import Optional
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictBool, StrictInt, StrictStr, ValidationError

from . import authorization as auth
from . import admin_auth as local_auth
from . import ai_configuration as config
from .provider_policy import ProviderBlocked
from . import corporate_auth
from . import back_office_config as mapping_config_api
from . import kiosk_configuration as kiosk

router = APIRouter()


class StrictPayload(BaseModel):
    class Config:
        extra = "forbid"


class LoginPayload(StrictPayload):
    username: StrictStr = Field(min_length=1, max_length=64)
    password: StrictStr = Field(min_length=1, max_length=512)


class SettingsPayload(StrictPayload):
    provider: StrictStr = Field(max_length=32)
    model: StrictStr = Field(max_length=150)
    timeout_seconds: StrictInt


class SavePayload(SettingsPayload):
    expected_version: StrictInt = Field(ge=1)


async def parse_body(request: Request, model):
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > 1_048_576:
            raise HTTPException(413, detail={"error": "request_too_large"})
    try:
        return model(**json.loads(data))
    except (ValueError, TypeError, ValidationError):
        # Do not echo passwords, keys or arbitrary submitted fields in errors.
        raise HTTPException(422, detail={"error": "invalid_request"})


class RulebookPreviewPayload(StrictPayload):
    rows: Optional[list] = None
    filename: Optional[StrictStr] = Field(default=None, max_length=128)
    content_base64: Optional[StrictStr] = None


class ConfigPayload(StrictPayload):
    config: dict


class PublicationConfirmation(StrictPayload):
    confirmed: StrictBool
    content_hash: StrictStr = Field(min_length=64, max_length=64)
    expected_previous_version: Optional[StrictStr] = Field(...)


class MappingPublicationPayload(PublicationConfirmation):
    config: dict


class KioskDraftPayload(StrictPayload):
    mapping_version: StrictStr
    ai_configuration_version: StrictInt = Field(ge=1)
    expected_revision: StrictInt = Field(ge=0)


class KioskActivationPayload(StrictPayload):
    confirmed: StrictBool
    content_hash: StrictStr = Field(min_length=64, max_length=64)
    expected_revision: StrictInt = Field(ge=0)


class KioskPublicationPayload(KioskActivationPayload):
    expected_draft_revision: StrictInt = Field(ge=1)


class SimulationPayload(StrictPayload):
    config: dict
    attributes: Optional[dict] = None


class LocationPayload(StrictPayload):
    id: Optional[StrictStr] = None
    name: StrictStr
    timezone: StrictStr = "UTC"
    description: StrictStr = ""
    active: bool = True


class BinPayload(StrictPayload):
    id: Optional[StrictStr] = None
    bin_number: StrictStr
    name: StrictStr
    waste_stream: object = Field(default_factory=list)
    active: bool = True
    display_order: StrictInt = 0
    color: StrictStr = "#64748b"
    instructions: StrictStr = ""


@router.get("/admin/mapping-schema")
async def mapping_schema(request: Request):
    auth.require_admin(request)
    from .mapping_config import SUPPORTED_WASTE_CATEGORIES, SUPPORTED_MATERIAL_SUBTYPES, SUPPORTED_VISIBLE_CONDITIONS, SUPPORTED_FALLBACK_STATUSES
    return {"waste_categories": sorted(SUPPORTED_WASTE_CATEGORIES), "material_subtypes": sorted(SUPPORTED_MATERIAL_SUBTYPES),
            "visible_conditions": sorted(SUPPORTED_VISIBLE_CONDITIONS), "medicine_remaining": ["present", "empty", "unknown"],
            "fallback_statuses": sorted(SUPPORTED_FALLBACK_STATUSES), "condition_fields": ["waste_categories", "material_subtypes", "visible_conditions", "medicine_remaining_values", "has_food_scraps", "has_liquid", "minimum_confidence", "eligible_object_names_th"]}


@router.get("/admin/audit-logs")
async def audit_logs(request: Request, limit: int = Query(100, ge=1, le=500), offset: int = Query(0, ge=0)):
    auth.require_admin(request)
    return mapping_config_api.audit_history(limit, offset)


@router.get("/admin/locations")
async def get_locations(request: Request):
    auth.require_admin(request)
    return {"items": mapping_config_api.list_locations()}


@router.post("/admin/locations")
async def create_location(request: Request):
    identity = auth.require_admin(request)
    payload = await parse_body(request, LocationPayload)
    return mapping_config_api.save_location(payload.model_dump(exclude_unset=True), identity.audit_actor, actor_display=identity.username)


@router.delete("/admin/locations/{location_id}")
async def deactivate_location(request: Request, location_id: str):
    identity = auth.require_admin(request)
    return mapping_config_api.deactivate_location(location_id, identity.audit_actor, identity.username)


@router.get("/admin/locations/{location_id}")
async def get_location(request: Request, location_id: str):
    auth.require_admin(request)
    return mapping_config_api.get_location(location_id)


@router.put("/admin/locations/{location_id}")
async def update_location(request: Request, location_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, LocationPayload)
    return mapping_config_api.save_location(payload.model_dump(exclude_unset=True), identity.audit_actor, location_id, identity.username)


@router.post("/admin/locations/{location_id}/bins")
async def create_bin(request: Request, location_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, BinPayload)
    return mapping_config_api.save_bin(location_id, payload.model_dump(exclude_unset=True), identity.audit_actor, actor_display=identity.username)


@router.put("/admin/locations/{location_id}/bins/{bin_id}")
async def update_bin(request: Request, location_id: str, bin_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, BinPayload)
    return mapping_config_api.save_bin(location_id, payload.model_dump(exclude_unset=True), identity.audit_actor, bin_id, identity.username)


@router.delete("/admin/locations/{location_id}/bins/{bin_id}")
async def deactivate_bin(request: Request, location_id: str, bin_id: str):
    identity = auth.require_admin(request)
    return mapping_config_api.deactivate_bin(location_id, bin_id, identity.audit_actor, identity.username)


@router.post("/admin/locations/{location_id}/rulebook/preview")
async def preview_rulebook(request: Request, location_id: str):
    auth.require_admin(request)
    from .rulebook_creation import preview
    payload = await parse_body(request, RulebookPreviewPayload)
    return preview(location_id, payload.model_dump(exclude_none=True))


@router.put("/admin/locations/{location_id}/draft")
async def save_mapping_draft(request: Request, location_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, ConfigPayload)
    return mapping_config_api.save_draft(location_id, payload.config, identity.audit_actor, identity.username)


@router.post("/admin/locations/{location_id}/validate")
async def validate_mapping(request: Request, location_id: str):
    auth.require_admin(request)
    payload = await parse_body(request, ConfigPayload)
    return mapping_config_api.validate_draft(location_id, payload.config)


@router.post("/admin/locations/{location_id}/simulate")
async def simulate_mapping(request: Request, location_id: str):
    auth.require_admin(request)
    payload = await parse_body(request, SimulationPayload)
    return mapping_config_api.validate_draft(location_id, payload.config, simulate=payload.attributes or {})


@router.post("/admin/locations/{location_id}/publish")
async def publish_mapping(request: Request, location_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, MappingPublicationPayload)
    return mapping_config_api.publish(location_id, payload.config, identity.audit_actor, identity.username,
                                      confirmed=payload.confirmed, expected_previous_version=payload.expected_previous_version,
                                      content_hash=payload.content_hash)


@router.get("/admin/locations/{location_id}/versions")
async def mapping_versions(request: Request, location_id: str):
    auth.require_admin(request)
    return {"items": mapping_config_api.history(location_id)}


@router.post("/admin/locations/{location_id}/versions/{version}/rollback")
async def rollback_mapping(request: Request, location_id: str, version: str):
    identity = auth.require_admin(request)
    versions = mapping_config_api.history(location_id)
    chosen = next((v for v in versions if v["version"] == version and v["config_json"]), None)
    if not chosen:
        raise HTTPException(404, detail={"error": "mapping_version_not_found"})
    confirmation = await parse_body(request, PublicationConfirmation)
    config = json.loads(chosen["config_json"])
    kiosk._confirmed(confirmation.confirmed, confirmation.content_hash, kiosk.content_hash(config))
    config["mapping_version"] = f"{version}-rollback-{time.time_ns()}"
    config["mapping_rulebook"]["version"] = config["mapping_version"]
    return mapping_config_api.publish(location_id, config, identity.audit_actor, identity.username,
                                      confirmed=True, expected_previous_version=confirmation.expected_previous_version,
                                      content_hash=kiosk.content_hash(config))


# Existing administrator role is global. No location ACL is inferred from a
# browser location ID; these administrative resources are explicitly scoped in SQL.
@router.get("/admin/locations/{location_id}/kiosk")
async def kiosk_settings(request: Request, location_id: str):
    auth.require_admin(request)
    return kiosk.get(location_id)


@router.put("/admin/locations/{location_id}/kiosk/draft")
async def kiosk_draft(request: Request, location_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, KioskDraftPayload)
    return kiosk.save_draft(location_id, payload.mapping_version, payload.ai_configuration_version,
                           payload.expected_revision, identity.audit_actor)


@router.post("/admin/locations/{location_id}/kiosk/validate")
async def kiosk_validate(request: Request, location_id: str):
    auth.require_admin(request)
    return kiosk.validate_draft(location_id)


@router.post("/admin/locations/{location_id}/kiosk/publish")
async def kiosk_publish(request: Request, location_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, KioskPublicationPayload)
    return kiosk.publish(location_id, payload.expected_draft_revision, payload.expected_revision,
                         payload.content_hash, payload.confirmed, identity.audit_actor)


@router.get("/admin/locations/{location_id}/kiosk/versions")
async def kiosk_versions(request: Request, location_id: str):
    auth.require_admin(request)
    return {"items": kiosk.versions(location_id)}


@router.post("/admin/locations/{location_id}/kiosk/versions/{version_id}/rollback")
async def kiosk_rollback(request: Request, location_id: str, version_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, KioskActivationPayload)
    return kiosk.transition(location_id, version_id, payload.expected_revision, payload.content_hash,
                            payload.confirmed, identity.audit_actor)


@router.post("/admin/locations/{location_id}/kiosk/versions/{version_id}/deactivate")
async def kiosk_deactivate(request: Request, location_id: str, version_id: str):
    identity = auth.require_admin(request)
    payload = await parse_body(request, KioskActivationPayload)
    return kiosk.transition(location_id, version_id, payload.expected_revision, payload.content_hash,
                            payload.confirmed, identity.audit_actor, "deactivate")


@router.post("/auth/sso-start")
async def sso_start(request: Request):
    local_auth.check_origin(request)
    return await corporate_auth.require_flow().start(request)


@router.get("/auth/callback")
@router.get("/auth/sso-callback")  # Legacy internal alias; public browser URI is /auth/callback.
async def sso_callback(request: Request):
    return await corporate_auth.require_flow().callback(request)


@router.post("/auth/login")
async def login(request: Request):
    local_auth.check_origin(request)
    payload = await parse_body(request, LoginPayload)
    token, identity = await asyncio.to_thread(local_auth.login, request, payload.username, payload.password)
    response = JSONResponse({"username": identity.username, "role": identity.role, "csrf_token": identity.csrf_token})
    response.set_cookie(local_auth.COOKIE_NAME, token, max_age=local_auth.SESSION_SECONDS, **local_auth.cookie_options())
    return response


@router.get("/auth/me")
async def me(request: Request):
    identity = auth.require_admin(request)
    return {"username": identity.username, "role": identity.role, "csrf_token": identity.csrf_token,
            "subject": identity.subject, "issuer": identity.issuer}


@router.post("/auth/logout")
async def logout(request: Request):
    identity = auth.require_admin(request)
    if identity.issuer != "local-development":
        return await corporate_auth.require_flow().logout(request, identity)
    local_auth.logout(request)
    response = JSONResponse({"ok": True})
    response.delete_cookie(local_auth.COOKIE_NAME, **local_auth.cookie_options())
    return response


@router.get("/admin/ai/providers")
async def providers(request: Request):
    auth.require_admin(request)
    return config.provider_catalog()


@router.get("/admin/ai/configuration")
async def configuration(request: Request):
    auth.require_admin(request)
    return asdict(config.current())


@router.put("/admin/ai/configuration")
async def save(request: Request):
    identity = auth.require_admin(request)
    payload = await parse_body(request, SavePayload)
    return asdict(config.save(payload.provider, payload.model, payload.timeout_seconds,
                              payload.expected_version, identity.audit_actor, identity.username))


@router.get("/admin/ai/configuration/history")
async def history(request: Request, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    auth.require_admin(request)
    return config.history(limit, offset)


@router.post("/admin/ai/test-connection")
async def connection_test(request: Request):
    identity = auth.require_admin(request)
    payload = await parse_body(request, SettingsPayload)
    import ssl
    import os
    context = ssl.create_default_context(cafile=os.environ.get("QWEN_CA_BUNDLE") or None)
    return await asyncio.to_thread(config.test_connection, payload.provider, payload.model,
                                   payload.timeout_seconds, identity.audit_actor, context, identity.username)


def install(app) -> None:
    app.include_router(router)

    @app.middleware("http")
    async def protect_admin_resources(request: Request, call_next):
        path = request.url.path
        protected = any(path == p or path.startswith(p + "/") for p in ("/admin", "/review", "/scan-history"))
        auth_path = path.startswith("/auth/")
        if not (protected or auth_path):
            return await call_next(request)
        try:
            if protected:
                auth.require_admin(request)
            response = await call_next(request)
        except HTTPException as exc:
            response = JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=exc.headers)
        except ProviderBlocked as exc:
            response = JSONResponse({"detail": {"error": exc.code}}, status_code=exc.status_code)
        except (sqlite3.Error, OSError, RuntimeError, ValueError):
            response = JSONResponse({"detail": {"error": "administration_unavailable"}}, status_code=503)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response
