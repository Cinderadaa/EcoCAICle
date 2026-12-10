# Gated deployment path

**Status: NOT AUTHORIZED / NOT VERIFIED.** This documents the checked-in path; it is not evidence that Jenkins, Harbor, Infisical, SSO, volumes, proxy/TLS, or a production host are configured correctly. The old Phase 1–3 runbook is archived at [`archive/deployment.md`](archive/deployment.md) and must not be used.

## Confirmed public URLs and environment configuration

| Environment | Public base URL | Registered OAuth callback |
|---|---|---|
| Production | `https://ecocaicle.appclouddd.com` | `https://ecocaicle.appclouddd.com/auth/callback` |
| Local development | `http://localhost:3002` | `http://localhost:3002/auth/callback` |

The project owner confirms these URLs and callback registrations. **Live connectivity remains unverified:** registration does not prove DNS, TLS, reverse-proxy routing, provider reachability or successful corporate login.

Provide production settings through the approved host-side environment delivery, not application URL literals:

```dotenv
ECOAICLE_ENVIRONMENT=production
ECOAICLE_ADMIN_ORIGIN=https://ecocaicle.appclouddd.com
ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=https://ecocaicle.appclouddd.com/auth/callback
```

For local development, use `ECOAICLE_ENVIRONMENT=development`, `ECOAICLE_ADMIN_ORIGIN=http://localhost:3002` and `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI=http://localhost:3002/auth/callback`. Client registration identifiers and credentials are deliberately omitted.

The external HTTPS proxy must route the production domain, including `/auth/callback`, to the loopback frontend on port 3002 and preserve cookies/Origin. Do not expose FastAPI publicly or replace private `MODEL_BASE_URL=http://backend:8001` with the public base URL. The application validates the configured callback against the server-configured public Origin plus `/auth/callback`, requires HTTPS in production and limits development to loopback. Do not mix a production callback with development mode or localhost Origin. See [configuration](configuration.md#confirmed-public-urls-and-registered-callbacks).

```mermaid
flowchart LR
  Browser[Browser] -->|"https://ecocaicle.appclouddd.com"| Edge["External HTTPS proxy<br/>Live connectivity unverified"]
  Edge -->|"127.0.0.1:3002"| Front[Next.js frontend]
  Local[Local browser] -->|"http://localhost:3002"| Front
  Front -->|"Private MODEL_BASE_URL"| API[FastAPI backend]
  Provider[External OAuth provider] -->|"Registered: https://ecocaicle.appclouddd.com/auth/callback"| Edge
  Provider -->|"Registered: http://localhost:3002/auth/callback"| Front
```

After a separately approved deployment, verify DNS/TLS, exact callback routing, Secure cookie handling, Origin/CSRF enforcement and end-to-end login/logout. Do not infer success from registration or container health alone.

## Release build

`Build-jenkinsfile` checks out the Jenkins-configured SCM and requires owner-approved GitLab project URL, protected branch, Harbor repository, and Jenkins push credential. It runs backend tests, frontend tests, isolated Chromium E2E, frontend production build, Docker image builds, and isolated-container checks. It publishes only the immutable `b<build>-<full-sha>` image tag, with OCI version/revision labels, then archives `release.json` containing backend/frontend digests. Harbor tag immutability and repository access remain external owner controls.

## Deployment preconditions

`Deploy-Jenkinsfile` requires the exact source revision, release tag, both SHA-256 digests from the archived release manifest, approved Harbor namespace, owner-supplied host/directory, configured Jenkins SSH/Harbor/known-hosts credentials, and explicit infrastructure/schema approval. It transfers only the root `docker-compose.yml` and `ci/deploy-v3.sh`; it never transfers or sources a developer `.env`.

On the host, the script requires an existing Infisical render hook and a private root `.env`, verifies only the two Compose services and their volume/port contract, pulls images by digest, and checks OCI release labels. Backend is not host-published; frontend binds only to loopback port 3002 for an approved proxy. It refuses missing external volumes and refuses a production database below schema v4. `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=0` is fixed in production Compose; a release cannot silently migrate the database at startup.

## Database upgrade safety

Before any production deployment, the owner must verify the exact target volumes and take a consistent backup of SQLite/WAL plus filesystem images and JSONL. Exercise the restore and run v3→v4 migration against a verified copy first. Only after explicit change approval should an operator run a one-off migration using the pinned backend image and the existing SQLite volume with `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=1`. Then verify schema ledger, `PRAGMA quick_check`, foreign keys, active published mapping, and restore plan. The deployment job repeats a read-only preflight; it does not migrate or restore production data.

No approved backup hook/restore procedure or production database was verified here, and no migration or deployment was run. Image rollback is not database rollback. See [`handoff.md`](handoff.md) for owner approvals and blockers.
