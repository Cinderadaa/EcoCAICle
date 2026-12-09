# EcoAICle Back Office — audit and gated implementation plan

## Status

**Current implementation:** Continued incrementally from the completed development MVP. Backend authentication/authorization are now separated behind a provider-neutral identity interface. The main application integrates the existing Azure OpenAI POC selectively alongside Qwen/internal LiteLLM, with persistent runtime routing, protected administration and audit history. No completed work was restarted.

**Not approved for production:** Corporate SSO, production ingress/security policy and external AI egress approval remain unresolved. OpenAI remains disabled. No deployment, push, remote service changes or real provider calls were performed.

**Authoritative current status:** See [Confirmed requirements implementation update](#confirmed-requirements-implementation-update) below: **153 backend tests, 50 frontend unit tests, 70 browser tests and production build passed**. Corporate identity integration and external inference approval remain blockers, not implemented approvals.

The original audit records the pre-implementation baseline at HEAD `50e721a`; the development-MVP section records the prior checkpoint. Statements there about Qwen-only selection, local-account coupling and earlier test counts are superseded by the confirmed-requirements update. Current layout: active backend package `Backend/internal_api/`; isolated Azure POC snapshots `Frontend/azure-poc/` and `Backend/azure-poc/`. Historical paths below may refer to their pre-reorganization locations. Other pre-existing working-tree changes remain untouched.

## Original audited architecture — historical baseline

- `Frontend/`: Next.js 14.2.10 App Router, React 18, JavaScript/TypeScript. Browser classification calls `/api/classify`, which proxies to FastAPI `/predict`.
- `internal_api/app.py`: FastAPI, synchronous urllib upstream calls, Pillow resizing, shared response parsing/validation, material/category normalization and location-specific rulebook mapping. Preserve the parser, prompt, rulebook and public response contract when extracting providers.
- Qwen already exists. `QWEN_PROVIDER` selects `litellm` (OpenAI-compatible chat-completions protocol) or `ollama_native` (`/api/chat`). OpenAI-compatible protocol is NOT proof of an OpenAI provider integration.
- `internal_api/model_request.py` builds JSON/image requests for both transports. `_post_json`, `_extract_chat_content` and `classify_image` implement transport and normalization in `app.py`.
- Source defaults identify an internal LiteLLM service and Qwen model. Runtime environment contains Qwen/LiteLLM/Ollama settings and an API key; values were not printed. No actual server/model connectivity or credential validity was tested. Do not treat source defaults or historical benchmark models as an approved model catalog.
- No dedicated OpenAI implementation was found in the current application or the inspected all-ref Git content searches for OpenAI/GPT configuration. No OpenAI environment variables were present in the inspected backend container. Approved OpenAI endpoint, credentials and model identifiers remain unverified.
- Qwen timeout is configurable by environment; native Ollama transport currently uses a fixed 60 seconds. Provider/model globals are loaded at import, not managed as persistent runtime settings. No verified cross-provider automatic fallback; existing rulebook/unknown-result fallbacks are not provider switching.
- SQLite schema v1 (`internal_api/schema/v1.sql`, `database.py`): `locations`, `bins`, `mapping_versions`, `scans`, `image_assets`, `inference_attempts`, `classification_results`, `mapping_decisions`, `review_decisions`, `schema_migrations`. Foreign keys, WAL, transaction-based writes and migration version checks exist.
- Scan metadata is dual-written: JSONL is required; SQLite persistence failure logs a warning. History still reads JSONL (`scan_history.py`); reviews use JSONL (`review_service.py`). Image bytes stay on disk. No users, roles, sessions, runtime configuration or configuration-audit tables exist.
- Docker Compose: backend port is not published; frontend publishes port 3002. Backend service is reachable over Docker networking. `backend_data` persists images/JSONL; `sqlite_data` persists SQLite. Runtime paths are `/var/lib/ecoaicle/phase4` and `/var/lib/ecoaicle/sqlite/ecoaicle.sqlite3`. No container restart/rebuild/deployment was performed.
- Current administrative-style pages: `/review`, `/review/errors`, `/scan-history`. No login page or authentication middleware was found. Supabase is a package dependency, but no working Supabase authentication integration was found in application source.
- The Azure-only POC is isolated under `Frontend/azure-poc/` and `Backend/azure-poc/`; it is not the active Compose backend.

### Git evidence

Inspected recent history, local/remote refs and all-ref content searches without fetching or modifying remotes. Relevant commits: `f7c2a04` SQLite dual-write; `11dba43` internal Docker access for history/review; `93b3100` resize before Qwen; `c198797` remove YOLO from inference; `8ab2801` Qwen benchmark/tests/Docker; `50e721a` material-before-liquid policy. No corporate identity integration was found in the inspected source/history; an external ingress identity system cannot be ruled out from repository evidence alone.

## Original security-critical findings and decisions — historical baseline

1. **Verified:** FastAPI review endpoints compare a shared `X-Reviewer-Token` against `ECOCAICLE_REVIEWER_TOKEN`, rejecting absent configuration or invalid tokens. This authenticates a calling service, not an individual administrator.
2. **Verified:** `Frontend/app/api/review/[...path]/route.js` injects that shared token but does not authenticate the browser caller. Anyone able to reach this application route can exercise the permitted review operations when the token is configured. Reviewer ID stored in browser localStorage is not a trusted identity.
3. **Verified:** Scan History access is controlled by `ECOAICLE_SCAN_HISTORY_ENABLED`, not user authentication. Its web proxy also does not authenticate the caller. CORS and an unpublished backend port are not user authorization.
4. **Blocked:** Confirm corporate OIDC/SSO versus explicitly approved local-account MVP. For corporate integration supply issuer, audience/client registration, allowed tenant, trusted role/group mapping, callback/logout requirements, session lifetime and MFA expectations. For a local MVP approve account provisioning, password/reset policy, privileged role assignment, session storage, expiry/revocation and login rate limiting. No default administrator or hardcoded credentials should be introduced.
5. **Blocked:** Confirm whether the new identity policy must also protect existing review/history URLs and whether any trusted identity gateway exists. Do not infer authorization from arbitrary forwarded headers or silently break existing access.
6. **Blocked:** Approve external OpenAI image/data transmission, exact endpoint and model allowlist. Supply secrets through an approved server-side channel, not source control or Back Office fields. Confirm internal Qwen endpoint/model allowlist through the infrastructure owner. No external request or model-list probe was made.

The task explicitly requires stopping on security-critical ambiguity. Therefore no privileged endpoints, speculative login scheme or provider-switching implementation was added.

## Configuration sources (names only; no secret values)

- Backend dotenv/environment: `QWEN_PROVIDER`, `QWEN_API_URL`, `QWEN_MODEL`, `QWEN_API_KEY`, `QWEN_CA_BUNDLE`, `QWEN_TIMEOUT_SECONDS`, `QWEN_MAX_IMAGE_SIDE`, `QWEN_TRAY_CROP`, `OLLAMA_BASE_URL`.
- Mapping: `ECOCAICLE_LOCATION_ID`, `ECOCAICLE_MAPPING_CONFIG_DIR`, `ECOCAICLE_PROMPT_VERSION`; location JSON under `internal_api/config/locations/ICT-001.json`.
- Persistence: `ECOAICLE_DATABASE_PATH`, `XDG_DATA_HOME`, `ECOAICLE_STORAGE_ROOT`, `ECOAICLE_MAX_IMAGE_BYTES`, `ECOAICLE_RETENTION_DAYS`.
- Access/diagnostics: `ECOCAICLE_REVIEWER_TOKEN`, `ECOAICLE_SCAN_HISTORY_ENABLED`, `ECOCAICLE_SCAN_TRACE`.
- Frontend server proxy: `MODEL_BASE_URL`, reviewer token, location/history flags; kiosk mock flag `NEXT_PUBLIC_USE_MOCK_CLASSIFICATION`.
- `QWEN_MAX_COMPLETION_TOKENS` is present in the inspected runtime environment, but the current request builder does not apply a configurable completion limit. Do not expose unsupported settings in the UI.
- Compose overrides storage paths from the backend env file. No secrets are tracked in the inspected env-file paths. Secret contents were not copied into this report.

## Original incremental implementation plan — see actual implementation below

1. Resolve identity/role and provider-egress decisions above. Introduce an isolated identity adapter returning a trusted subject and roles; FastAPI dependencies enforce authentication and admin authorization on every administrative endpoint. Browser sessions should be HttpOnly, Secure in production, SameSite, revocable and bounded; protect state-changing cookie-authenticated calls against CSRF. Logout revokes the session. Never accept browser-asserted roles.
2. Extract current Qwen transport behind a common provider interface; add OpenAI only with verified server-owned endpoint/credentials/model allowlist. Both feed the existing normalization/rulebook. Snapshot settings once per request. Never automatically switch internal/external providers on errors.
3. Add an additive schema-v2 migration through the existing migration mechanism; first test upgrade from populated v1 and recovery on failure. Preserve every existing table/record. Persist singleton runtime configuration plus append-only versioned audit events. Config change and audit insertion must be one transaction; optimistic version checking prevents lost updates. Fail closed on configuration DB errors, rather than acknowledging an unpersisted change.
4. Add authenticated FastAPI configuration endpoints, then session-aware Next.js proxies. Keep endpoints and credentials in environment/secret-provider adapter (future Infisical), never in editable config or API output. Test-connection uses only server-approved provider/model entries and a bounded request; sanitize upstream errors and audit the actor/outcome without recording secrets or image data.
5. Add protected `/back-office` layout/login and AI Configuration/history UI using existing styles and feedback patterns. Authenticate at the backend regardless of frontend guards. Apply agreed policy to review/history without changing their data format or kiosk classification responses.
6. Add authorization/CSRF/session-revocation tests, migration/persistence/concurrent-update tests, mocked provider contracts and pipeline regressions. Separately perform authorized real internal/OpenAI tests with synthetic images. Run frontend unit/E2E tests and production build before considering deployment.

### Proposed configuration schema

`runtime_ai_configuration`: singleton key, active provider ID, approved model ID, timeout seconds, version, updated UTC timestamp, trusted actor subject.

`configuration_audit`: event ID, configuration version, actor subject, UTC timestamp, action, previous/new non-sensitive settings. Configuration updates are append-only in history. Session/identity tables depend on the approved authentication approach.

Validation: provider/model must match a server-owned allowlist; timeout must be a bounded positive integer (bounds require agreement); reject unknown fields including endpoint/key overrides; require expected version for writes. Initial settings may be seeded once from validated current server configuration. Never reseed over saved settings at restart. No arbitrary inference fields are proposed until supported by both adapters.

### Proposed API contract (NOT available)

All `/admin/*` routes require authenticated admin authorization. Proposed responses use existing JSON error conventions, no-store caching and redacted diagnostics. Authentication/session URLs depend on the approved identity approach.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/admin/ai/configuration` | Current non-sensitive settings and version |
| PUT | `/admin/ai/configuration` | Validate and atomically update settings/audit using expected version |
| GET | `/admin/ai/providers` | Server-approved providers/models only |
| POST | `/admin/ai/test-connection` | Bounded connectivity check for allowlisted provider/model |
| GET | `/admin/ai/configuration/history` | Paginated configuration audit history |

Expected statuses: 401 unauthenticated; 403 unauthorized/CSRF failure; 409 stale version; 422 invalid settings; controlled 502/504 upstream failure; 503 unavailable configuration service. Never return credentials, endpoint URLs or raw upstream exceptions.

### Existing API and kiosk access requirements

- FastAPI: `GET /health`, `POST /predict`; `GET /review/queue`, `/review/metrics`, `/review/errors`, `/review/images/{image_id:path}`; `POST /review/annotations/{request_id}`; `GET /scan-history`, `/scan-history/images/{request_id}`, `/scan-history/poc`, `/scan-history/poc/images/{request_id}`.
- Next.js: `/api/classify`, `/api/review/[...path]`, `/api/scan-history` and its image/POC routes.
- Kiosk `/api/classify` and `/predict` currently have no individual-user authentication. Preserve this flow. Production must explicitly approve kiosk network reachability, TLS ingress, request/rate limits and AI-cost/abuse controls. Admin sessions must not be required for ordinary kiosk scans. No device-management features are needed or proposed.

## Actual baseline checks

- **Verified:** `.venv/bin/python -m unittest discover -s internal_api/tests` — 116 tests passed. Includes current database persistence, access helper checks, Qwen request/normalization, image resizing and rulebook regressions. Tests use temporary storage and mocked inputs/transports; this is NOT real provider connectivity or HTTP-level Back Office authorization coverage.
- **Verified:** `npm --prefix Frontend test` — 46 tests passed, including current proxy/helper/presentation behavior. Existing proxy tests do not establish secure browser identity.
- **Verified:** `npm --prefix Frontend run build` — passed, with existing CSS autoprefixer warning about `start` versus `flex-start` in Scan History.
- **Not Tested:** Browser Playwright suite, real internal Qwen/LiteLLM/Ollama connectivity, OpenAI connectivity, corporate identity, production TLS/ingress, live container restart persistence and production deployment.
- **Blocked / not implemented:** New authentication, authorization, runtime switching, audit and configuration tests. Baseline success must not be interpreted as their validation.

## Original audit-only files, database and execution — historical

Only `BACK_OFFICE_AUDIT.md` was created for this task. Application source/schema unchanged; no migrations executed, no records changed intentionally, no secrets exposed, no remote infrastructure changes, no deployment/push. Local Next.js build generated ignored build artifacts. Pre-existing working-tree changes are unrelated and retained.

Repeat local checks with the three commands above. Existing local development commands are backend `.venv/bin/python -m uvicorn internal_api.app:app --host 127.0.0.1 --port 8001` and frontend `npm --prefix Frontend run dev`, using separately provisioned server environment and isolated development database/storage paths outside the repository. Do not point development processes or tests at production persistence. There is no Back Office login/configuration page to run yet.

## Production integration requirements (future, not executed)

Approved identity provider and privileged-role lifecycle; TLS/origin/CSRF/session policy; approved internal and external AI egress/models; server-side secret provisioning and rotation (future Infisical adapter); versioned migration/backup/restore plan including SQLite WAL consistency and image/JSONL volumes; resource/rate limits; durable audit retention and access controls; monitoring/redacted logs; authorized integration/E2E tests. Jenkins, Harbor, Infisical integration, deployment, Raspberry Pi and all device management remain out of scope.

---

# Prior development MVP implementation checkpoint

## Scope and security status

Implemented in root `Frontend/` and `internal_api/` only. Local authentication is **disabled by default** and requires `ECOAICLE_LOCAL_AUTH_ENABLED=1`. This is an explicit development/internal-testing opt-in, not a production authentication policy. There is no default administrator, password, public registration endpoint, corporate identity assumption or SSO bypass.

Existing deleted reviewer JSONL files and detector README, untracked `ECOAICLE_AS_BUILT_REPORT.md`, and the separate untracked Azure POC were preserved. Existing local `.env` files were not edited. No live database was migrated intentionally: migration/provisioning/restart tests used private temporary databases and storage. Production/Docker services were not started, stopped, rebuilt or deployed. Only new isolated loopback test processes were launched and stopped. No commits/pushes were made.

## Authentication and authorization actually implemented

- `admin_auth.py` isolates `AdminIdentity`, a local identity provider and the `require_admin` boundary for future SSO replacement. Only the administrator role is provisioned.
- Password hashing uses Python/OpenSSL **scrypt**, an established password KDF, with a random 128-bit salt, N=131072, r=8, p=1 and a 256-bit derived key. Comparison is constant-time. No custom cryptographic primitive or new hashing dependency was introduced. Hash verification concurrency is capped at two workers (approximately 256 MiB combined working memory, plus application overhead). Interactive provisioning enforces 12–512 characters.
- Sessions use random 256-bit opaque bearer tokens; only SHA-256 token hashes are stored in SQLite. Sessions survive application restarts, expire absolutely after eight hours, and are revoked on logout. Password reset revokes all sessions for that account. Inactive accounts are rejected.
- Host-only `ecoaicle_session` cookies are HttpOnly, SameSite=Strict, Path=/, with an eight-hour Max-Age. Secure is set when `ECOAICLE_ADMIN_ORIGIN` uses HTTPS. Non-loopback HTTP origins are rejected; HTTP is permitted only for localhost/127.0.0.1/::1 development.
- Mutation requests require an exact configured Origin plus a session-bound CSRF token in `X-CSRF-Token`. Login requires the exact Origin to prevent login CSRF. `/auth/me` supplies CSRF to same-origin authenticated clients; tokens are not stored in browser localStorage.
- SQLite-backed login limits allow at most five attempts per 15 minutes for both the actual backend peer and normalized username, including successful attempts. Unknown users incur the same scrypt cost. Arbitrary forwarded identity/IP headers are not trusted; Docker disables uvicorn proxy headers. With the Next.js proxy the peer bucket is aggregate across that proxy, not per browser. Production ingress/distributed limits still need design.
- Backend middleware and endpoint guards protect `/admin/*`, `/review/*`, `/scan-history*`, session introspection and logout. Shared `X-Reviewer-Token` access no longer grants reviewer privileges.
- Review/History proxies forward only the session cookie and browser Origin/CSRF proof, never shared service tokens or user-asserted roles. Backend checks remain authoritative. Review annotation actor is overwritten with the authenticated username; the UI shows it read-only.
- Server-rendered protected layouts validate the session with the backend for `/back-office`, `/scan-history`, `/review` and `/review/errors`. Unauthenticated page requests redirect to `/login`. Session/API responses use `Cache-Control: no-store`.
- Login/configuration bodies are bounded, strict and reject unknown fields without echoing submitted passwords/keys. Frontend proxy bodies are bounded too. Provider errors no longer return raw upstream bodies, endpoints or exception strings to kiosk callers.

### Authentication APIs

| Method | Path | Behavior |
| --- | --- | --- |
| POST | `/auth/login` | Exact Origin, credentials, rate limit; sets session cookie |
| GET | `/auth/me` | Authenticated username/role and session CSRF token |
| POST | `/auth/logout` | Administrator session + Origin + CSRF; revokes token and clears cookie |

Browser equivalents are `/api/auth/login`, `/api/auth/me`, `/api/auth/logout`. No registration route exists. Disabled local authentication returns 503, with privileged resources still closed.

## Persistent configuration and runtime behavior

- Additive schema migration **v2**, tracked through existing `schema_migrations`, creates `admin_users`, `admin_sessions`, `admin_login_limits`, immutable-by-application `ai_configuration` revisions and append-only-by-application `configuration_audit`. Existing scan/mapping/image tables are not altered or deleted. A populated-v1 upgrade/idempotency regression test verifies old scan preservation.
- Configuration bootstrap seeds once from the existing server-side Qwen selection. It does not overwrite saved configuration on restart. Configuration/session storage is required; startup/runtime configuration errors fail closed rather than silently reverting inference to another provider.
- Supported editable fields: `provider`, `model`, `timeout_seconds` (strict integer, **5–180 seconds**). Writes require `expected_version`. Revision insertion and audit insertion are atomic. Stale updates return 409. History is paginated, newest first, and records authenticated actor, UTC timestamp, action, previous/new non-secret settings.
- Providers are the existing `litellm` and `ollama_native` transports; payload construction, parsing, normalization, prompt and rulebook are reused. LiteLLM already implements the OpenAI-compatible chat-completions protocol, so a future approved compatible provider can reuse it rather than duplicating inference. Protocol compatibility alone is not provider approval.
- `ECOAICLE_AI_MODELS` is an operator-owned JSON catalog. Default behavior exposes only the currently configured Qwen transport/model. Explicit configuration is needed to expose additional existing Qwen selections. MVP catalogs accept Qwen identifiers only; `openai`, GPT model entries, endpoint/key fields and arbitrary models are rejected. The UI explicitly reports OpenAI disabled. A future external-provider feature requires a separately reviewed approval/egress gate and appropriate transport/model catalog changes.
- Endpoints, credentials and CA remain server-side environment/deployment configuration. There are no endpoint/key inputs in Back Office or API responses. Existing LiteLLM bearer authentication and native Ollama behavior are reused; there is no external or automatic provider fallback.
- Each HTTP `/predict` gets an immutable ContextVar configuration snapshot, propagated to the inference thread. Concurrent saves affect subsequent scans only, including provider/model/timeout, persisted JSONL provenance and SQLite provider/model values. The JSONL record includes `configuration_version`; Scan History metadata exposes this to authenticated administrators. Full configuration provenance is not added as a new SQLite scan column in this MVP.
- Native Ollama now honors the saved request timeout instead of its former fixed 60 seconds. Browser/proxy deadlines remain 180/185 seconds; that is why the editable upstream timeout is capped at 180.
- Connection tests are explicit authenticated/CSRF-protected actions, not automatic startup probes: bounded metadata GET `/models` (LiteLLM) or `/api/tags` (Ollama), maximum 10 seconds and 1 MiB response. Redirects are rejected. A check succeeds only when the selected model is listed. Outcome/actor is audited. It sends no prompt/image and proves metadata availability, not successful vision inference.

### Configuration APIs now available

| Method | Backend path | Access |
| --- | --- | --- |
| GET | `/admin/ai/providers` | Administrator |
| GET | `/admin/ai/configuration` | Administrator |
| PUT | `/admin/ai/configuration` | Administrator + Origin/CSRF + expected version |
| GET | `/admin/ai/configuration/history?limit=20&offset=0` | Administrator |
| POST | `/admin/ai/test-connection` | Administrator + Origin/CSRF; metadata only |

The frontend forwards these under `/api/admin/ai/*` using an explicit path/method allowlist. `/back-office` provides provider/model selection, timeout, save/reload, metadata connection testing, validation feedback, optimistic-conflict feedback, paginated history and logout.

## New development configuration

| Name | Default / meaning | Storage and runtime behavior |
| --- | --- | --- |
| `ECOAICLE_LOCAL_AUTH_ENABLED` | Disabled unless exactly `1` | Backend-only environment; restart |
| `ECOAICLE_ADMIN_ORIGIN` | `http://localhost:3002` | Backend-only exact browser origin; restart; HTTPS sets Secure cookies |
| `ECOAICLE_AI_MODELS` | Current `QWEN_PROVIDER` / `QWEN_MODEL` only | Backend-only JSON model allowlist; operator change/restart, not UI-editable |
| Persisted AI provider/model/timeout | Seeded once from Qwen env | SQLite revisions; subsequent HTTP scans see updates without image rebuild/restart |
| `ECOAICLE_DATABASE_PATH` | Existing database resolution | Backend persistent SQLite; CLI must use same path |
| `MODEL_BASE_URL` | Existing backend URL | Next.js server-only; browser never selects it |

The default catalog preserves the existing configured Qwen selection; it is not evidence of organizational model approval. Removing a persisted selection from the server catalog deliberately blocks configuration/inference until the operator resolves it. Existing `ECOCAICLE_REVIEWER_TOKEN` values may remain in local env/Compose but are unused by the tracked application. Azure POC behavior is unchanged and must not be exposed as this protected application.

## Local execution instructions

Use an **isolated development database and storage outside the repository**, not existing application/production data. Existing Python/Node dependencies are sufficient; password hashing uses stdlib/OpenSSL. Run from repository root:

```sh
# Development/internal testing only. Change paths to your own private directories.
# Set a restrictive umask BEFORE creating the directory/database.
umask 077
mkdir -p "$HOME/.local/share/ecoaicle-back-office-dev"
export ECOAICLE_LOCAL_AUTH_ENABLED=1
export ECOAICLE_ADMIN_ORIGIN=http://localhost:3002
export ECOAICLE_DATABASE_PATH="$HOME/.local/share/ecoaicle-back-office-dev/ecoaicle.sqlite3"
export ECOAICLE_STORAGE_ROOT="$HOME/.local/share/ecoaicle-back-office-dev/phase4"
export ECOAICLE_SCAN_HISTORY_ENABLED=1

# Reuse your independently provisioned internal Qwen environment.
# Optional operator catalog, ONLY after confirming these internal model IDs/routes:
# export ECOAICLE_AI_MODELS='{"litellm":["qwen3.8:27b"],"ollama_native":["qwen3.8:27b"]}'
# Do not enable a transport if its endpoint/model is not approved and configured.

# Creates the schema if needed and prompts twice without command-line passwords.
.venv/bin/python -m internal_api.admin_auth YOUR_ADMIN_USERNAME

# Same database path/environment as the CLI; does not contact an AI at startup.
.venv/bin/python -m uvicorn internal_api.app:app --host 127.0.0.1 --port 8001 --no-proxy-headers
```

In a second terminal (matching the browser origin above):

```sh
export MODEL_BASE_URL=http://127.0.0.1:8001
export ECOAICLE_SCAN_HISTORY_ENABLED=1
npm --prefix Frontend run dev
# Open http://localhost:3002/login
```

For a local production-mode Next build (not a production deployment), use `npm --prefix Frontend run build` followed by `npm --prefix Frontend start`. For internal HTTPS testing, set `ECOAICLE_ADMIN_ORIGIN` to the exact HTTPS frontend origin and provide a separately managed trusted TLS ingress. Arbitrary forwarded protocol headers do not control cookie security.

Reset a local account password and revoke all of its sessions:

```sh
.venv/bin/python -m internal_api.admin_auth YOUR_ADMIN_USERNAME --reset-password
```

CLI provisioning does not load the application dotenv automatically: pass the explicit development flag and the SAME database path as the server. Usernames are 3–64 lowercase letters/digits/dots/underscores/hyphens. There is no web user-management/password-reset/registration feature.

For an isolated Docker development build, `internal_api/Dockerfile` now copies the new modules and v2 schema directory and disables proxy-header trust. Explicitly provision development auth variables in the backend's private env file and provision the administrator using that container's Python CLI with its persistent SQLite path. No Docker build, volume migration, Compose restart or deployment was executed for this task. Ordinary provider/model/timeout edits require no subsequent Docker rebuild.

## Verification results

Final checks on December 9, 2026:

| Check | Result |
| --- | --- |
| `.venv/bin/python -m unittest discover -s internal_api/tests` | **134 passed**: prior classification/rulebook/storage coverage plus 18 new Back Office tests |
| `npm --prefix Frontend test` | **50 passed**: session/proxy allowlists, no shared-token injection, prior kiosk/presentation coverage |
| `npm --prefix Frontend run build` | **Passed**; existing Scan History CSS autoprefixer `start`/`end` warnings remain |
| `.venv/bin/python internal_api/scripts/run_back_office_e2e.py` | **68 passed**, desktop Chromium + mobile Chromium emulation |
| Runner backend stop/start | **Passed**: saved provider/model/timeout/version and administrator session survived a real isolated backend process restart |
| `git diff --check` | Passed at implementation review |

Backend tests cover real ASGI middleware/routes without network: unauthorized access (including legacy tokens), session expiration/revocation, inactive users, CSRF/Origin, rate limits, secure HTTPS cookie attributes, CLI provisioning/reset, password hashing, migration, atomic version conflict behavior, validation/redaction, metadata-only mocked health, request snapshots, and kiosk access preservation. Previous access tests were updated because accepting a shared token or asserting a v1-only schema is intentionally no longer correct; classification/rulebook expectations were not relaxed.

Browser tests exercise actual local login/logout and configuration API persistence, page protection, read-only authenticated reviewer identity, and existing mocked Review/History/result workflows. All annotations remain mocked. Connection testing is intercepted, and the runner blocks both urllib inference and metadata clients in its backend process. It uses random ephemeral test credentials, private temporary SQLite/storage, unused loopback ports and separate artifacts; it never points to live persistence or real AI endpoints. Restart test and browser test configuration writes affect only that temporary database.

Initial regression runs caught expected obsolete shared-token/schema assertions and a browser locator issue; these were corrected before the final passing run. An initial Playwright run did not load its config correctly; the runner now explicitly requires `--config=playwright.config.js` and writes reports outside the repository. Tracked pre-existing generated report files were restored, not intentionally changed. Latest successful E2E artifacts: `/tmp/ecoaicle-back-office-e2e-ll94z2pl/browser/`. Temporary test artifacts are not production evidence and may be removed by normal temporary-file cleanup.

No real internal Qwen/LiteLLM/Ollama health/inference, external OpenAI call, physical camera test, SSO, Docker image build or deployed-service validation was performed.

## Modified and new files

Backend:
- New: `internal_api/admin_auth.py`, `ai_configuration.py`, `back_office.py`, `schema/v2.sql`.
- Updated: `internal_api/app.py`, `database.py`, `scan_history.py`, `Dockerfile`.
- New tests/runner: `internal_api/tests/test_back_office.py`, `internal_api/scripts/run_back_office_e2e.py`.
- Updated security/migration tests: `internal_api/tests/test_database.py`, `test_proxy_access.py`.

Frontend:
- New pages/layouts: `Frontend/app/login/page.js`, `app/back-office/page.js`, `app/back-office/layout.js`, `app/review/layout.js`, `app/scan-history/layout.js`.
- New APIs: `Frontend/app/api/auth/[action]/route.js`, `app/api/admin/[...path]/route.js`.
- New shared modules/components: `Frontend/src/lib/adminProxy.js`, `adminSession.js`, `adminClient.js`, `Frontend/src/components/AdminLayout.js`, `AdminLogout.js`.
- Updated existing proxies/UI: `Frontend/app/api/review/[...path]/route.js`, `src/lib/scanHistoryProxy.js`, `app/components/review/ReviewDashboard.js`.
- New tests: `Frontend/src/lib/adminProxy.test.js`, `Frontend/e2e/back-office.spec.js`.
- Updated tests/docs: `Frontend/src/lib/reviewProxy.test.js`, `scanHistoryProxy.test.js`, `Frontend/e2e/helpers.js`, `history.spec.js`, `review.spec.js`, `README.md`, `Frontend/playwright.config.js`.
- This document: `BACK_OFFICE_AUDIT.md`, updated in place while retaining the original audit baseline.

## Limitations and remaining production blockers

1. **Local auth is not production-approved.** Corporate SSO/tenant, MFA, privileged role lifecycle, session revocation policy and audit identity must be approved. The local adapter/CLI are a development bridge only; the feature flag is not an environment attestation.
2. **Kiosk access remains separate and public at application level.** `/`, `/api/classify`, `/predict` and health do not require admin sessions. Before production, define kiosk ingress/device/network authorization, TLS, upload/concurrency/rate limits, cost/abuse controls, image privacy/retention and data-transmission approval. Admin protection does not secure kiosk inference.
3. **OpenAI is deliberately unavailable.** Approved exact model, credentials, route and permission to transmit images externally are still missing. Do not reinterpret LiteLLM compatibility or a Qwen alias as external-egress approval. Server endpoint/model provisioning and outbound network policy must be independently reviewed.
4. **Internal provider availability is unverified.** The allowlist is operator-owned, not dynamically fetched. Metadata listing may be unsupported by some valid providers, and successful listing does not prove vision/schema compatibility. No automatic health polling, provider failover or inference retry was introduced.
5. **Infrastructure settings are not hot-editable.** Endpoints, keys, CA, approved catalog, database path and auth origin require deployment-managed changes/restart. UI settings hot-update only subsequent HTTP inference requests. Standalone offline evaluator imports without HTTP context retain their previous environment-driven behavior.
6. **Single-backend SQLite development target.** Before multi-node operation, review shared database/session/rate-limiter design, concurrency, file permissions/encryption, backups/restore and migration/rollback strategy. Schema downgrade to v1 code is intentionally rejected; rollback requires a compatible release or approved restore, not dropping tables.
7. **Audit is application-append-only, not tamper-proof.** Add production retention, restricted DB access, centralized security/configuration logs and monitoring. No full security-event login audit, audit export, web account lifecycle UI or rulebook editor is included. Configuration rollback can currently be performed by saving prior approved settings as a new version; there is no dedicated rollback UI/API.
8. **Existing persistence architecture remains.** JSONL is authoritative for History/Review; SQLite scan dual-write can still diverge, and review SQL-table migration/backfill/retention workers are not implemented. Current `/health` is not comprehensive production readiness.
9. **Production hardening remains pending.** Review dependency/runtime support and vulnerabilities, trusted TLS ingress, security headers/CSP, cross-origin policy, resource limits, proxy-aware/distributed brute-force controls, secret rotation, observability and authorized penetration testing. Browser tests are emulation, not hardware or production load tests.
10. **Scope exclusions at that checkpoint:** Raspberry Pi/device management, Jenkins, Harbor, Infisical infrastructure, remote infrastructure changes, production deployment and Git push. Selective Azure POC integration was subsequently authorized and implemented below; copying/consolidating the entire POC project remains unnecessary.

---

# Confirmed requirements implementation update

## Decisions and current plan

This update implements the clarified scope without restarting the prior MVP or replacing its configuration database, administrative protection, session handling, UI, or deterministic rulebook.

| Requirement | Current decision/status |
| --- | --- |
| Corporate authentication | **Pending Security Team.** OAuth 2.0/OIDC are possibilities, not configured protocols. No issuer, endpoints, client registration, token-validation policy or claim/group mapping is assumed. |
| Application authorization | **Implemented at FastAPI.** A verified provider-neutral principal must have the application `administrator` role; identity verification and authorization policy are separate. |
| Local accounts | **Preserved for development/testing only.** Disabled in production unless an additional explicit exception flag is supplied after approval. |
| Production MVP AI choices | **Qwen through internal LiteLLM** and **OpenAI through the existing Azure POC integration**. Stable stored provider IDs are `litellm` and `azure_openai`. |
| Azure external inference | **Implemented but blocked by default.** No approved model/deployment catalog, credentials or external-image permission is inferred from POC files. |
| Native Ollama | **Retained, not a production MVP provider.** Explicit development/test compatibility opt-in only; never active in production. |
| Runtime settings | **Implemented.** Approved provider/model, timeout, versioned database persistence, atomic audit history and per-request snapshots; no Docker rebuild for normal setting changes. |
| Provider fallback | **Not implemented.** Errors/blocked providers never silently route images to another provider. Existing deterministic rulebook fallback rules are unchanged. |
| Secrets | **Server-only.** Resolver interface prepared for future Infisical; no Infisical infrastructure integration. |

Remaining order: obtain Security Team identity requirements; implement the approved identity adapter and session/login/logout flow; obtain Azure model/credential/egress approval; perform separately authorized synthetic live-provider acceptance; complete production ingress/kiosk/security hardening. These dependencies do not prevent continued development of protected configuration features. Production deployment remains outside this task.

## Verified POC and Qwen findings

### The POC uses Azure OpenAI, not the direct OpenAI API

Source inspected: `Backend/azure-poc/internal_api/azure_tags.py` and `app.py`. Authentication uses the `api-key` header and deployment-based `/openai/deployments/{deployment}/chat/completions?api-version=...` routing. This is distinct from corporate administrator authentication. The POC environment contains Azure settings, but values/credentials were not copied, printed, validated against Azure or treated as approval.

Only the focused client/helper module was reused as `Backend/internal_api/azure_openai.py`. The standalone POC app, frontend, Compose project, database and rulebook are retained separately under `Backend/azure-poc/` and `Frontend/azure-poc/`; its ignored environment file is `.env.azure-poc` at repository root and must not be committed. The copied `azure_tags.py` retains SHA-256 `659e130389c7715e7cdf433cf8f7f4426b0075484e17c7bd1e1fbb9f38ea77d2`.

| Component | Verified POC behavior | Main-app integration |
| --- | --- | --- |
| API client | `AzureTagsClient`, urllib, Azure deployment chat completions | Reused; runtime timeout and shared server credential resolution |
| API authentication | Azure `api-key` header | Reused server-side; no key in browser/catalog/audit |
| Model configuration | Deployment ID, endpoint, API version from server env | Selection is an explicitly allowlisted deployment ID; no default deployment/model invented |
| Image preprocessing | Central bounds `(0.20,0.15,0.80,0.85)`, JPEG quality 90 | Reused once in `/predict`; original accepted upload still stored locally |
| Prompt | POC-specific vision classification prompt, no bin decisions; includes transparent-packaging behavior | Reused, not replaced with an invented prompt; deterministic prompt-hash version recorded |
| Response parsing | JSON from `choices[0].message.content`; required classification fields/candidates | Reused validator plus shared main-app validation/normalization |
| Missing fields relative to Qwen | POC omits resin code and wireless-earbud-case evidence | Adapter supplies `unknown`, never fabricated observations |
| Error handling | `AzureTagsError`, diagnostic IDs and recursive/redacted error helpers | Reused; public errors do not expose endpoint, key, raw upstream text or diagnostics |
| Timeout | POC default 60 seconds | Saved 5–180-second runtime setting; timeout diagnostics map to the existing 504 path |
| Generation options | Temperature 0, completion cap 700, JSON-object output | Preserved constants, not exposed as unsupported generic UI settings |

Integration hardening adds a gate at both router and Azure-client transport entry, HTTPS-only server configuration, no redirects, a 2 MiB response cap, rejection of truncated/filtered completions, and explicit candidate ranking/primary-match/enum checks. The source POC module itself was not changed.

### Qwen verification boundaries

The main application still uses its existing `_post_json`, `build_model_request_payload`, normalization and rulebook code. `QWEN_API_URL` identifies the existing configured internal LiteLLM route; credentials remain server-side. The inspected backend env selects `qwen3.8:27b` and a 180-second timeout. These are **verified file values, not confirmation of live endpoint availability, model support or organizational approval**. No model-list request or real inference was sent. Production-approved models must be supplied/confirmed by the service owner through the server catalog; benchmark/source names are not a substitute for that confirmation.

LiteLLM is OpenAI-compatible at the protocol level, but this update uses the specifically requested Azure POC client for OpenAI rather than assuming Azure API-key/deployment semantics match a generic bearer-auth LiteLLM profile.

## Implemented authentication boundary

- New `authorization.py` defines `Principal`, `IdentityProvider`, `register_identity_provider()` and backend `require_admin()`. Application authorization consumes verified issuer/subject, display label, application roles and session CSRF proof, not a local `admin_users` foreign key.
- The local adapter now only verifies its own password/session mechanism. Administrator-role enforcement moved out of that adapter. Configuration APIs and Review/History call the neutral authorization layer directly.
- Audit actors now use verified `issuer:subject`, rather than browser-supplied labels or local DB relationships. Existing local reviewer IDs remain compatible; non-local subjects get a stable safe reviewer identifier derived from issuer/subject to fit the existing Review schema.
- An in-process **test identity adapter** demonstrates administrative reads/writes with **zero local account rows**, including non-administrator rejection and CSRF enforcement. It is not an implemented OAuth provider or claim mapping.
- `ECOAICLE_ENVIRONMENT` recognizes `development`, `test`, `production`; unknown values fail closed for local auth/legacy Ollama. The backend Docker image defaults to `production`. Local auth requires `ECOAICLE_LOCAL_AUTH_ENABLED=1` and, in production only, the additional `ECOAICLE_ALLOW_LOCAL_AUTH_IN_PRODUCTION=1`. That exception is a deployment control, not evidence of Security Team approval, and must not be set without it.
- Existing HttpOnly/Secure/SameSite cookies, scrypt hashing, persistent revocable sessions, CSRF, login limits, CLI provisioning and shared-token rejection are retained.
- Corporate adapter registration is a startup code seam, not an API accepting arbitrary forwarded identity headers/JWT claims. Actual corporate authentication, token verification, callback and logout behavior remain unimplemented. The current local logout endpoint explicitly refuses to pretend it can log out a non-local identity.
- Frontend protection still assumes an application server session. The approved corporate protocol must be connected to that session contract or accompanied by a reviewed frontend/proxy change; this is not claimed to be drop-in SSO.

## Implemented provider architecture and configuration

`provider_router.py` defines a shared provider interface for input preparation/completion and a runtime router. Qwen delegates to the existing transport. Azure delegates to the reused POC client, validates its classification and adapts it into the same complete classifier JSON schema. Both then enter the **same existing parser, normalizer and MappingService**. Provider-suggested bin IDs/numbers are not used for mapping.

`/predict` snapshots configuration once. Azure inputs use the POC central crop; Qwen preprocessing remains unchanged. Metadata records the actual provider, model/deployment, configuration revision and appropriate prompt version. Existing `qwen_*` latency/input field names are retained as compatibility aliases even on Azure records; renaming the historical data format is deferred.

Configuration remains on additive schema v2; no additional migration or local-account foreign key was required. Saved revisions are not overwritten at restart. Writes retain expected-version conflict checks and atomic audit insertion. UI allows selection only from server-enabled profiles/models, saves normal runtime changes without rebuilds, shows disabled Azure approval status and displays history/logout as before.

### Gate and server configuration contract

| Setting | Current behavior |
| --- | --- |
| `ECOAICLE_AI_MODELS` | Existing operator-owned internal Qwen catalog; not a live model discovery claim |
| `ECOAICLE_AZURE_MODELS` | JSON list of approved Azure deployment IDs; default empty; **not** auto-seeded from `AZURE_OPENAI_DEPLOYMENT` |
| `ECOAICLE_AZURE_INFERENCE_APPROVED` | Must be exactly `1` after real approval; default disabled; not editable through API/UI |
| `AZURE_OPENAI_ENDPOINT` | Existing POC-compatible server setting; not copied from its env and never returned to frontend |
| `AZURE_OPENAI_API_KEY` / `AZURE_OPENAI_API_KEY_FILE` | Server resolver only; missing/unreadable credentials produce sanitized unavailable status |
| `AZURE_OPENAI_API_VERSION` | Existing POC name/default `2024-08-01-preview` retained for compatibility; approved deployment/API compatibility still unverified |
| `QWEN_API_KEY` / `QWEN_API_KEY_FILE` | Existing key supported through the server resolver; Qwen inference boot-time key changes still require restart |
| `ECOAICLE_ENABLE_LEGACY_OLLAMA` | `1` enables retained compatibility only in development/test; never production |
| Provider/model/timeout | Existing SQLite runtime revisions; subsequent scans use saved settings without image rebuild |

`server_credentials.py` supplies the `SecretResolver` protocol and environment/read-only mounted-file adapter. A future Infisical adapter can replace the resolver without moving secrets into configuration records or UI. No Infisical server/project/auth details were invented or provisioned.

Blocked Azure activation/probes return controlled errors before networking. If approval is revoked after an Azure revision was saved, inference is blocked; authenticated configuration access remains available to select Qwen explicitly. A previously saved legacy Ollama revision also remains readable for administrative recovery, but cannot run when legacy transport is disabled. No automatic migration/fallback selects a different provider.

### Connectivity testing is provider-specific and explicit

- Qwen/LiteLLM: existing bounded metadata GET `/models`; selected model must be listed.
- Azure: the **existing verified chat-completions endpoint**, with a small **synthetic text-only JSON probe**. No new speculative Azure metadata endpoint was invented. This probe may incur token cost, never sends an image, is capped at 10 seconds and is subject to the **same external approval gate**. It proves text chat access, not vision/schema accuracy.
- UI says `Test connection (no images)` and explains the distinction. There is no automatic probe on startup/page load or automatic provider fallback. `/health` reports the persisted active provider/model and local configuration health only, not provider readiness; it never contacts an AI service.
- Probe outcome, stable actor and denied-approval reason are audited without credentials/endpoints. All development tests mocked network transport; no real probe was executed.

## Current verification results — December 9, 2026

| Check | Result / evidence |
| --- | --- |
| Backend regression/integration | **153 passed**: `.venv/bin/python -m unittest discover -s internal_api/tests` |
| Frontend library/proxy regression | **50 passed**: `npm --prefix Frontend test` |
| Next.js production build | **Passed**: `npm --prefix Frontend run build`; existing Scan History CSS warnings remain |
| Isolated browser integration | **70 passed**: desktop/mobile Chromium; `.venv/bin/python internal_api/scripts/run_back_office_e2e.py` |
| Real isolated backend process restart | **Passed**: saved configuration/version and session persisted |
| Source POC preservation | Source module hash unchanged; no POC source/env/Compose edits |
| Whitespace review | `git diff --check` passed |

New backend tests cover: provider-neutral authorization without local accounts; authenticated non-admin denial; production local-auth guard; two-provider catalog; explicit Azure allowlist/gate; denial before network; gate revocation and explicit recovery; existing Azure API-key/prompt/timeout payload; matching Qwen/Azure normalized results; ignoring model-proposed bins; synthetic text-only health; POC central crop and deterministic paper-bin mapping through the real shared pipeline; persisted provider/version/prompt provenance; invalid enums/ranking/types; timeout/redaction/truncation/response bounds; inactive legacy recovery; server-side resolver/mounted secrets. Synthetic deployment IDs, endpoints, credentials and identity values in tests are fixtures only, never organizational approvals.

Browser coverage adds a mocked Azure provider/model/timeout selection + connectivity/save flow and verifies that the real default Azure option remains disabled. Mock UI approval does not enable the backend gate. The runner sets external approval off, blocks both urllib transports in its isolated backend, uses only generated private test credentials/storage and stops its own processes. Latest retained artifacts: `/tmp/ecoaicle-back-office-e2e-5_i2sm1b/browser/`. Prior working-tree changes and tracked report artifacts were preserved/restored.

**Untested:** real LiteLLM availability/supported models, Azure credentials/deployment/API compatibility, real Azure text/vision calls, classification accuracy against a live provider, corporate OAuth/OIDC and logout, Docker image build, production ingress/network/secret infrastructure. No real image was transmitted externally, no live persistence was intentionally changed, no deployment/push or remote service change occurred.

## Incremental files and local execution notes

New in this continuation:
- `internal_api/authorization.py`, `web_security.py`: neutral identity/authorization and shared Origin policy.
- `internal_api/azure_openai.py`: selective POC client/prompt/preprocessor/parser reuse with explicit safety additions.
- `internal_api/provider_router.py`, `provider_policy.py`, `server_credentials.py`: routing, server policy/approval, future secret resolver seam.
- `internal_api/tests/test_provider_integration.py`, `Frontend/e2e/provider-selection.spec.js`: mocked/synthetic integration coverage.

Updated existing MVP files: `internal_api/admin_auth.py`, `ai_configuration.py`, `back_office.py`, `app.py`, `Dockerfile`, `tests/test_back_office.py`, `tests/test_proxy_access.py`, `scripts/run_back_office_e2e.py`; `Frontend/app/back-office/page.js`, `Frontend/e2e/back-office.spec.js`, `Frontend/e2e/README.md`; this audit document. Existing source/rulebook/schema work and unrelated working-tree changes remain in place. No new database migration was necessary.

The earlier local execution commands remain applicable with this explicit development setting:

```sh
export ECOAICLE_ENVIRONMENT=development
export ECOAICLE_LOCAL_AUTH_ENABLED=1
# Keep the isolated DB/storage and exact ADMIN_ORIGIN from the prior instructions.
# Leave Azure approval OFF and its catalog empty until real approvals are supplied.
export ECOAICLE_AZURE_INFERENCE_APPROVED=0
export ECOAICLE_AZURE_MODELS='[]'
```

For internal Docker development, explicitly set `ECOAICLE_ENVIRONMENT=development` in the private development backend environment rather than enabling the production local-auth exception. The image defaults to production, where local login is closed. No container was rebuilt/restarted here. Only opt into legacy Ollama if intentionally running old development/offline tooling; it is not a production provider choice. Do not edit live SQL to replace saved selections: use an authenticated, versioned configuration save.

Do not set a real Azure deployment/key/approval flag merely to run tests. The supplied test suites inject synthetic profiles and mock network clients; the E2E runner disables external inference entirely. Infrastructure profile/catalog/credential changes are server-managed and may require restart; normal persisted provider/model/timeout changes do not require image rebuilding.

## Remaining dependencies and production blockers

1. **Security Team identity contract:** exact provider/protocol, issuer/audience/client registration, token validation and key rotation, trusted group/role mapping, MFA/session/callback/logout policies. Implement only after confirmed; application authorization is already independent of local users.
2. **Actual Azure authorization:** approved deployment/model/API version, securely supplied credentials/endpoint, permission for external image/data transmission and applicable data-retention/residency controls. The server gate represents a deployment control, not proof these approvals exist. It remains off in all executed application tests except explicitly mocked unit fixtures.
3. **Internal Qwen owner confirmation:** exact active endpoint/model allowlist and availability. Files and old benchmarks do not establish live support. Retain approved internal LiteLLM as the current operational route; no new infrastructure is assumed.
4. **Authorized acceptance:** mocked contract and deterministic mapping tests do not establish AI accuracy. The POC prompt/crop differ from Qwen; use a separately approved synthetic regression corpus against actual approved providers before release.
5. **Production hardening:** corporate-session integration, trusted TLS ingress, resource/rate/concurrency limits, session/security monitoring, credential rotation, audit protection, SQLite/storage backup/restore and readiness. Existing JSONL/SQLite dual-write limitations remain.
6. **Kiosk access policy:** administrator authentication deliberately does not protect ordinary `/predict`/`/api/classify` scans. Production needs a separately approved kiosk/network authorization, image privacy, request/cost abuse-control and egress policy.
7. **Out of scope unchanged:** Raspberry Pi/device management/remote hardware, actual OAuth registration, Jenkins, Harbor, Infisical infrastructure, remote changes, production deployment and Git push. Corporate authentication is prepared for integration, not claimed implemented.

## Corporate OAuth request — latest implementation and security gate

This section supersedes earlier local-login UI and production-exception instructions. **The corporate OAuth flow is NOT implemented or verified.** No Security Team specification, registration, or official protocol examples were found in the repository or supplied with this task. OAuth is not assumed to be OpenID Connect.

### Implemented

- `/login` now displays the existing EcoAICle logo, Administration Portal title, one Corporate SSO button, loading state, accessible error feedback and application color/radius tokens. No username/password fields or local fallback exist on the standard page.
- Browser `POST /api/auth/login` is no longer exposed by the Next.js auth proxy. The existing backend `POST /auth/login` and interactive provisioning CLI remain isolated, explicitly enabled development/test mechanisms only.
- Local authentication is now always disabled in production, even if the former `ECOAICLE_ALLOW_LOCAL_AUTH_IN_PRODUCTION=1` exception is set. That obsolete variable no longer enables authentication.
- `internal_api/corporate_auth.py` defines a trusted startup-only corporate flow adapter seam and RFC 7636 S256/state primitives. These primitives are NOT a complete callback/transaction implementation. Existing `authorization.IdentityProvider` remains the verified-session boundary and `require_admin` still enforces roles and mutation CSRF.
- Backend `POST /auth/sso-start` checks the exact application origin. Backend `GET /auth/sso-callback` accepts no identity or tokens itself. Both return no-store HTTP 503 `corporate_auth_not_configured` with no session cookie or redirect until a reviewed adapter is installed. Next.js exposes corresponding `/api/auth/sso-start` and `/api/auth/sso-callback` paths. These are application scaffolding paths, NOT registered redirect URIs.
- Non-local logout delegates to the trusted corporate adapter, failing closed if absent; existing local session revocation remains unchanged. This is NOT a corporate logout implementation.
- No protocol adapter is registered by this change. No authorization-server URL, client, secret, scope, issuer, role map, callback registration or environment-variable names were invented. SSO remains unavailable regardless of arbitrary corporate environment variables.
- No AI integration, rulebook, runtime configuration, existing database schema/records, kiosk access policy or shared backend authorization was changed. No migrations were added. Local and mocked browser tests use private temporary data only.

### Required Security Team inputs — Blocked

Supply the official Authorization Code + PKCE specification and examples covering:

1. Exact authorization/token endpoints, permitted response modes and parameters, required PKCE method, scopes and any resource/audience fields.
2. Actual application registration/client ID, client authentication method, securely provisioned secret if required, and exact registered browser callback URI(s). Do not send secrets in repository files or chat.
3. Token type/validation or introspection rules, expiry/revocation behavior, trusted identity retrieval endpoint and subject semantics. Supply issuer/JWKS/ID-token requirements only if the specification actually uses them; OAuth alone is not identity verification.
4. Exact application-access permission and administrator mapping, unauthorized-user behavior, and any tenant/group restrictions. Never infer administrator rights merely from successful token exchange.
5. Corporate logout/revocation endpoints, parameters, permitted post-logout destinations, session lifetimes and renewal policy.

Endpoint/profile/credential configuration must remain server-side behind the existing secret-resolver boundary; a corporate secret reference can be added to the resolver only after its actual requirement is known. No corporate secret names or Infisical infrastructure were fabricated.

The reviewed adapter must atomically consume a short-lived, single-use, browser-bound state/PKCE transaction; reject missing/mismatched/replayed state before code exchange; follow the documented token/identity verification and permission rules; then create a durable, revocable opaque application session with HttpOnly/Secure cookies and CSRF protection. Store OAuth tokens only server-side if the approved flow requires retention. Redirect callback success only to `/back-office`, never to caller-provided URLs. The callback proxy still needs protocol-specific cookie/response-mode/redirect handling once the official contract is available; the existing JSON proxy must not be claimed a working redirect callback. Trusted adapter registration alone does not implement these obligations.

### Actual tests

- **Verified:** backend `python -m unittest discover -s internal_api/tests`: **157 passed**. New tests cover the RFC 7636 S256 vector, random verifier/state generation, state-comparison rejection, origin rejection, missing-adapter start/callback HTTP 503, no cookies/redirects and no-store headers. Existing permission, CSRF, local logout, provider and rulebook regression tests remain passing. Production local-auth override rejection is tested.
- **Verified:** frontend `npm --prefix Frontend test`: **50 passed**.
- **Verified:** frontend `npm --prefix Frontend run build`: passed.
- **Verified:** isolated offline browser runner: **72 passed**, desktop and mobile Chromium. Covers single-button/no-input/logo login, unavailable-SSO error, removed web local-login route, protected pages/APIs, isolated development session save/history/logout, scan history/review/kiosk regressions. Also verifies configuration and development-session persistence across a real isolated backend process restart. AI networking is blocked by the runner.
- The initial browser attempt timed out after failures: the new error selector matched Next.js's route announcer too, and the logout test revoked a shared fixture session. Tests were corrected to scope the error and create an independent backend development session for logout; the full rerun passed. No corporate identity was mocked as successfully verified by these tests.
- **Blocked / Not Tested:** real or contract-faithful mocked authorization URL construction, browser-bound transaction/replay handling, corporate callback success, token exchange/validation, corporate identity retrieval/permission mapping, corporate-session creation, corporate logout and actual corporate E2E login. Implementing fake endpoints or guessed claims to make such tests pass would violate the specification requirement.

### Files and execution status

Created `internal_api/corporate_auth.py`, `internal_api/tests/test_corporate_auth.py`, `Frontend/app/login/login.module.css`. Modified `internal_api/admin_auth.py`, `internal_api/back_office.py`, `internal_api/tests/test_provider_integration.py`, `Frontend/app/login/page.js`, `Frontend/app/api/auth/[action]/route.js`, `Frontend/e2e/back-office.spec.js`, and this report. Other pre-existing working-tree changes were retained.

Only the earlier isolated development processes on ports 3102/8101 were stopped before rebuilding their shared checkout artifacts. They were not restarted automatically. Existing Docker services on port 3002 were not rebuilt, restarted or deployed. Use the previously prepared development control command to restart if needed; the standard login page will intentionally report SSO unavailable, not offer local credentials. No secrets, corporate or AI network calls, production deployment, infrastructure changes, database migration or Git push occurred.


