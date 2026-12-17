from __future__ import annotations

import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import urlsplit
from unittest.mock import patch

from fastapi import HTTPException

from internal_api import admin_auth as auth, ai_configuration as config
from internal_api import app as application
from internal_api.database import connect_database, initialize_database, SCHEMA_PATH


async def asgi_request(method, path, body=None, headers=None):
    """Exercise the real ASGI middleware/routes without networking or HTTPX."""
    payload = json.dumps(body).encode() if body is not None else b""
    parsed_path = urlsplit(path)
    path = parsed_path.path
    raw_headers = {"host": "localhost:3002", **(headers or {})}
    if body is not None:
        raw_headers["content-type"] = "application/json"
    scope = {"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
             "method": method, "scheme": "http", "path": path, "raw_path": path.encode(),
             "query_string": parsed_path.query.encode(), "root_path": "", "headers": [(k.lower().encode(), v.encode()) for k, v in raw_headers.items()],
             "client": ("127.0.0.1", 12345), "server": ("localhost", 3002)}
    delivered = False
    done = asyncio.Event()
    messages = []

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": payload, "more_body": False}
        await done.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)
        if message["type"] == "http.response.body" and not message.get("more_body", False):
            done.set()

    await asyncio.wait_for(application.app(scope, receive, send), 20)
    start = next(m for m in messages if m["type"] == "http.response.start")
    data = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    return start["status"], {k.decode(): v.decode() for k, v in start["headers"]}, json.loads(data) if data else None


class BackOfficeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.password = "test-only-long-password-93"
        cls.encoded = auth.hash_password(cls.password)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "ECOAICLE_DATABASE_PATH": str(Path(self.temp.name) / "test.sqlite3"),
            "ECOAICLE_LOCAL_AUTH_ENABLED": "1", "ECOAICLE_ADMIN_ORIGIN": "http://localhost:3002",
            "ECOAICLE_ENVIRONMENT": "development", "ECOAICLE_ENABLE_LEGACY_OLLAMA": "1",
            "ECOAICLE_AZURE_INFERENCE_APPROVED": "0", "ECOAICLE_AZURE_MODELS": "[]",
            "QWEN_PROVIDER": "litellm", "QWEN_MODEL": "qwen3.8:27b", "QWEN_TIMEOUT_SECONDS": "60",
            "ECOAICLE_AI_MODELS": json.dumps({"litellm": ["qwen3.8:27b", "qwen3-vl:4b"], "ollama_native": ["qwen3-vl:4b"]}),
            "ECOAICLE_SCAN_HISTORY_ENABLED": "1",
        })
        self.env.start()
        initialize_database()
        config.initialize()
        db = connect_database()
        db.execute("INSERT INTO admin_users(username,password_hash) VALUES (?,?)", ("dev.admin", self.encoded))
        db.close()
        self.headers = {"origin": "http://localhost:3002"}

    def tearDown(self):
        self.env.stop()
        self.temp.cleanup()

    def call(self, method, path, body=None, headers=None):
        return asyncio.run(asgi_request(method, path, body, headers if headers is not None else self.headers))

    def login(self):
        status, headers, data = self.call("POST", "/auth/login", {"username": "dev.admin", "password": self.password})
        self.assertEqual(status, 200)
        self.headers["cookie"] = headers["set-cookie"].split(";", 1)[0]
        self.headers["x-csrf-token"] = data["csrf_token"]
        return headers, data

    def settings(self, **overrides):
        return {"provider": "ollama_native", "model": "qwen3-vl:4b", "timeout_seconds": 75, "expected_version": 1, **overrides}

    def test_password_hashing_and_random_salts(self):
        self.assertTrue(self.encoded.startswith("scrypt$131072$8$1$"))
        self.assertTrue(auth.verify_password(self.password, self.encoded))
        self.assertFalse(auth.verify_password("incorrect", self.encoded))
        self.assertNotEqual(self.encoded, auth.hash_password(self.password))
        self.assertNotIn(self.password, self.encoded)

    def test_all_administrative_apis_reject_unauthenticated_and_shared_tokens(self):
        for method, path in [("GET", "/admin/ai/configuration"), ("PUT", "/admin/ai/configuration"),
                             ("GET", "/admin/ai/providers"), ("GET", "/admin/ai/configuration/history"),
                             ("POST", "/admin/ai/test-connection"), ("GET", "/review/queue"),
                             ("GET", "/review/metrics"), ("GET", "/review/errors"),
                             ("POST", "/review/annotations/example"), ("GET", "/review/images/example"),
                             ("GET", "/scan-history"), ("GET", "/scan-history/images/example"),
                             ("GET", "/scan-history/poc"), ("GET", "/scan-history/poc/images/example"),
                             ("GET", "/auth/me")]:
            with self.subTest(path=path, method=method):
                status, headers, _ = self.call(method, path, headers={"x-reviewer-token": "legacy-token"})
                self.assertEqual(status, 401)
                self.assertEqual(headers["cache-control"], "no-store")

    def test_login_cookie_logout_revocation_and_csrf(self):
        headers, data = self.login()
        cookie = headers["set-cookie"].lower()
        self.assertIn("httponly", cookie)
        self.assertIn("samesite=strict", cookie)
        self.assertIn("max-age=28800", cookie)
        self.assertEqual(data["role"], "administrator")
        self.assertEqual(self.call("GET", "/auth/me")[0], 200)
        self.assertEqual(self.call("POST", "/auth/logout", headers={"cookie": self.headers["cookie"], "origin": "http://localhost:3002"})[0], 403)
        self.assertEqual(self.call("POST", "/auth/logout", headers={**self.headers, "origin": "https://evil.example"})[0], 403)
        self.assertEqual(self.call("POST", "/auth/logout")[0], 200)
        self.assertEqual(self.call("GET", "/auth/me")[0], 401)
        db = connect_database()
        self.assertEqual(db.execute("SELECT count(*) FROM admin_sessions").fetchone()[0], 0)
        db.close()

    def test_cookie_secure_for_https_and_invalid_http_origin(self):
        with patch.dict(os.environ, {"ECOAICLE_ADMIN_ORIGIN": "https://internal.example"}):
            headers, _ = self.call("POST", "/auth/login", {"username": "dev.admin", "password": self.password}, {"origin": "https://internal.example"})[1:]
            self.assertIn("Secure", headers["set-cookie"])
        with patch.dict(os.environ, {"ECOAICLE_ADMIN_ORIGIN": "http://internal.example"}):
            with self.assertRaises(RuntimeError):
                auth.public_origin()

    def test_expired_and_disabled_sessions_are_rejected(self):
        self.login()
        db = connect_database()
        db.execute("UPDATE admin_sessions SET expires_at=?", (int(time.time()) - 1,))
        db.close()
        self.assertEqual(self.call("GET", "/auth/me")[0], 401)
        self.login()
        db = connect_database()
        db.execute("UPDATE admin_users SET active=0")
        db.close()
        self.assertEqual(self.call("GET", "/auth/me")[0], 401)

    def test_login_origin_rate_limits_and_no_registration(self):
        self.assertEqual(self.call("POST", "/auth/login", {"username": "dev.admin", "password": self.password}, {})[0], 403)
        for _ in range(5):
            self.assertEqual(self.call("POST", "/auth/login", {"username": "unknown", "password": "wrong"})[0], 401)
        status, headers, _ = self.call("POST", "/auth/login", {"username": "dev.admin", "password": self.password})
        self.assertEqual(status, 429)
        self.assertIn("retry-after", headers)
        self.assertEqual(self.call("POST", "/auth/register", {})[0], 404)

    def test_configuration_persistence_versioning_validation_and_no_secrets(self):
        self.login()
        status, _, saved = self.call("PUT", "/admin/ai/configuration", self.settings())
        self.assertEqual(status, 200)
        self.assertEqual(saved["version"], 2)
        initialize_database(); config.initialize()
        self.assertEqual(config.current().provider, "ollama_native")
        self.assertEqual(config.current().timeout_seconds, 75)
        self.assertEqual(self.call("PUT", "/admin/ai/configuration", self.settings())[0], 409)
        for overrides in [{"provider": "openai", "model": "gpt-4o"}, {"model": "unapproved"},
                          {"timeout_seconds": 181}, {"timeout_seconds": True}, {"endpoint": "https://evil.example"},
                          {"api_key": "do-not-echo"}]:
            status, _, body = self.call("PUT", "/admin/ai/configuration", self.settings(expected_version=2, **overrides))
            self.assertEqual(status, 422)
            self.assertNotIn("do-not-echo", json.dumps(body))
        status, _, history = self.call("GET", "/admin/ai/configuration/history")
        self.assertEqual(status, 200)
        self.assertEqual(history["items"][0]["actor"], "local-development:1")
        self.assertEqual(len(history["items"]), 2)
        self.assertFalse(self.call("GET", "/admin/ai/providers")[2]["external_openai"]["enabled"])

    def test_mutations_require_csrf_and_unknown_fields_never_reach_storage(self):
        self.login()
        self.assertEqual(self.call("PUT", "/admin/ai/configuration", self.settings(), {"cookie": self.headers["cookie"], "origin": "http://localhost:3002"})[0], 403)
        self.assertEqual(config.current().version, 1)

    def test_connection_probe_is_mocked_metadata_only_and_audited(self):
        self.login()
        class MetadataResponse:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size): return b'{"data":[{"id":"qwen3.8:27b"}]}'
        with patch("urllib.request.OpenerDirector.open", return_value=MetadataResponse()) as network:
            status, _, result = self.call("POST", "/admin/ai/test-connection", {
                "provider": "litellm", "model": "qwen3.8:27b", "timeout_seconds": 60})
            self.assertEqual(status, 200)
            self.assertTrue(result["ok"])
            request = network.call_args[0][0]
            self.assertEqual(request.get_method(), "GET")
            self.assertIsNone(request.data)
            self.assertTrue(request.full_url.endswith("/models"))
        self.assertEqual(config.history(20, 0)["items"][0]["action"], "connection_test")
        with patch("urllib.request.OpenerDirector.open", side_effect=RuntimeError("secret-endpoint-key")):
            result = self.call("POST", "/admin/ai/test-connection", {
                "provider": "litellm", "model": "qwen3.8:27b", "timeout_seconds": 60})[2]
            self.assertFalse(result["ok"])
            self.assertNotIn("secret-endpoint-key", json.dumps(result))

    def test_request_snapshot_preserves_old_selection_during_update(self):
        old = config.current()
        token = config.request_settings.set(old)
        try:
            config.save("ollama_native", "qwen3-vl:4b", 75, 1, "dev.admin")
            payload = application._build_model_request_payload("data:image/jpeg;base64,AAAA")
            self.assertEqual(payload["model"], old.model)
            self.assertIn("response_format", payload)
        finally:
            config.request_settings.reset(token)
        token = config.request_settings.set(config.current())
        try:
            payload = application._build_model_request_payload("data:image/jpeg;base64,AAAA")
            self.assertEqual(payload["model"], "qwen3-vl:4b")
            self.assertIn("options", payload)
            with patch("urllib.request.OpenerDirector.open") as network:
                network.return_value.__enter__.return_value.read.return_value = b'{}'
                application._post_json(payload)
                self.assertEqual(network.call_args.kwargs["timeout"], 75)
                self.assertTrue(network.call_args.args[0].full_url.endswith("/api/chat"))
        finally:
            config.request_settings.reset(token)

    def test_runtime_middleware_fails_closed_and_kiosk_stays_public(self):
        with patch.object(application, "RUNTIME_CONFIG_READY", True), patch.object(application, "PHASE4_STORAGE"):
            # Missing file is a validation error, not an administrator-auth error.
            self.assertEqual(self.call("POST", "/predict", {})[0], 422)
            with patch.object(config, "current", side_effect=RuntimeError("database unavailable")):
                self.assertEqual(self.call("POST", "/predict", {})[0], 503)

    def test_local_auth_disabled_by_default(self):
        with patch.dict(os.environ, {"ECOAICLE_LOCAL_AUTH_ENABLED": "0"}):
            self.assertEqual(self.call("GET", "/admin/ai/configuration")[0], 503)

    def test_review_actor_is_derived_from_session_not_payload(self):
        self.login()
        class Review:
            def submit(self, request_id, payload):
                return {"request_id": request_id, "reviewer_id": payload["reviewer_id"]}
        with patch.object(application, "_review_service_or_error", return_value=Review()):
            status, _, body = self.call("POST", "/review/annotations/test", {"reviewer_id": "forged-user"})
            self.assertEqual(status, 200)
            self.assertEqual(body["reviewer_id"], "dev.admin")

    def test_location_api_requires_auth_and_persists_with_audit(self):
        self.assertEqual(self.call("GET", "/admin/locations")[0], 401)
        self.login()
        status, _, body = self.call("POST", "/admin/locations", {"id":"API-LOC","name":"API location","active":True})
        self.assertEqual(status, 200)
        self.assertEqual(body["id"], "API-LOC")
        status, _, rows = self.call("GET", "/admin/locations")
        self.assertEqual(status, 200)
        self.assertIn("API-LOC", [row["id"] for row in rows["items"]])
        status, _, bin_row = self.call("POST", "/admin/locations/API-LOC/bins", {"id":"API-LOC-B01","bin_number":"1","name":"General","waste_stream":["general"]})
        self.assertEqual(status, 200)
        self.assertEqual(bin_row["id"], "API-LOC-B01")
        self.assertEqual(self.call("DELETE", "/admin/locations/API-LOC/bins/API-LOC-B01")[0], 200)
        self.assertEqual(self.call("DELETE", "/admin/locations/API-LOC")[0], 200)
        self.assertTrue(any(row["resource_type"] == "location" for row in self.call("GET", "/admin/audit-logs")[2]["items"]))

    def test_provisioning_cli_and_password_reset_revoke_sessions(self):
        import io
        from contextlib import redirect_stdout
        with patch("sys.argv", ["admin_auth", "cli.admin"]), patch("getpass.getpass", return_value=self.password), redirect_stdout(io.StringIO()) as output:
            auth.main()
        self.assertNotIn(self.password, output.getvalue())
        db = connect_database()
        row = db.execute("SELECT * FROM admin_users WHERE username='cli.admin'").fetchone()
        self.assertTrue(auth.verify_password(self.password, row["password_hash"]))
        db.execute("INSERT INTO admin_sessions VALUES ('test-session',?,'test-csrf',?)", (row["id"], int(time.time()) + 100))
        db.close()
        with patch("sys.argv", ["admin_auth", "cli.admin", "--reset-password"]), patch("getpass.getpass", return_value=self.password + "-new"), redirect_stdout(io.StringIO()):
            auth.main()
        db = connect_database()
        self.assertEqual(db.execute("SELECT count(*) FROM admin_sessions WHERE user_id=?", (row["id"],)).fetchone()[0], 0)
        db.close()

    def test_provider_errors_never_return_credentials_or_endpoints(self):
        import urllib.error
        import io
        secret = "https://private.example/api?key=do-not-expose"
        for exc in [RuntimeError(secret), urllib.error.URLError(secret),
                    urllib.error.HTTPError(secret, 403, secret, {}, io.BytesIO(secret.encode()))]:
            self.assertNotIn("private.example", json.dumps(application._model_api_error(exc)))
            self.assertNotIn("do-not-expose", json.dumps(application._model_api_error(exc)))

    def test_session_storage_contains_hash_not_bearer_token(self):
        self.login()
        raw_token = self.headers["cookie"].split("=", 1)[1]
        db = connect_database()
        row = db.execute("SELECT * FROM admin_sessions").fetchone()
        self.assertEqual(row["token_hash"], auth.token_hash(raw_token))
        self.assertNotIn(raw_token, str(dict(row)))
        db.close()

    def test_external_model_catalog_cannot_enable_openai(self):
        with patch.dict(os.environ, {"ECOAICLE_AI_MODELS": '{"litellm":["gpt-4o"]}'}):
            with self.assertRaises(ValueError): config.approved_models()


class BackOfficeMigrationTest(unittest.TestCase):
    def test_populated_v1_upgrade_is_additive_and_idempotent(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "upgrade.sqlite3"
            connection = connect_database(path)
            connection.executescript(SCHEMA_PATH.read_text())
            connection.execute("INSERT INTO schema_migrations(version,name) VALUES (1,'initial_schema_v1')")
            connection.execute("INSERT INTO locations(id,name,timezone) VALUES ('existing','Existing','UTC')")
            connection.execute("INSERT INTO mapping_versions(id,location_id,version,rules_hash) VALUES ('map','existing','v1','hash')")
            connection.execute("INSERT INTO scans(id,location_id,mapping_version_id,captured_at,status,classification_status,source) VALUES ('scan','existing','map','2026-01-01','success','mapped','test')")
            connection.close()
            initialize_database(path); initialize_database(path)
            connection = connect_database(path)
            self.assertEqual(connection.execute("SELECT id FROM scans").fetchone()[0], "scan")
            self.assertEqual(connection.execute("SELECT count(*) FROM schema_migrations").fetchone()[0], 5)
            self.assertEqual(connection.execute("SELECT count(*) FROM admin_users").fetchone()[0], 0)
            connection.close()


if __name__ == "__main__":
    unittest.main()
