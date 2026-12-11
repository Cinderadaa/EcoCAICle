# Deployment path

**Status: NOT AUTHORIZED / NOT VERIFIED.** This documents what the checked-in `Build-jenkinsfile` and `Deploy-Jenkinsfile` do. It is not evidence that Jenkins, Harbor, Infisical, SSO, volumes, proxy/TLS, or a production host are configured correctly. The old Phase 1–3 runbook is archived at [`archive/deployment.md`](archive/deployment.md) and must not be used.

## Confirmed public URLs and environment configuration

| Environment | Public base URL | Registered OAuth callback |
|---|---|---|
| Production | `https://ecocaicle.appclouddd.com` | `https://ecocaicle.appclouddd.com/auth/callback` |
| Staging | `https://ecoaicle-uat.appclouddd.com` (from `Deploy-Jenkinsfile`) | Not confirmed by the project owner |
| Local development | `http://localhost:3002` | `http://localhost:3002/auth/callback` |

The project owner confirms the production and local URLs and callback registrations. **Live connectivity remains unverified:** registration does not prove DNS, TLS, reverse-proxy routing, provider reachability or successful corporate login.

Provide production settings through the Infisical `prod` environment (see [backend configuration delivery](#backend-configuration-delivery-infisical)), not application URL literals:

```dotenv
ECOAICLE_ENVIRONMENT=production
ECOAICLE_ADMIN_ORIGIN=https://ecocaicle.appclouddd.com
ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=https://ecocaicle.appclouddd.com/auth/callback
```

For local development, use `ECOAICLE_ENVIRONMENT=development`, `ECOAICLE_ADMIN_ORIGIN=http://localhost:3002` and `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=http://localhost:3002/auth/callback`. Client registration identifiers and credentials are deliberately omitted.

On the deployment host, the `nginx-proxy` container routes the public domain, including `/auth/callback`, to the frontend container on port 3002, and obtains TLS certificates through Let's Encrypt (`VIRTUAL_HOST` / `LETSENCRYPT_HOST`). The proxy must preserve cookies and Origin. The backend has no `VIRTUAL_HOST`, so the proxy does not publish it. The frontend reaches it on the `nginx-proxy` Docker network at `MODEL_BASE_URL=http://<prefix>.backend:8001`; do not replace that with the public base URL. The application validates the configured callback against the server-configured public Origin plus `/auth/callback`, requires HTTPS in production and limits development to loopback. Do not mix a production callback with development mode or localhost Origin. See [configuration](configuration.md#confirmed-public-urls-and-registered-callbacks).

```mermaid
flowchart LR
  Browser[Browser] -->|"https://ecocaicle.appclouddd.com"| Edge["nginx-proxy + Let's Encrypt<br/>Live connectivity unverified"]
  Edge -->|"VIRTUAL_PORT 3002"| Front[Next.js frontend]
  Local[Local browser] -->|"http://localhost:3002"| Front
  Front -->|"Private MODEL_BASE_URL<br/>nginx-proxy network"| API[FastAPI backend]
  Provider[External OAuth provider] -->|"Registered: https://ecocaicle.appclouddd.com/auth/callback"| Edge
  Provider -->|"Registered: http://localhost:3002/auth/callback"| Front
```

After a separately approved deployment, verify DNS/TLS, exact callback routing, Secure cookie handling, Origin/CSRF enforcement and end-to-end login/logout. Do not infer success from registration or container health alone.

## Backend configuration delivery (Infisical)

Infisical is the source of truth for backend configuration. The backend image carries a pinned, checksum-verified Infisical CLI. When the container receives a machine identity (`INFISICAL_UNIVERSAL_AUTH_CLIENT_ID` / `_SECRET`), it logs in, fetches `INFISICAL_ENV` from `INFISICAL_PROJECT_ID` at `INFISICAL_DOMAIN`, and starts `uvicorn` with those values. The machine identity is removed from the application environment first. Without a client ID it starts `uvicorn` with the environment it received. Variables and defaults are in [configuration](configuration.md#infisical-runtime-injection-backend).

```mermaid
flowchart LR
  Jenkins["Jenkins credential<br/>INFISICAL_MACHINE_IDENTITY"] -->|"temporary private env file"| Host[Deployment host]
  Host -->|"docker run --env-file"| API[Backend container]
  API -->|"universal-auth login + fetch<br/>HTTPS at start"| Infisical["Infisical<br/>env-rd.boonrawd.co.th"]
  API -->|"env -u token/client id"| App[uvicorn]
```

- `Deploy-Jenkinsfile` reads the Jenkins *Username with password* credential `INFISICAL_MACHINE_IDENTITY` (username = client ID, password = client secret) for both Production and Staging, so that one identity must be able to read both the `prod` and `staging` environments. It copies the client ID and secret to the host as a `0600` env file, runs the backend with `-e INFISICAL_ENV=prod` or `staging`, and deletes the file on the agent and the host afterwards. It no longer uploads the former `eco3env` secret file.
- Values Infisical injects override values set by `docker run -e` or Compose. The frontend container receives no Infisical identity.

Host and network prerequisites: the backend container must reach `https://env-rd.boonrawd.co.th` at every start. A login or fetch failure stops the container, so the restart policy retries; it does not fall back to image defaults. Keep `eco3env` until a deployment through Infisical is verified, then retire it.

## Release build (`Build-jenkinsfile`)

Declarative pipeline with one parameter, `BUILD_ENV` (`Production`; any other value means `Staging`).

| Step | What it does |
|---|---|
| Pull Git | Sets `git config --global http.sslVerify false` on the agent, then checks out `*/main` from `https://git.boonrawd.co.th/boonrawd-domain/brb_ecocaicle_v2/ecocaicle-v.3.git` with credential `TING_BRB_NEW_GIT_WITH_TOKEN` |
| Build image | `docker build` of `Backend` and `Frontend` as `<prefix>.backend` / `<prefix>.frontend`; prefix `eco3` (Production) or `eco3-uat` (Staging). No build args are passed |
| Push image | Logs in to `ict-harbor.boonrawd.co.th` with `REBOTT_HARBOR_REGISTRY` and pushes `ict-harbor.boonrawd.co.th/rd/<name>:<BUILD_NUMBER>` and `:latest` |
| Notify User | Production only: posts the result to Teams with `TEAMS_NOTIFY_TOKEN_APPCLOUD_SRV`; failures in build/push also notify |

The pipeline does not run tests, E2E, image verification or `ci/release.py`, and archives no release manifest. Because `OCI_VERSION` / `OCI_REVISION` are not passed, images carry the labels `local` / `unknown`. The agent needs Docker with BuildKit and outbound access to `github.com`: the backend build downloads the Infisical CLI release from there.

## Deployment (`Deploy-Jenkinsfile`)

Scripted pipeline with one parameter, `DEPLOY_ENV` (`Production`; any other value means `Staging`).

| Environment | Host | Image prefix | Frontend domain |
|---|---|---|---|
| Production | `10.7.2.129` | `eco3` | `ecocaicle.appclouddd.com` |
| Staging | `10.7.2.148` | `eco3-uat` | `ecoaicle-uat.appclouddd.com` |

Credentials: `APPCLOUDDD_SERVER` (SSH user/password), `REBOTT_HARBOR_REGISTRY` (Harbor pull), `INFISICAL_MACHINE_IDENTITY` (Infisical machine identity) and `TEAMS_NOTIFY_TOKEN_APPCLOUD_SRV` (Production notification).

Over SSH, the job:

1. Logs in to Harbor and pulls `<prefix>.backend:latest` and `<prefix>.frontend:latest`.
2. Stops and removes the running frontend and backend containers. The service is down until the new containers are healthy.
3. Copies the Infisical machine identity to `.<prefix>-deploy/backend.env` (`0600`).
4. Starts the backend on the `nginx-proxy` network with `ECOAICLE_LOCAL_AUTH_ENABLED=0`, `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=0`, the SQLite and storage paths, and named volumes `<prefix>-backend-data` and `<prefix>-sqlite-data`.
5. Starts the frontend on the same network with `MODEL_BASE_URL`, `ECOAICLE_ENVIRONMENT=production`, `ECOAICLE_LOCAL_AUTH_ENABLED=0`, and the `nginx-proxy` / Let's Encrypt variables.
6. Removes dangling images of both repositories, notifies Teams for Production, and always deletes `.<prefix>-deploy` on the host.

Both containers run with `--security-opt no-new-privileges:true`, `--cap-drop ALL` and `--restart unless-stopped`.

### Known gaps in the current pipelines

- Deploys pull the mutable `:latest` tag, so the deployed image is whichever build pushed last for that prefix. It cannot be tied to a build number or revision, and rollback means re-tagging in Harbor.
- There is no schema/integrity preflight, no published-mapping check and no OCI label check before the containers are replaced. `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=0` still makes the backend refuse a database below schema v4 at startup, but only after the old containers are already removed.
- `remote.allowAnyHosts = true` skips SSH host key verification.
- The Harbor password is interpolated into the remote command line, so it can appear in the host's process list or shell history.
- `http.sslVerify false` is set globally on the build agent, which affects every later Git operation on that agent.
- The frontend container is not given `ECOAICLE_SCAN_HISTORY_ENABLED` or `ECOCAICLE_LOCATION_ID`. History pages therefore stay off, and error metadata uses `ICT-001`, whatever the backend receives from Infisical.

### Unused gated tooling in `ci/`

`ci/release.py`, `ci/verify_images.py`, `ci/verify_release_images.py`, `ci/security_audit.py`, `ci/migrate-v4.py` and `ci/deploy-v3.sh` implement a stricter path: immutable `b<build>-<full-sha>` tags, a `release.json` digest manifest, deploys by digest through root Compose, and a read-only schema preflight. **No checked-in Jenkinsfile calls them.** `ci/deploy-v3.sh` also still expects the host-side Infisical render hook and a private root `.env`. Wiring these into the pipelines would close most of the gaps above, but that needs owner approval.

## Database upgrade safety

Before any production deployment, the owner must verify the exact target volumes (`eco3-backend-data`, `eco3-sqlite-data`) and take a consistent backup of SQLite/WAL plus filesystem images and JSONL. Exercise the restore and run v3→v4 migration against a verified copy first. Only after explicit change approval should an operator run a one-off migration using the pinned backend image and the existing SQLite volume with `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=1`. Then verify schema ledger, `PRAGMA quick_check`, foreign keys, active published mapping, and restore plan. `Deploy-Jenkinsfile` performs none of these checks; it does not migrate, back up or restore production data.

No approved backup hook/restore procedure or production database was verified here, and no migration or deployment was run. Image rollback is not database rollback. See [`handoff.md`](handoff.md) for owner approvals and blockers.
