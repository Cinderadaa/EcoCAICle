"""HTTP boundary for the development Back Office. Backend authorization is mandatory."""
from __future__ import annotations

import asyncio
import json
import sqlite3
from dataclasses import asdict

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, StrictInt, StrictStr, ValidationError

from . import authorization as auth
from . import admin_auth as local_auth
from . import ai_configuration as config
from .provider_policy import ProviderBlocked
from . import corporate_auth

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
        if len(data) > 8192:
            raise HTTPException(413, detail={"error": "request_too_large"})
    try:
        return model(**json.loads(data))
    except (ValueError, TypeError, ValidationError):
        # Do not echo passwords, keys or arbitrary submitted fields in errors.
        raise HTTPException(422, detail={"error": "invalid_request"})


@router.post("/auth/sso-start")
async def sso_start(request: Request):
    local_auth.check_origin(request)
    return await corporate_auth.require_flow().start(request)


@router.get("/auth/sso-callback")
async def sso_callback(request: Request):
    # No local-login fallback and no unverified code/token/identity handling.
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
                              payload.expected_version, identity.audit_actor))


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
                                   payload.timeout_seconds, identity.audit_actor, context)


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
