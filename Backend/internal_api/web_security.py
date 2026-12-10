"""Shared same-origin policy for cookie-authenticated administration."""
import logging
import os
from urllib.parse import urlsplit

from fastapi import HTTPException, Request


def public_origin() -> str:
    value = os.environ.get("ECOAICLE_ADMIN_ORIGIN", "http://localhost:3002").rstrip("/")
    parts = urlsplit(value)
    if (parts.scheme not in {"http", "https"} or not parts.netloc or parts.path
            or parts.query or parts.fragment or parts.username or parts.password):
        raise RuntimeError("Invalid ECOAICLE_ADMIN_ORIGIN")
    if parts.scheme == "http" and parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Administrative cookie authentication requires HTTPS except on loopback")
    return value


def check_origin(request: Request) -> None:
    origin = request.headers.get("origin")
    if origin != public_origin():
        # Origin values are untrusted and may contain personal data. Log only
        # the rejection category, not headers, URLs, cookies or request bodies.
        logging.getLogger(__name__).info(
            "admin.origin_check outcome=rejected reason=%s",
            "missing_origin" if origin is None else "origin_mismatch",
        )
        raise HTTPException(403, detail={"error": "invalid_origin"})
