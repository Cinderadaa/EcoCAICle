# Handoff readiness and owner decisions

This checklist reflects source/configuration checks only. No corporate service, production database, Harbor registry, Jenkins job, or deployment host was accessed for this handoff.

## GitLab handoff — BLOCKED

- [ ] Repository owner confirms that `Build-jenkinsfile`'s hard-coded checkout (`https://git.boonrawd.co.th/boonrawd-domain/brb_ecocaicle_v2/ecocaicle-v.3.git`, branch `*/main`, credential `TING_BRB_NEW_GIT_WITH_TOKEN`) is the intended release source, and that `main` is protected.
- [ ] Jenkins owner configures the build agent with Docker BuildKit, outbound access to `github.com`, and the `REBOTT_HARBOR_REGISTRY` and `TEAMS_NOTIFY_TOKEN_APPCLOUD_SRV` credentials. The build job runs no tests, so tests and E2E must be run separately before a release.
- [ ] Decide whether to keep the global `git config http.sslVerify false` on the build agent, or install the corporate CA instead.
- [ ] Confirm the Harbor project `ict-harbor.boonrawd.co.th/rd`, credential scope and retention. The build pushes `:<BUILD_NUMBER>` and a mutable `:latest`, with no release manifest or digests. Decide whether to adopt the unused `ci/release.py` digest flow.
- [ ] Review the large existing working-tree change set before staging. Nothing has been committed or pushed.

## Production deployment — NO-GO

- [ ] Corporate identity owner verifies deployment client/profile configuration, TLS/proxy forwarding and end-to-end login against the confirmed production base `https://ecocaicle.appclouddd.com` and registered callback `https://ecocaicle.appclouddd.com/auth/callback`. Local counterparts are `http://localhost:3002` and `http://localhost:3002/auth/callback`. URL/registration confirmation is complete; live connectivity is not verified. Accept explicitly that current policy grants Back Office access to every authenticated corporate identity (roles are not used for authorization).
- [ ] Security owner approves identity scope, image/privacy policy, scan-image handling, audit retention, and vulnerability review.
- [ ] Operations owner verifies Harbor pull access, the `nginx-proxy` network and Let's Encrypt setup on `10.7.2.129` (Production) and `10.7.2.148` (Staging), and the `APPCLOUDDD_SERVER` SSH credential. `Deploy-Jenkinsfile` sets `allowAnyHosts = true` and interpolates the Harbor password into a remote command; decide whether to switch to verified host keys and `--password-stdin` from a file.
- [ ] Accept that a deploy stops and removes the running containers before starting the new ones (downtime), and that it deploys `:latest` with no way to pin or roll back to a specific build except by re-tagging in Harbor.
- [ ] Decide whether the frontend container should receive `ECOAICLE_SCAN_HISTORY_ENABLED` and `ECOCAICLE_LOCATION_ID`. `Deploy-Jenkinsfile` currently omits them, so history pages are off in deployed environments.
- [ ] Confirm the staging OAuth callback for `https://ecoaicle-uat.appclouddd.com`. Only the production and local callbacks are owner-confirmed.
- [ ] Infisical owner confirms that `INFISICAL_PROJECT_ID` in `Backend/Dockerfile` is the EcoAICle project, and that its environment slugs are `prod` and `staging`. The value was copied from another service's template.
- [ ] Infisical owner moves every value from the Jenkins `eco3env` secret file into the `prod` and `staging` environments, in particular `ECOAICLE_ENVIRONMENT`, `ECOAICLE_ADMIN_ORIGIN`, `ECOAICLE_CORPORATE_OAUTH_*`, `QWEN_*` and `AZURE_OPENAI_*`. The owner also creates a read-only machine identity for the deployment.
- [ ] Jenkins owner creates the *Username with password* credential `INFISICAL_MACHINE_IDENTITY` (client ID / client secret). Production and Staging share it, so the identity needs read access to both `prod` and `staging`; split it per environment if staging must not be able to read production secrets. Keep `eco3env` until a deployment through Infisical is verified, then retire it.
- [ ] Network owner confirms the deployment hosts and the Jenkins build agent can reach `https://env-rd.boonrawd.co.th` and `github.com`. The build downloads the Infisical CLI release from GitHub.
- [ ] Verify that the named volumes `eco3-backend-data` / `eco3-sqlite-data` (and `eco3-uat-*` on staging) are the intended isolated V3 volumes—not reused V2 volumes—and check owner/mode/capacity. `docker run` creates them silently if they do not exist.
- [ ] Back up SQLite consistently with WAL, images, JSONL history, and annotations; prove restore in an isolated target. The previously recorded backup is not proof of current production contents or a verified restore.
- [ ] Inspect the real production schema and test v3→v4 migration on a verified backup. `Deploy-Jenkinsfile` passes `ECOAICLE_ALLOW_SCHEMA_MIGRATIONS=0`, so the backend refuses to start on a database below v4. The job has no operator confirmation and no read-only schema/integrity/published-mapping preflight; the old containers are already removed when the check runs.
- [ ] Verify public HTTPS, SSO, logout/revocation, AI provider connectivity, and monitoring after an approved deployment. Local synthetic E2E is not evidence of live readiness.

## Current verification boundary

Backend/frontend automated tests, Chromium E2E, frontend production compilation, and both Docker image builds were run locally. AI and OAuth tests use synthetic/mocked integrations. The local root `.env` remains ignored and was not read or changed. No commit, push, production deployment, live migration, or shared-infrastructure operation was performed. The Infisical runtime injection changes (`Backend/Dockerfile`, `Deploy-Jenkinsfile`, `docker-compose.yml`) were checked only for shell syntax and the no-Infisical start path. No image was built with them, and no login was attempted against a real Infisical project.
