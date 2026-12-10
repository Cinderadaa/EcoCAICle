# Developer onboarding

[Documentation index](README.md)

## Prerequisites

- Python 3.12 is the backend Docker baseline; use a separate virtual environment.
- Node.js 20.19.0 is the frontend Docker baseline; Next configuration uses `node:util.parseEnv`.
- pnpm 10.20.0, activated through Corepack; committed `Frontend/pnpm-lock.yaml`.
- SQLite with JSON functions (Python's bundled SQLite normally provides these).
- Optional Docker Engine/Compose for isolated image validation. Playwright Chromium for browser tests.
- Corporate development OAuth client registration for real Back Office login; approved internal AI credentials/network access for real classification. Neither is required for isolated regression tests.

## Install from repository root

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r Backend/requirements.lock
corepack enable
corepack prepare pnpm@10.20.0 --activate
pnpm --dir Frontend install --frozen-lockfile
```

`Backend/requirements.txt` lists direct dependencies; `requirements.lock` is what Docker/CI install. Do not replace corporate CA verification with disabled TLS validation. `Backend/Dockerfile` supports the optional BuildKit `local_ca` secret for package installation.

## Local configuration

The confirmed public production base URL is `https://ecocaicle.appclouddd.com`, with registered OAuth callback `https://ecocaicle.appclouddd.com/auth/callback`. The confirmed local development URL is `http://localhost:3002`, with registered OAuth callback `http://localhost:3002/auth/callback`. These registrations do not establish verified live connectivity or a successful login. See [environment configuration](configuration.md#confirmed-public-urls-and-registered-callbacks).

Use an ignored, private root `.env` (mode 0600). Select public Origin and redirect through environment variables; do not add environment-specific URLs to application logic. Do not copy production values or source an unreviewed environment file in a shell. The following is a **template**, not an executable production configuration:

```dotenv
ECOAICLE_ENVIRONMENT=development
MODEL_BASE_URL=http://127.0.0.1:8001
ECOAICLE_ADMIN_ORIGIN=http://localhost:3002
ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=http://localhost:3002/auth/callback
ECOAICLE_CORPORATE_OAUTH_CLIENT_ID=<owner-issued-development-client-id>
ECOAICLE_LOCAL_AUTH_ENABLED=0
ECOAICLE_SCAN_HISTORY_ENABLED=1
ECOCAICLE_LOCATION_ID=ICT-001
ECOAICLE_STORAGE_ROOT=/tmp/ecoaicle-dev-data
ECOAICLE_DATABASE_PATH=/tmp/ecoaicle-dev-sqlite/ecoaicle.sqlite3
QWEN_PROVIDER=litellm
QWEN_MODEL=qwen3.8:27b
QWEN_TIMEOUT_SECONDS=60
ECOAICLE_AZURE_INFERENCE_APPROVED=0
ECOAICLE_AZURE_MODELS=[]
```

Configure the owner-approved `QWEN_API_URL` and `QWEN_API_KEY`/`QWEN_API_KEY_FILE` only when real inference is authorized. The checked-in URL default is not proof of your network access. Storage must be outside the source repository; `/tmp` is disposable and only suitable for local work. Do not reuse production SQLite/storage paths.

Backend `app.py` loads the root `.env` without overriding existing environment variables. `Frontend/next.config.js` imports only a frontend-safe allowlist. Some CLI tools, including the local-auth provisioning module, do not load `.env` through `app.py`; provide their isolated environment explicitly. See [configuration](configuration.md).

## Start two local processes

Terminal 1, repository root:

```sh
PYTHONPATH=Backend .venv/bin/python -m uvicorn internal_api.app:app \
  --host 127.0.0.1 --port 8001 --no-proxy-headers
```

Terminal 2:

```sh
pnpm --dir Frontend dev
```

Open **http://localhost:3002**. Use `localhost`, not an interchangeable loopback hostname, for the registered development SSO callback and matching Origin. Camera access requires browser permission and a secure context (localhost is allowed by typical browsers). Do not open port 8001 to other hosts.

A first **development/test** startup migrates the isolated database to v4, seeds AI settings and ICT-001 reference data, and bootstraps the published configuration from JSON. Later starts use the persisted configuration. Production refuses an out-of-date database unless an operator explicitly authorizes a one-off migration after a verified backup; root Compose does not auto-migrate. Changing bootstrap environment values does not overwrite saved AI selection or published mapping.

Safe process check, with no inference:

```sh
curl --fail --silent http://127.0.0.1:8001/health
```

`/health` does not prove provider connectivity. A kiosk scan sends an image and stores it; use approved synthetic/non-sensitive images only.

## Authentication during development

The login UI is corporate SSO, not a local password form. Use an owner-registered development client for real login, or the isolated E2E runner for a fake provider. The backend retains explicitly gated local test authentication, but the normal frontend does not expose `/api/auth/login`. Do not enable local accounts in production or add an authentication bypass to ease onboarding.

Optional local-only provisioning (not needed for the standard isolated runners):

```sh
ECOAICLE_ENVIRONMENT=development ECOAICLE_LOCAL_AUTH_ENABLED=1 \
ECOAICLE_DATABASE_PATH=/tmp/ecoaicle-dev-sqlite/ecoaicle.sqlite3 \
PYTHONPATH=Backend .venv/bin/python -m internal_api.admin_auth developer
```

The command prompts for a 12–512-character password. No default account exists. Backend login additionally requires exact Origin; it is not a production fallback.

## Validate without real AI

```sh
PYTHONPATH=Backend .venv/bin/python tests/backend/run_tests.py --suite all
pnpm --dir Frontend test
pnpm --dir Frontend build
pnpm --dir Frontend exec playwright install chromium
.venv/bin/python tests/frontend/run_e2e.py
```

The backend and E2E runners isolate data and block provider networking. Do not invoke evaluation scripts against real providers without separate authorization. Docker setup has additional mandatory OAuth and external-volume settings; see [deployment](deployment.md), rather than expecting bare `docker compose up` to work.

## First changes checklist

1. Read the relevant module and tests; current source takes precedence over archived phase documents.
2. Keep model classification independent of mapping policy and trusted server configuration.
3. Use draft → validate → simulate → publish for mapping changes in an isolated environment.
4. Add contract and failure-path tests; never use real credentials or user images in fixtures.
5. Review build-time versus runtime frontend environment settings before preparing a release.
