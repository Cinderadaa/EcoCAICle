# Environment and configuration reference

[Documentation index](README.md)

## Precedence and lifecycle

1. Backend `app.py` reads ignored repository-root `.env` with `override=False`; existing process environment wins. Containers receive only the root Compose's explicit per-service allowlist.
2. Frontend `next.config.js` reads root `.env` with `node:util.parseEnv` and copies only frontend-safe keys that are not already set. It does not expose backend secrets through Next's `env` object.
3. SQLite saved AI configuration overrides AI bootstrap defaults. Published mapping snapshots override JSON bootstrap. Environment still controls catalog, endpoints/credentials, approval gates and trusted deployment location.
4. Provider/model/timeout are snapshotted per prediction. Published mapping reloads per scan. Import-time Qwen settings, feature flags, startup storage/location settings and environment changes generally require controlled restart; browser `NEXT_PUBLIC_*` values can require rebuild.
5. Production backend configuration comes from Infisical **inside the backend container** at start (see [Infisical runtime injection](#infisical-runtime-injection-backend)). Values Infisical injects override values already in the container environment, including Compose and `docker run -e` values. The frontend does not use Infisical. Do not pass the whole `.env` or a full Infisical export to either container.

Both spellings are intentional: `ECOAICLE_*` and legacy `ECOCAICLE_*` exist. Use the exact names below.

## Confirmed public URLs and registered callbacks

The following URLs are confirmed by the project owner. Registration confirmation is **not** verification of live DNS, TLS, proxy routing, provider connectivity or a successful login.

| Environment | Public base URL / `ECOAICLE_ADMIN_ORIGIN` | Registered `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI` |
|---|---|---|
| Production | `https://ecocaicle.appclouddd.com` | `https://ecocaicle.appclouddd.com/auth/callback` |
| Local development | `http://localhost:3002` | `http://localhost:3002/auth/callback` |

Supply the appropriate values through deployment environment configuration, not new URL literals in application logic:

```dotenv
# Production public URL configuration (not evidence of live connectivity)
ECOAICLE_ENVIRONMENT=production
ECOAICLE_ADMIN_ORIGIN=https://ecocaicle.appclouddd.com
ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=https://ecocaicle.appclouddd.com/auth/callback
```

```dotenv
# Local development public URL configuration
ECOAICLE_ENVIRONMENT=development
ECOAICLE_ADMIN_ORIGIN=http://localhost:3002
ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=http://localhost:3002/auth/callback
```

These snippets omit credentials and client identifiers. `MODEL_BASE_URL` is the **private backend address**, not the public production base URL; keep `http://backend:8001` in Compose or `http://127.0.0.1:8001` for local processes. No new public-base environment variable is implemented or required here. Current source requires the callback to equal the server-configured Origin plus `/auth/callback`, requires HTTPS in production and limits development origins to loopback; see [authentication](authentication-security.md). Public URLs are not inferred from request or forwarded headers.

## Infisical runtime injection (backend)

The backend image includes a pinned, checksum-verified Infisical CLI. On start, the container decides by whether `INFISICAL_UNIVERSAL_AUTH_CLIENT_ID` is set:

- **Unset:** `uvicorn` starts directly with the environment it received. This is the local development and test path, and the root Compose default.
- **Set:** the container logs in with universal-auth, removes the client secret from its environment, then runs `infisical run -- uvicorn …` for `INFISICAL_PROJECT_ID` / `INFISICAL_ENV`. The access token and client ID are removed from the application environment before `uvicorn` starts. Login or fetch failure stops the container; it does not fall back to image defaults.

| Variable | Default / purpose |
|---|---|
| `INFISICAL_UNIVERSAL_AUTH_CLIENT_ID` | Unset; machine identity client ID; enables Infisical injection |
| `INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET` | Unset; **secret**; machine identity client secret; required when client ID is set |
| `INFISICAL_DOMAIN` | Image `https://env-rd.boonrawd.co.th`; the container must reach it over HTTPS at start |
| `INFISICAL_PROJECT_ID` | Image default set in `Backend/Dockerfile`; owner must confirm it is the EcoAICle project |
| `INFISICAL_ENV` | Image `prod`; deployment pipeline passes `prod` for Production and `staging` for Staging |
| `INFISICAL_DISABLE_TELEMETRY` | Image `1` |

The Infisical environment must hold every backend value below that a deployment needs, in particular `ECOAICLE_ENVIRONMENT`, `ECOAICLE_ADMIN_ORIGIN`, `ECOAICLE_CORPORATE_OAUTH_*`, `QWEN_API_KEY` and `AZURE_OPENAI_*`. The image no longer sets `QWEN_PROVIDER`, `QWEN_MODEL` or `QWEN_TIMEOUT_SECONDS`; when neither Infisical nor the runtime sets them, the source defaults below apply. The image keeps `ECOAICLE_ENVIRONMENT=production` as a fail-safe default.

Delivery of the machine identity:

- `Deploy-Jenkinsfile` reads the Jenkins *Username with password* credential `INFISICAL_MACHINE_IDENTITY` (username = client ID, password = client secret) for both Production and Staging. It writes the client ID and secret into a private, temporary env file on the host for `docker run --env-file`, and deletes it after the run. The former `eco3env` Jenkins secret file is no longer used.
- Root Compose passes `INFISICAL_UNIVERSAL_AUTH_CLIENT_ID` / `_SECRET` to the backend only when they are set in its env file. The gated `ci/deploy-v3.sh` (not called by any Jenkinsfile) still renders the host `.env` with the host-side Infisical hook; that path is unchanged.

None of this has been verified against a live Infisical project or deployment.

## Backend variables

Defaults here are source defaults unless Compose behavior is explicitly noted. No effective runtime values are disclosed.

| Variable | Default / purpose |
|---|---|
| `ECOAICLE_ENVIRONMENT` | Source development fallback; backend Docker production; Compose development fallback; OAuth supports development/production exact callback profiles |
| `ECOAICLE_DATABASE_PATH` | XDG/home data path; Compose `/var/lib/ecoaicle/sqlite/ecoaicle.sqlite3` |
| `XDG_DATA_HOME` | Optional base for default SQLite path when explicit path absent; not passed by root Compose |
| `ECOAICLE_STORAGE_ROOT` | `/tmp/ecoaicle-phase4-data`; Compose `/var/lib/ecoaicle/phase4`; must be outside source |
| `ECOAICLE_MAX_IMAGE_BYTES` | 10485760; positive integer ≤104857600; frontend still limits upload file to 10 MiB |
| `ECOAICLE_RETENTION_DAYS` | Unset; nonnegative advisory value only; **not injected by current root Compose and no deletion job** |
| `ECOCAICLE_LOCATION_ID` | `ICT-001`; trusted deployment location; also frontend error-envelope metadata |
| `ECOCAICLE_MAPPING_CONFIG_DIR` | `Backend/internal_api/config/locations` module-relative default; Compose `/app/Backend/internal_api/config/locations`; bootstrap/import directory |
| `ECOCAICLE_PROMPT_VERSION` | `qwen-waste-classification-v13`; Qwen version label, not prompt text |
| `ECOCAICLE_SCAN_TRACE` | Off unless `1`; suppressed in production |
| `ECOAICLE_SCAN_HISTORY_ENABLED` | Off unless `1`; Compose defaults `1`; backend and frontend must agree |
| `ECOAICLE_LOCAL_AUTH_ENABLED` | Off unless `1` in development/test; root Compose fixed `0` |
| `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS` | Production defaults to fail closed when SQLite is below v4; root Compose fixes `0`; set to `1` only for a separately approved migration after a verified backup |
| `ECOAICLE_ADMIN_ORIGIN` | Compose **required**; production `https://ecocaicle.appclouddd.com`, development/source default `http://localhost:3002`; exact public Origin, no path/query |
| `ECOAICLE_CORPORATE_OAUTH_CLIENT_ID` | No default; Compose **required**; owner-issued non-secret registration identifier, do not invent |
| `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI` | Compose **required**; registered production `https://ecocaicle.appclouddd.com/auth/callback` or development `http://localhost:3002/auth/callback`; must match environment ([SSO contract](authentication-security.md)) |

## AI variables (backend only)

| Variable | Default / purpose |
|---|---|
| `QWEN_PROVIDER` | `litellm`; bootstrap only after first saved AI revision |
| `QWEN_MODEL` | `qwen3.8:27b`; bootstrap/catalog fallback |
| `QWEN_TIMEOUT_SECONDS` | `60`; integer 5–180; saved runtime settings can differ |
| `QWEN_API_URL` | Checked-in internal HTTPS LiteLLM base; see [AI providers](ai-providers.md); endpoint not owner-verified by this task |
| `QWEN_API_KEY` | Server secret, optional Bearer credential for internal route |
| `QWEN_API_KEY_FILE` | Optional server-readable secret file; takes precedence over inline key |
| `QWEN_CA_BUNDLE` | Unset; optional CA bundle path inside backend; also used by Azure adapter connection context |
| `QWEN_MAX_IMAGE_SIDE` | `1024`; Qwen-only longest-edge downscale |
| `QWEN_TRAY_CROP` | Empty; optional `x1,y1,x2,y2` pixel crop; Qwen-only |
| `ECOAICLE_AI_MODELS` | If unset, internal provider/model fallback; JSON object for `litellm`/gated `ollama_native` only |
| `ECOAICLE_AZURE_MODELS` | `[]`; JSON array of exact owner-approved Azure deployment names |
| `ECOAICLE_AZURE_INFERENCE_APPROVED` | Off unless exactly `1`; Compose `0`; gate applies to Azure save/probe/inference |
| `AZURE_OPENAI_ENDPOINT` | Empty; owner-approved HTTPS resource endpoint, no userinfo/query/fragment |
| `AZURE_OPENAI_API_KEY` | Secret, required for approved Azure use |
| `AZURE_OPENAI_API_KEY_FILE` | Optional file source, precedence over inline key |
| `AZURE_OPENAI_API_VERSION` | `2024-08-01-preview`; verify compatibility with selected external deployment |
| `ECOAICLE_ENABLE_LEGACY_OLLAMA` | Off unless `1` in development/test; root Compose fixed `0` |
| `OLLAMA_BASE_URL` | `http://127.0.0.1:11434`; development native transport only; not injected by root Compose |

`server_credentials.py` only resolves Qwen/Azure key names; `_FILE` reads at most 16384 characters and trims whitespace. An empty file does not fall back to the inline value. Qwen key is captured at import; Azure profile resolves its key when used. No OAuth client-secret variable is consumed by the implemented PKCE adapter.

**File-path caveat:** current Compose passes `_FILE` and CA paths but defines no bind/secret mount for these files. A host-side renderer writing a file does not make it readable inside a container, and Infisical runtime injection delivers values as environment variables, not files. Confirm an approved mounting mechanism or use approved environment delivery; do not claim file-based production integration is complete.

## Frontend variables

| Variable | Behavior |
|---|---|
| `MODEL_BASE_URL` | Server-only private backend base, default `http://127.0.0.1:8001`; Compose `http://backend:8001` |
| `ECOAICLE_ENVIRONMENT` | Runtime mode, safe root-file allowlist |
| `ECOAICLE_LOCAL_AUTH_ENABLED` | Safe allowlist compatibility flag; Compose `0`; not an authorization bypass |
| `ECOAICLE_SCAN_HISTORY_ENABLED` | Exact `1` enables history proxy/pages |
| `ECOCAICLE_LOCATION_ID` | Proxy error location metadata, default `ICT-001`; keep aligned with backend |
| `NEXT_PUBLIC_LOW_CONFIDENCE_THRESHOLD` | UI helper preference, default 0.85 where used; not backend confidence policy |
| `NEXT_PUBLIC_LIQUID_DISPOSAL_GUIDANCE` | Optional UI guidance text |
| `NODE_ENV` | Next dev/build mode; Compose production |
| `NEXT_TELEMETRY_DISABLED` | Docker/Compose `1` |
| `PORT`, `HOSTNAME` | Frontend image sets 3002/0.0.0.0; start command explicitly binds these values |

Next normally compiles client `NEXT_PUBLIC_*` references at build time. The Docker build does not forward runtime root `.env` or public-setting build args; setting them only in Compose may not change shipped client bundles. Verify the actual built behavior before promising runtime customization.

## Compose/build/deployment variables

| Variable | Purpose |
|---|---|
| `BACKEND_IMAGE`, `FRONTEND_IMAGE` | Local defaults `ecoalcle_rada-backend`/`ecoalcle_rada-frontend`; production sets immutable release tags |
| `BACKEND_DATA_VOLUME`, `SQLITE_DATA_VOLUME` | Compose only; **required**, separately owner-provisioned external volume names. `Deploy-Jenkinsfile` does not use Compose and mounts named volumes `<prefix>-backend-data` / `<prefix>-sqlite-data` (`eco3` or `eco3-uat`) |
| `OCI_VERSION`, `OCI_REVISION` | Build args/labels; local/unknown defaults. `Build-jenkinsfile` does not pass them, so pipeline images carry the defaults |
| `BUILD_ENV` | `Build-jenkinsfile` parameter; `Production` selects image prefix `eco3`, anything else `eco3-uat` |
| `DEPLOY_ENV` | `Deploy-Jenkinsfile` parameter; `Production` selects host, prefix, domain and `INFISICAL_ENV=prod`, anything else Staging |
| `BUILD_NUMBER` | Jenkins build number; `Build-jenkinsfile` tags images `:<BUILD_NUMBER>` and `:latest` |
| `COMPOSE_DISABLE_ENV_FILE` | Set to `1` by `ci/deploy-v3.sh` while explicitly supplying protected `--env-file`; not used by the Jenkinsfiles |
| `ECOAICLE_RELEASE_REPOSITORY`, `ECOAICLE_RELEASE_REGISTRY`, `ECOAICLE_RELEASE_BRANCH`, `SOURCE_BRANCH`, `RUN_PLAYWRIGHT` | Inputs of the gated `ci/release.py` tooling; **no checked-in Jenkinsfile passes them** |

Pipeline parameters and host prerequisites are documented in [deployment](deployment.md). `PLAYWRIGHT_*`, `ECOAICLE_E2E_*`, `ECOAICLE_TEST_ARTIFACTS`, and `PYTHON_DOTENV_DISABLED` are test-runner controls, not production credentials or configuration contracts.

## Secret-handling rules

- Never print `.env`, cookies, PKCE verifiers, provider bodies, `docker inspect` environment or raw `docker compose config` to shared logs.
- Keep only placeholders in docs; root `.env` is ignored and private. Do not create frontend/backend duplicate secret files.
- Frontend must receive no AI keys, provider secret files, Infisical machine identity or full Infisical export.
- Infisical client secrets live only in Jenkins credentials or the protected host env file. Never put them in the image, `docker run -e` command lines or build args. Grant the machine identity read-only access. `INFISICAL_MACHINE_IDENTITY` is shared by Production and Staging; use separate identities if staging must not be able to read production secrets.
- Mounted key/CA paths must be readable by the backend non-root user; volumes/files must retain least privilege.
- Rotation requires owner procedures and, for import-time settings, a restart; test-only fake credentials must never reach a deployment.
