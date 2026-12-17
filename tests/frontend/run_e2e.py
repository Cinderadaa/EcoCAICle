"""Isolated local browser regression runner; never uses deployed services or real AI.

Run from repository root after building Frontend:
  .venv/bin/python tests/frontend/run_e2e.py

Generated test-only identities, SQLite, storage, logs and reports live in a
private temporary directory. No credentials are printed. All AI HTTP clients
in the backend subprocess are blocked, including metadata probes.
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch
from fastapi import Request

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "Backend"))


def port() -> int:
    with socket.socket() as connection:
        connection.bind(("127.0.0.1", 0))
        return connection.getsockname()[1]


def wait_ready(url, process):
    for _ in range(120):
        if process.poll() is not None:
            raise RuntimeError("Test server exited; inspect temporary server log")
        try:
            with urllib.request.urlopen(url, timeout=1) as response:
                if response.status == 200:
                    return
        except (OSError, urllib.error.URLError):
            time.sleep(0.25)
    raise RuntimeError("Test server did not become ready")


def stop(process):
    if process and process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill(); process.wait()


def disable_dotenv():
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False


def backend():
    import uvicorn
    disable_dotenv()
    from starlette.responses import RedirectResponse
    from internal_api import app, corporate_auth
    # Fake provider exists only in this isolated test process. Exercise the real
    # start/callback/session routes, without real accounts or external requests.
    pending = {}
    callback_uri = os.environ['PLAYWRIGHT_BASE_URL'] + '/auth/callback'
    client_id = 'isolated-e2e-client'

    async def authorize(request: Request):
        query = request.query_params
        assert query['client_id'] == client_id
        assert query['redirect_uri'] == callback_uri
        assert query['response_type'] == 'code'
        assert query['code_challenge_method'] == 'S256'
        code = secrets.token_urlsafe(32)
        pending[code] = query['code_challenge']
        from urllib.parse import urlencode
        return RedirectResponse(callback_uri + '?' + urlencode({'code': code, 'state': query['state']}), status_code=303)

    def exchange(code, received_client, redirect_uri, verifier):
        challenge = pending.pop(code, None)
        if (received_client != client_id or redirect_uri != callback_uri or not challenge
                or corporate_auth.pkce_challenge(verifier) != challenge):
            raise ValueError('invalid_test_exchange')
        return {'access_token': 'isolated-e2e-token', 'token_type': 'Bearer'}

    def userinfo(token):
        if token != 'isolated-e2e-token':
            raise ValueError('invalid_test_token')
        return {'id': 'e2e-corporate-user', 'username': 'Corporate Test User'}  # No role.

    app.app.add_api_route('/__test__/authorize', authorize, methods=['GET'])
    # This process does not need urllib for its own HTTP server. Any attempted
    # inference/metadata call fails before a socket is opened or data is sent.
    with patch("urllib.request.urlopen", side_effect=RuntimeError("AI networking disabled in isolated E2E")), \
         patch("urllib.request.OpenerDirector.open", side_effect=RuntimeError("AI networking disabled in isolated E2E")), \
         patch.object(corporate_auth, 'AUTHORIZATION_ENDPOINT', os.environ['MODEL_BASE_URL'] + '/__test__/authorize'), \
         patch.object(corporate_auth, '_oauth_profile', return_value=(client_id, callback_uri)), \
         patch.object(corporate_auth, '_exchange_code', side_effect=exchange), \
         patch.object(corporate_auth, '_get_user_profile', side_effect=userinfo):
        from configuration_ai_fixture import complete
        with patch.object(app.provider_router, 'complete', side_effect=complete):
            uvicorn.run("internal_api.app:app", host="127.0.0.1", port=int(os.environ["ECOAICLE_E2E_BACKEND_PORT"]),
                        proxy_headers=False, log_level="warning")


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--backend-test-server":
        backend(); return
    if not (ROOT / "Frontend/.next/BUILD_ID").exists():
        raise SystemExit("Run npm --prefix Frontend run build first")
    root = Path(tempfile.mkdtemp(prefix="ecoaicle-back-office-e2e-"))
    backend_port, frontend_port = port(), port()
    while frontend_port == backend_port:
        frontend_port = port()
    origin = f"http://127.0.0.1:{frontend_port}"
    base = f"http://127.0.0.1:{backend_port}"
    password, token, csrf = secrets.token_urlsafe(24), secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    clean_env = {key: value for key, value in os.environ.items()
                 if not key.startswith(('QWEN_', 'AZURE_', 'OLLAMA_', 'ECOAICLE_', 'ECOCAICLE_', 'MODEL_', 'PLAYWRIGHT_'))}
    env = {**clean_env, "PYTHON_DOTENV_DISABLED": "1", "ECOAICLE_LOCAL_AUTH_ENABLED": "1", "ECOAICLE_ADMIN_ORIGIN": origin,
           "ECOAICLE_ENVIRONMENT": "test", "ECOAICLE_ENABLE_LEGACY_OLLAMA": "1",
           "ECOAICLE_AZURE_INFERENCE_APPROVED": "0", "ECOAICLE_AZURE_MODELS": "[]",
           "ECOAICLE_DATABASE_PATH": str(root / "test.sqlite3"), "ECOAICLE_STORAGE_ROOT": str(root / "storage"),
           "ECOAICLE_SCAN_HISTORY_ENABLED": "1", "MODEL_BASE_URL": base,
           "QWEN_PROVIDER": "litellm", "QWEN_MODEL": "qwen3.8:27b", "QWEN_TIMEOUT_SECONDS": "60",
           "QWEN_API_URL": "https://provider.invalid/v1", "QWEN_API_KEY": "", "QWEN_CA_BUNDLE": "",
           "ECOAICLE_AI_MODELS": '{"litellm":["qwen3.8:27b"],"ollama_native":["qwen3.8:27b"]}',
           "OLLAMA_BASE_URL": "http://127.0.0.1:1", "PLAYWRIGHT_BASE_URL": origin,
           "ECOAICLE_E2E_SESSION": token, "ECOAICLE_E2E_PASSWORD": password,
           "ECOAICLE_E2E_BACKEND_PORT": str(backend_port), "ECOAICLE_E2E_ARTIFACTS": str(root / "browser"),
           "NEXT_TELEMETRY_DISABLED": "1"}
    # Seed the isolated test identity. The real provisioning CLI is interactive;
    # this test fixture deliberately has no reusable/default credentials.
    disable_dotenv()
    with patch.dict(os.environ, env, clear=True):
        from internal_api import admin_auth, ai_configuration
        from internal_api.database import initialize_database, connect_database
        initialize_database(); ai_configuration.initialize()
        connection = connect_database()
        connection.execute("INSERT INTO admin_users(username,password_hash) VALUES (?,?)",
                           ("e2e-reviewer", admin_auth.hash_password(password)))
        user_id = connection.execute("SELECT id FROM admin_users").fetchone()[0]
        connection.execute("INSERT INTO admin_sessions VALUES (?,?,?,?)",
                           (admin_auth.token_hash(token), user_id, csrf, int(time.time()) + 3600))
        connection.close()

    backend_process = frontend_process = None
    print(f"Isolated E2E logs/reports: {root}", flush=True)
    with (root / "backend.log").open("w") as backend_log, (root / "frontend.log").open("w") as frontend_log:
        def start_backend():
            process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "--backend-test-server"],
                                       cwd=ROOT, env=env, stdout=backend_log, stderr=subprocess.STDOUT)
            try:
                wait_ready(base + "/health", process)
            except Exception:
                stop(process)
                raise
            return process
        try:
            backend_process = start_backend()
            # Verify persisted configuration AND sessions across a real process restart.
            headers = {"Cookie": f"ecoaicle_session={token}", "Origin": origin,
                       "X-CSRF-Token": csrf, "Content-Type": "application/json"}
            payload = dict(provider="ollama_native", model="qwen3.8:27b", timeout_seconds=75, expected_version=1)
            with urllib.request.urlopen(urllib.request.Request(base + "/admin/ai/configuration", data=json.dumps(payload).encode(), headers=headers, method="PUT")) as response:
                saved = json.load(response)
            stop(backend_process); backend_process = start_backend()
            with urllib.request.urlopen(urllib.request.Request(base + "/admin/ai/configuration", headers=headers)) as response:
                restored = json.load(response)
            assert restored == saved and restored["version"] == 2
            print("PASS: backend process restart preserves configuration and administrator session", flush=True)
            frontend_process = subprocess.Popen(["node", "node_modules/next/dist/bin/next", "start", "--hostname", "127.0.0.1", "--port", str(frontend_port)],
                                                cwd=ROOT / "Frontend", env=env, stdout=frontend_log, stderr=subprocess.STDOUT)
            wait_ready(origin + "/login", frontend_process)
            result = subprocess.run(["node", "node_modules/@playwright/test/cli.js", "test", "--config=playwright.config.js", "--workers=1", *sys.argv[1:]],
                                    cwd=ROOT / "Frontend", env=env)
            if result.returncode:
                raise SystemExit(result.returncode)
        finally:
            stop(frontend_process); stop(backend_process)
            reports = ROOT / 'test-artifacts/e2e'
            if (root / 'browser').exists():
                shutil.copytree(root / 'browser', reports, dirs_exist_ok=True)
            print(f'E2E artifacts: {reports}', flush=True)


if __name__ == "__main__":
    main()
