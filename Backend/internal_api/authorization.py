"""Application authorization, independent of local accounts and corporate protocols.

A future Security-Team integration registers an IdentityProvider after verifying
its own session/tokens. No forwarded identity headers or unverified JWT claims
are interpreted here. Protocol/issuer/client/claim mapping remain unconfigured.
"""
from __future__ import annotations

import hashlib
import hmac
from dataclasses import dataclass
from typing import Protocol

from fastapi import HTTPException, Request


@dataclass(frozen=True)
class Principal:
    subject: str
    username: str  # Display label, not a local database foreign key.
    roles: frozenset[str]
    csrf_token: str
    issuer: str

    @property
    def role(self) -> str:
        return "administrator" if "administrator" in self.roles else ""

    @property
    def audit_actor(self) -> str:
        return f"{self.issuer}:{self.subject}"

    @property
    def reviewer_id(self) -> str:
        # Preserve local review IDs; corporate subjects need not fit the legacy
        # review service's 64-character safe-identifier constraint.
        if self.issuer == "local-development":
            return self.username
        return "identity-" + hashlib.sha256(self.audit_actor.encode()).hexdigest()[:40]


class IdentityProvider(Protocol):
    def authenticate(self, request: Request) -> Principal: ...


_registered_provider: IdentityProvider | None = None


def register_identity_provider(provider: IdentityProvider | None) -> None:
    """Startup integration seam, not a remotely configurable authentication switch."""
    global _registered_provider
    _registered_provider = provider


def authenticate(request: Request) -> Principal:
    if _registered_provider is not None:
        return _registered_provider.authenticate(request)
    # Local sessions are an isolated fallback for explicitly enabled development.
    from .admin_auth import identity_provider
    return identity_provider.authenticate(request)


def require_admin(request: Request) -> Principal:
    principal = authenticate(request)
    if "administrator" not in principal.roles:
        raise HTTPException(403, detail={"error": "administrator_required"})
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        from .web_security import check_origin
        check_origin(request)
        if not principal.csrf_token or not hmac.compare_digest(
                request.headers.get("x-csrf-token", ""), principal.csrf_token):
            raise HTTPException(403, detail={"error": "csrf_failed"})
    request.state.admin = principal
    return principal
