"""AppCloudDD Authorization Code + PKCE adapter.

Provider endpoint/parameter contracts follow the attached AppCloudDD OAuth guide.
Provider tokens are transient: the access token is used only for /api/user and is
never returned to the browser or stored. Application sessions remain opaque,
hashed, revocable, and governed by the existing authorization boundary.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Protocol
from fastapi import HTTPException, Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from .database import connect_database
from .web_security import public_origin

AUTHORIZATION_ENDPOINT = "https://accounts.appclouddd.com/oauth/authorize"
TOKEN_ENDPOINT = "https://accounts.appclouddd.com/oauth/token"
USERINFO_ENDPOINT = "https://accounts.appclouddd.com/api/user"
SCOPE = "openid"
PKCE_METHOD = "S256"
CALLBACK_PATH = "/auth/callback"
TRANSACTION_COOKIE = "ecoaicle_oauth_tx"
SESSION_COOKIE = "ecoaicle_session"
TRANSACTION_TTL_SECONDS = 300
MAX_PROVIDER_RESPONSE = 1024 * 1024
STATE_PATTERN = re.compile(r"^[A-Za-z0-9_-]{43}$")
LOGGER = logging.getLogger(__name__)


class RedactAccessQuery(logging.Filter):
    """Uvicorn access args: peer, method, path-with-query, HTTP version, status.

    Strip every query, not just known OAuth parameters. Never parse or retain
    authorization codes/state in diagnostics; preserve the path and HTTP status.
    """
    def __init__(self):
        super().__init__("ecoaicle_redact_access_query")

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) == 5 and isinstance(args[2], str):
            record.args = (*args[:2], args[2].partition("?")[0], *args[3:])
        return True


_access_logger = logging.getLogger("uvicorn.access")
if not any(getattr(f, "name", "") == "ecoaicle_redact_access_query" for f in _access_logger.filters):
    _access_logger.addFilter(RedactAccessQuery())


class CorporateFlow(Protocol):
    async def start(self, request: Request) -> Response: ...
    async def callback(self, request: Request) -> Response: ...
    async def logout(self, request: Request, principal) -> Response: ...


_flow: CorporateFlow | None = None


def register_flow(flow: CorporateFlow | None) -> None:
    global _flow
    _flow = flow


def require_flow() -> CorporateFlow:
    if _flow is None:
        LOGGER.warning("oauth.flow_check registered=false reason_code=flow_not_registered")
        diagnostics, _ = _oauth_configuration_diagnostics(include_flow=True)
        _log_oauth_configuration(diagnostics, stage="sso_initialization")
        raise HTTPException(503, detail={"error": "corporate_auth_not_configured"})
    LOGGER.info("oauth.flow_check registered=true result=pass")
    return _flow


def new_state() -> str:
    return secrets.token_urlsafe(32)


def new_pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(64)
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
        raise ValueError("Invalid PKCE verifier")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def valid_state(received: str, expected: str) -> bool:
    return (isinstance(received, str) and isinstance(expected, str)
            and bool(STATE_PATTERN.fullmatch(expected))
            and bool(STATE_PATTERN.fullmatch(received))
            and hmac.compare_digest(received, expected))


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def cleanup_expired() -> None:
    now = int(time.time())
    connection = connect_database()
    try:
        connection.execute("DELETE FROM corporate_oauth_transactions WHERE expires_at<=?", (now,))
        connection.execute("DELETE FROM corporate_sessions WHERE expires_at<=?", (now,))
        connection.commit()
    finally:
        connection.close()


_CONFIGURATION_REASON_CODES = (
    ("flow_registered", "flow_not_registered"),
    ("client_id_present", "client_id_missing"),
    ("client_id_format_valid", "client_id_invalid"),
    ("application_environment_valid", "environment_invalid"),
    ("admin_origin_valid", "origin_invalid"),
    ("production_https_requirement_satisfied", "production_https_required"),
    ("development_loopback_requirement_satisfied", "development_loopback_required"),
    ("redirect_uri_present", "redirect_uri_missing"),
    ("redirect_uri_matches_expected_callback", "redirect_uri_mismatch"),
)


def _oauth_configuration_diagnostics(*, include_flow: bool = False) -> tuple[dict[str, bool | None], str | None]:
    client_id = os.environ.get("ECOAICLE_CORPORATE_OAUTH_CLIENT_ID", "").strip()
    environment = os.environ.get("ECOAICLE_ENVIRONMENT", "").strip().lower()
    redirect_uri = os.environ.get("ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI", "").strip()
    try:
        origin = public_origin()
        parts = urllib.parse.urlsplit(origin)
        origin_valid = True
    except (RuntimeError, ValueError):
        origin = ""
        parts = urllib.parse.urlsplit("")
        origin_valid = False

    environment_valid = environment in {"development", "production"}
    loopback = parts.hostname in {"localhost", "127.0.0.1", "::1"}
    diagnostics: dict[str, bool | None] = {
        "client_id_present": bool(client_id),
        "client_id_format_valid": (len(client_id) <= 512
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in client_id)) if client_id else None,
        "application_environment_valid": environment_valid,
        "admin_origin_valid": origin_valid,
        "production_https_requirement_satisfied": (
            parts.scheme == "https" if origin_valid and environment == "production" else None
        ),
        "development_loopback_requirement_satisfied": (
            loopback if origin_valid and environment == "development" else None
        ),
        "redirect_uri_present": bool(redirect_uri),
        "redirect_uri_matches_expected_callback": (
            redirect_uri == origin + CALLBACK_PATH if origin_valid and redirect_uri else None
        ),
    }
    if include_flow:
        diagnostics["flow_registered"] = _flow is not None
    reason = next((code for name, code in _CONFIGURATION_REASON_CODES if diagnostics.get(name) is False), None)
    return diagnostics, reason


def _log_oauth_configuration(diagnostics: dict[str, bool | None], *, stage: str) -> None:
    # Only fixed check names, reason codes and booleans are logged. Never log
    # environment values, URLs, client IDs, request headers or exception text.
    reasons = dict(_CONFIGURATION_REASON_CODES)
    for name, result in diagnostics.items():
        outcome = "not_applicable" if result is None else ("pass" if result else "fail")
        if result is False:
            LOGGER.warning("oauth.config_check name=%s result=%s reason_code=%s", name, outcome, reasons[name])
        else:
            LOGGER.info("oauth.config_check name=%s result=%s", name, outcome)
    passed = sum(result is True for result in diagnostics.values())
    failed = sum(result is False for result in diagnostics.values())
    LOGGER.info("oauth.configuration_summary stage=%s result=%s checks_passed=%s checks_failed=%s",
                stage, "rejected" if failed else "accepted", passed, failed)


def log_startup_configuration() -> None:
    """Emit safe OAuth readiness diagnostics without exposing configuration values."""
    diagnostics, reason = _oauth_configuration_diagnostics(include_flow=True)
    _log_oauth_configuration(diagnostics, stage="startup")
    if reason:
        LOGGER.warning("oauth.configuration_rejected reason_code=%s", reason)


def _oauth_profile() -> tuple[str, str]:
    client_id = os.environ.get("ECOAICLE_CORPORATE_OAUTH_CLIENT_ID", "").strip()
    redirect_uri = os.environ.get("ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI", "").strip()
    diagnostics, reason = _oauth_configuration_diagnostics()
    _log_oauth_configuration(diagnostics, stage="profile")
    if reason:
        LOGGER.warning("oauth.configuration_rejected reason_code=%s", reason)
        raise HTTPException(503, detail={"error": "corporate_auth_not_configured"})
    # Both values are server-owned environment settings, never request/forwarded
    # headers. Require the exact same-origin callback and HTTPS in production;
    # localhost development must not silently become a public insecure profile.
    return client_id, redirect_uri


def _provider_request(url: str, *, method: str, data: bytes | None = None,
                      headers: dict[str, str] | None = None) -> dict:
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, response_headers, newurl):
            return None

    request = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    opener = urllib.request.build_opener(NoRedirect())
    try:
        with opener.open(request, timeout=10) as response:
            if response.status != 200:
                raise ValueError("provider_rejected_request")
            raw = response.read(MAX_PROVIDER_RESPONSE + 1)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError):
        raise ValueError("provider_unavailable") from None
    if len(raw) > MAX_PROVIDER_RESPONSE:
        raise ValueError("provider_response_too_large")
    try:
        payload = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ValueError("provider_invalid_response") from None
    if not isinstance(payload, dict):
        raise ValueError("provider_invalid_response")
    return payload


def _exchange_code(code: str, client_id: str, redirect_uri: str, verifier: str) -> dict:
    body = urllib.parse.urlencode({
        "grant_type": "authorization_code",
        "code": code,
        "client_id": client_id,
        "code_verifier": verifier,
        "redirect_uri": redirect_uri,
    }).encode("ascii")
    return _provider_request(
        TOKEN_ENDPOINT, method="POST", data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
    )


def _get_user_profile(access_token: str) -> dict:
    return _provider_request(
        USERINFO_ENDPOINT, method="GET",
        headers={"Authorization": f"Bearer {access_token}", "Accept": "application/json",
                 "Content-Type": "application/json"},
    )


def _consume_transaction(state: str, binding: str) -> tuple[str, str] | None:
    if not STATE_PATTERN.fullmatch(state) or not STATE_PATTERN.fullmatch(binding):
        return None
    connection = connect_database()
    try:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT state_hash, binding_hash, code_verifier, redirect_uri, expires_at "
            "FROM corporate_oauth_transactions WHERE state_hash=?",
            (_digest(state),),
        ).fetchone()
        if (not row or row["expires_at"] <= int(time.time())
                or not hmac.compare_digest(row["binding_hash"], _digest(binding))):
            if row and row["expires_at"] <= int(time.time()):
                connection.execute("DELETE FROM corporate_oauth_transactions WHERE state_hash=?", (_digest(state),))
            connection.commit()
            return None
        connection.execute("DELETE FROM corporate_oauth_transactions WHERE state_hash=?", (_digest(state),))
        connection.commit()
        return row["code_verifier"], row["redirect_uri"]
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def _create_session(subject: str, username: str) -> tuple[str, str, int]:
    # All authenticated corporate identities receive Back Office access. This
    # internal permission preserves the shared session/API contract; it is not
    # derived from, or conditional on, any provider role claim.
    from .admin_auth import SESSION_SECONDS

    token = secrets.token_urlsafe(32)
    csrf = secrets.token_urlsafe(32)
    expires_at = int(time.time()) + SESSION_SECONDS
    connection = connect_database()
    try:
        connection.execute(
            "INSERT INTO corporate_sessions(token_hash, subject, username, roles_json, csrf_token, expires_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (_digest(token), subject, username, '["administrator"]', csrf, expires_at),
        )
        connection.commit()
    finally:
        connection.close()
    return token, csrf, SESSION_SECONDS


def _cookie_secure() -> bool:
    return os.environ.get("ECOAICLE_ENVIRONMENT", "").strip().lower() == "production"


def _clear_transaction_cookie(response: Response) -> None:
    response.delete_cookie(TRANSACTION_COOKIE, path=CALLBACK_PATH, httponly=True,
                           secure=_cookie_secure(), samesite="lax")


def _callback_failure(reason: str = "signin_failed") -> RedirectResponse:
    # Reason is an internal constant, never a provider error or request value.
    LOGGER.info("oauth.callback outcome=%s", reason)
    # Do not echo provider errors, authorization codes, state, or token data.
    response = RedirectResponse(f"/login?error={reason}", status_code=303, headers={
        "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
    })
    _clear_transaction_cookie(response)
    return response


class AppCloudDDOAuthFlow:
    async def start(self, request: Request) -> Response:
        client_id, redirect_uri = _oauth_profile()
        binding = new_state()
        state = new_state()
        verifier, challenge = new_pkce()
        expires_at = int(time.time()) + TRANSACTION_TTL_SECONDS
        try:
            cleanup_expired()
        except sqlite3.Error:
            raise HTTPException(503, detail={"error": "corporate_auth_unavailable"}) from None
        connection = connect_database()
        try:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                "INSERT INTO corporate_oauth_transactions(state_hash,binding_hash,code_verifier,redirect_uri,expires_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (_digest(state), _digest(binding), verifier, redirect_uri, expires_at),
            )
            connection.commit()
        except Exception:
            connection.rollback()
            raise HTTPException(503, detail={"error": "corporate_auth_unavailable"}) from None
        finally:
            connection.close()

        query = urllib.parse.urlencode({
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "scope": SCOPE,
            "state": state,
            "code_challenge": challenge,
            "code_challenge_method": PKCE_METHOD,
        })
        LOGGER.info("oauth.start outcome=success")
        response = JSONResponse({"authorization_url": f"{AUTHORIZATION_ENDPOINT}?{query}"}, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        })
        response.set_cookie(TRANSACTION_COOKIE, binding, max_age=TRANSACTION_TTL_SECONDS,
                            httponly=True, secure=_cookie_secure(), samesite="lax",
                            path=CALLBACK_PATH)
        return response

    async def callback(self, request: Request) -> Response:
        states = request.query_params.getlist("state")
        codes = request.query_params.getlist("code")
        errors = request.query_params.getlist("error")
        if len(states) != 1 or len(codes) > 1 or len(errors) > 1:
            return _callback_failure()
        state = states[0]
        binding = request.cookies.get(TRANSACTION_COOKIE, "")
        try:
            transaction = _consume_transaction(state, binding)
        except sqlite3.Error:
            return _callback_failure("signin_unavailable")
        if transaction is None:
            return _callback_failure("invalid_state")
        verifier, redirect_uri = transaction
        if (errors or len(codes) != 1 or not codes[0] or len(codes[0]) > 4096
                or any(ord(ch) < 32 or ord(ch) == 127 for ch in codes[0])):
            return _callback_failure()

        try:
            client_id, configured_redirect_uri = _oauth_profile()
        except HTTPException:
            return _callback_failure("signin_unavailable")
        if redirect_uri != configured_redirect_uri:
            return _callback_failure("invalid_state")
        stage = "token_exchange"
        try:
            token_response = await asyncio.to_thread(
                _exchange_code, codes[0], client_id, redirect_uri, verifier,
            )
            access_token = token_response.get("access_token")
            token_type = token_response.get("token_type")
            if (not isinstance(access_token, str) or not access_token or len(access_token) > 16384
                    or any(ord(ch) < 32 or ord(ch) == 127 for ch in access_token)
                    or not isinstance(token_type, str) or token_type.lower() != "bearer"):
                LOGGER.info("oauth.callback stage=token_exchange outcome=invalid_token_response")
                return _callback_failure()
            LOGGER.info("oauth.callback stage=token_exchange outcome=success")
            stage = "userinfo"
            # /api/user is the documented bearer-authenticated identity/validation endpoint.
            # The provider access/refresh tokens are not persisted or returned to the browser.
            profile = await asyncio.to_thread(_get_user_profile, access_token)
        except (ValueError, OSError, RuntimeError):
            # Exception text may contain provider responses/URLs; never log it.
            LOGGER.info("oauth.callback stage=%s outcome=unavailable", stage)
            return _callback_failure("signin_unavailable")

        subject_value = profile.get("id")
        username_value = profile.get("username") or profile.get("name")
        subject = str(subject_value) if isinstance(subject_value, (str, int)) and not isinstance(subject_value, bool) else ""
        username = username_value.strip() if isinstance(username_value, str) else ""
        identity_valid = bool(subject and username) and (
            len(subject) <= 512 and len(username) <= 256
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in subject + username)
        )
        # Record only identity validation results, never provider claim values.
        LOGGER.info(
            "oauth.callback stage=userinfo outcome=success identity_valid=%s",
            identity_valid,
        )
        if not identity_valid:
            return _callback_failure("unauthorized")

        try:
            session_token, _, lifetime = _create_session(subject, username)
        except (sqlite3.Error, OSError, ValueError):
            return _callback_failure("signin_unavailable")
        LOGGER.info("oauth.callback outcome=authenticated")
        response = RedirectResponse("/back-office", status_code=303, headers={
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
        })
        _clear_transaction_cookie(response)
        response.set_cookie(SESSION_COOKIE, session_token, max_age=lifetime,
                            httponly=True, secure=_cookie_secure(), samesite="lax", path="/")
        return response

    async def logout(self, request: Request, principal) -> Response:
        raw = request.cookies.get(SESSION_COOKIE, "")
        connection = connect_database()
        try:
            connection.execute("DELETE FROM corporate_sessions WHERE token_hash=?", (_digest(raw),))
            connection.commit()
        finally:
            connection.close()
        response = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        response.delete_cookie(SESSION_COOKIE, path="/", httponly=True,
                               secure=_cookie_secure(), samesite="lax")
        return response


class CorporateIdentityProvider:
    """Resolve only server-created corporate sessions; dev local auth remains gated."""
    def authenticate(self, request: Request):
        from .admin_auth import enabled as local_auth_enabled, identity_provider as local_identity_provider
        from .authorization import Principal

        raw = request.cookies.get(SESSION_COOKIE, "")
        if STATE_PATTERN.fullmatch(raw):
            connection = connect_database()
            try:
                row = connection.execute(
                    "SELECT subject,username,roles_json,csrf_token FROM corporate_sessions "
                    "WHERE token_hash=? AND expires_at>?",
                    (_digest(raw), int(time.time())),
                ).fetchone()
            finally:
                connection.close()
            if row:
                try:
                    roles = frozenset(json.loads(row["roles_json"]))
                except (TypeError, json.JSONDecodeError):
                    raise HTTPException(401, detail={"error": "authentication_required"}) from None
                return Principal(row["subject"], row["username"], roles,
                                 row["csrf_token"], "appclouddd")
        if local_auth_enabled():
            return local_identity_provider.authenticate(request)
        raise HTTPException(401, detail={"error": "authentication_required"})
