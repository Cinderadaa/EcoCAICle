# Handoff readiness and owner decisions

This checklist reflects source/configuration checks only. No corporate service, production database, Harbor registry, Jenkins job, or deployment host was accessed for this handoff.

## GitLab handoff — BLOCKED

- [ ] Repository owner confirms the corporate GitLab project URL and protected release branch. The build job requires explicit values and verifies the checkout origin; no GitLab URL is invented here.
- [ ] Jenkins owner configures the build job's SCM, Python 3.12/Node 20.19/Corepack, Playwright Chromium, Docker BuildKit, and Harbor push credential.
- [ ] Confirm the Harbor project/repository, tag immutability, credential scope, retention, and digest availability. Build artifacts include a release manifest with image digests; deployment requires those exact digests.
- [ ] Review the large existing working-tree change set before staging. Nothing has been committed or pushed.

## Production deployment — NO-GO

- [ ] Corporate identity owner verifies deployment client/profile configuration, TLS/proxy forwarding and end-to-end login against the confirmed production base `https://ecocaicle.appclouddd.com` and registered callback `https://ecocaicle.appclouddd.com/auth/callback`. Local counterparts are `http://localhost:3002` and `http://localhost:3002/auth/callback`. URL/registration confirmation is complete; live connectivity is not verified. Accept explicitly that current policy grants Back Office access to every authenticated corporate identity (roles are not used for authorization).
- [ ] Security owner approves identity scope, image/privacy policy, scan-image handling, audit retention, and vulnerability review.
- [ ] Operations owner verifies the Infisical render hook and private root `.env`, AI credential delivery into the backend, Harbor pull access, dedicated Compose project, and independently verified SSH host keys.
- [ ] Verify that the configured external SQLite and backend-data volumes are the intended isolated V3 volumes—not reused V2 volumes—and check owner/mode/capacity.
- [ ] Back up SQLite consistently with WAL, images, JSONL history, and annotations; prove restore in an isolated target. The previously recorded backup is not proof of current production contents or a verified restore.
- [ ] Inspect the real production schema and test v3→v4 migration on a verified backup. Production Compose disables automatic migrations; the deployment job requires an operator confirmation and a read-only schema/integrity/published-mapping preflight.
- [ ] Verify public HTTPS, SSO, logout/revocation, AI provider connectivity, and monitoring after an approved deployment. Local synthetic E2E is not evidence of live readiness.

## Current verification boundary

Backend/frontend automated tests, Chromium E2E, frontend production compilation, and both Docker image builds were run locally. AI and OAuth tests use synthetic/mocked integrations. The local root `.env` remains ignored and was not read or changed. No commit, push, production deployment, live migration, or shared-infrastructure operation was performed.
