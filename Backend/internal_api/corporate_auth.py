"""Fail-closed corporate OAuth boundary, pending the official Security Team spec.

No endpoints/scopes/claims or OIDC semantics are inferred. A reviewed server-side
adapter must own single-use, expiring, browser-bound transactions, code exchange,
token/identity/permission verification and durable revocable sessions. Register
its IdentityProvider separately through authorization.register_identity_provider.
Never register an adapter from request data or runtime Back Office settings.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
from typing import Protocol

from fastapi import HTTPException, Request
from starlette.responses import Response


class CorporateFlow(Protocol):
    # Start returns a JSON authorization_url from a validated server-owned profile.
    # Callback sets ONLY an opaque HttpOnly session cookie, never OAuth tokens.
    # A reviewed adapter must redirect callback success only to /back-office.
    async def start(self, request: Request) -> Response: ...
    async def callback(self, request: Request) -> Response: ...
    async def logout(self, request: Request, principal) -> Response: ...


_flow: CorporateFlow | None = None


def register_flow(flow: CorporateFlow | None) -> None:
    """Trusted startup-only seam; no adapter is shipped without the specification."""
    global _flow
    _flow = flow


def require_flow() -> CorporateFlow:
    if _flow is None:
        raise HTTPException(503, detail={"error": "corporate_auth_not_configured"})
    return _flow


def new_state() -> str:
    return secrets.token_urlsafe(32)


def new_pkce() -> tuple[str, str]:
    """RFC 7636 S256 primitives; not a substitute for callback validation."""
    verifier = secrets.token_urlsafe(64)
    return verifier, pkce_challenge(verifier)


def pkce_challenge(verifier: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9._~-]{43,128}", verifier):
        raise ValueError("Invalid PKCE verifier")
    return base64.urlsafe_b64encode(hashlib.sha256(verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")


def valid_state(received: str, expected: str) -> bool:
    # Caller must first atomically consume a server-side browser-bound transaction.
    return (isinstance(received, str) and isinstance(expected, str)
            and bool(re.fullmatch(r"[A-Za-z0-9_-]{43}", expected))
            and bool(re.fullmatch(r"[A-Za-z0-9_-]{43}", received))
            and hmac.compare_digest(received, expected))
