"""Development-only local identity adapter. Replace this boundary for corporate SSO.

Passwords use OpenSSL scrypt via Python's hashlib (N=2**17,r=8,p=1).
Only hashes of 256-bit session bearer tokens are persisted.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import hmac
import os
import re
import secrets
import sqlite3
import time
import threading

from fastapi import HTTPException, Request

from .database import connect_database, initialize_database
from .authorization import Principal, require_admin  # Backward-compatible import only.
from .web_security import check_origin, public_origin

COOKIE_NAME = "ecoaicle_session"
SESSION_SECONDS = 8 * 60 * 60
LOGIN_WINDOW = 15 * 60
LOGIN_LIMIT = 5
USERNAME = re.compile(r"^[a-z0-9][a-z0-9._-]{2,63}$")
_PASSWORD_WORKERS = threading.BoundedSemaphore(2)


def enabled() -> bool:
    environment = os.environ.get("ECOAICLE_ENVIRONMENT", "development").strip().lower()
    # No production override: local identities are development/test only.
    return (os.environ.get("ECOAICLE_LOCAL_AUTH_ENABLED") == "1"
            and environment in {"development", "test"})


def cookie_options() -> dict:
    return dict(httponly=True, secure=public_origin().startswith("https://"),
                samesite="strict", path="/")


def _derive(password: str, salt: bytes) -> bytes:
    with _PASSWORD_WORKERS:
        return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=2**17,
                              r=8, p=1, dklen=32, maxmem=256 * 1024 * 1024)


def hash_password(password: str) -> str:
    if not 12 <= len(password) <= 512:
        raise ValueError("Password must be 12–512 characters")
    salt = secrets.token_bytes(16)
    return f"scrypt$131072$8$1${salt.hex()}${_derive(password, salt).hex()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, n, r, p, salt, expected = encoded.split("$")
        if (algorithm, n, r, p) != ("scrypt", "131072", "8", "1"):
            return False
        return hmac.compare_digest(_derive(password, bytes.fromhex(salt)).hex(), expected)
    except (ValueError, TypeError):
        return False


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


class LocalIdentityProvider:
    def authenticate(self, request: Request) -> Principal:
        if not enabled():
            raise HTTPException(503, detail={"error": "local_auth_disabled"})
        token = request.cookies.get(COOKIE_NAME, "")
        if not re.fullmatch(r"[A-Za-z0-9_-]{43}", token):
            raise HTTPException(401, detail={"error": "authentication_required"})
        connection = connect_database()
        try:
            row = connection.execute(
                "SELECT u.id,u.username,u.role,s.csrf_token FROM admin_sessions s "
                "JOIN admin_users u ON u.id=s.user_id "
                "WHERE s.token_hash=? AND s.expires_at>? AND u.active=1",
                (token_hash(token), int(time.time())),
            ).fetchone()
        finally:
            connection.close()
        if not row:
            raise HTTPException(401, detail={"error": "authentication_required"})
        return Principal(str(row["id"]), row["username"], frozenset({row["role"]}),
                         row["csrf_token"], "local-development")


identity_provider = LocalIdentityProvider()


def login(request: Request, username: str, password: str) -> tuple[str, Principal]:
    if not enabled():
        raise HTTPException(503, detail={"error": "local_auth_disabled"})
    check_origin(request)
    # Only the actual peer is used. Arbitrary X-Forwarded-For is not trusted.
    peer = request.client.host if request.client else "unknown"
    username = username.lower().strip()
    now = int(time.time())
    buckets = ["peer:" + token_hash(peer), "user:" + token_hash(username)]
    connection = connect_database()
    try:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM admin_login_limits WHERE reset_at<=?", (now,))
        for bucket in buckets:
            row = connection.execute("SELECT attempts FROM admin_login_limits WHERE bucket=?", (bucket,)).fetchone()
            if row and row[0] >= LOGIN_LIMIT:
                connection.rollback()
                raise HTTPException(429, detail={"error": "login_rate_limited"}, headers={"Retry-After": str(LOGIN_WINDOW)})
        for bucket in buckets:
            connection.execute(
                "INSERT INTO admin_login_limits VALUES (?,1,?) "
                "ON CONFLICT(bucket) DO UPDATE SET attempts=attempts+1", (bucket, now + LOGIN_WINDOW))
        row = connection.execute("SELECT * FROM admin_users WHERE username=? AND active=1", (username,)).fetchone()
        connection.commit()
        # Equal-cost unknown-user verification, with no default account/password.
        encoded = row["password_hash"] if row else "scrypt$131072$8$1$" + "00" * 16 + "$" + "00" * 32
        valid = verify_password(password, encoded)
        if not row or not valid:
            raise HTTPException(401, detail={"error": "invalid_credentials"})
        token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        connection.execute("BEGIN IMMEDIATE")
        connection.execute("DELETE FROM admin_sessions WHERE expires_at<=?", (now,))
        connection.execute("INSERT INTO admin_sessions VALUES (?,?,?,?)",
                           (token_hash(token), row["id"], csrf, now + SESSION_SECONDS))
        connection.commit()
        return token, Principal(str(row["id"]), row["username"], frozenset({row["role"]}),
                                csrf, "local-development")
    finally:
        connection.close()


def logout(request: Request) -> None:
    connection = connect_database()
    try:
        connection.execute("DELETE FROM admin_sessions WHERE token_hash=?",
                           (token_hash(request.cookies.get(COOKIE_NAME, "")),))
    finally:
        connection.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Provision/reset a development administrator (interactive; no public registration).")
    parser.add_argument("username")
    parser.add_argument("--reset-password", action="store_true", help="Reset an existing account and revoke its sessions")
    args = parser.parse_args()
    if not enabled():
        parser.error("Explicitly set ECOAICLE_LOCAL_AUTH_ENABLED=1 for development/internal testing only")
    username = args.username.lower().strip()
    if not USERNAME.fullmatch(username):
        parser.error("Username must be 3–64 lowercase letters, digits, dots, underscores or hyphens")
    password = getpass.getpass("Password (12–512 characters): ")
    if password != getpass.getpass("Confirm password: "):
        parser.error("Passwords do not match")
    try:
        encoded = hash_password(password)
    except ValueError as exc:
        parser.error(str(exc))
    os.umask(0o077)
    initialize_database()
    connection = connect_database()
    try:
        connection.execute("BEGIN IMMEDIATE")
        if args.reset_password:
            row = connection.execute("SELECT id FROM admin_users WHERE username=?", (username,)).fetchone()
            if not row:
                parser.error("Account does not exist")
            connection.execute("UPDATE admin_users SET password_hash=? WHERE id=?", (encoded, row[0]))
            connection.execute("DELETE FROM admin_sessions WHERE user_id=?", (row[0],))
        else:
            connection.execute("INSERT INTO admin_users(username,password_hash) VALUES (?,?)", (username, encoded))
        connection.commit()
    except sqlite3.IntegrityError:
        parser.error("Account already exists; use --reset-password if intended")
    finally:
        connection.close()
    print("Development administrator provisioned. No credentials were printed.")


if __name__ == "__main__":
    main()
