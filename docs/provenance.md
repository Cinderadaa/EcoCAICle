# Evidence scope and provenance

Current guides describe the inspected working-tree source. They do not certify a deployed release or external service. The current application code, tests, Dockerfiles, Compose, Jenkinsfiles, and migration v4 were reviewed and changed during this handoff work; no repository history was rewritten.

Documents under [`archive/`](archive/) are historical snapshots/runbooks and may contain retired instructions, old provider behavior, or evidence that no longer matches source. Do not use archived commands as current operational guidance.

Evidence in this workspace is limited to local automated tests, synthetic E2E, local production builds, static Compose/script checks, and repository secret scanning. No live corporate OAuth account, external AI endpoint, Jenkins job/credential, Harbor permission/digest policy, Infisical hook, production proxy/TLS, production volume/database, or backup restore was verified. No commit, push, deployment, live database migration, or shared infrastructure change was performed.
