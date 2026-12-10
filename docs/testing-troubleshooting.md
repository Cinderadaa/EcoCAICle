# Testing and troubleshooting

## Local checks

From the repository root, after the dependencies in [`onboarding.md`](onboarding.md) are installed:

```sh
PYTHONPATH=Backend .venv/bin/python tests/backend/run_tests.py --suite all
corepack pnpm --dir Frontend test
corepack pnpm --dir Frontend build
corepack pnpm --dir Frontend exec playwright install chromium
.venv/bin/python tests/frontend/run_e2e.py
```

The browser runner starts isolated backend/frontend processes with temporary SQLite/storage, a synthetic OAuth provider, and blocked AI network calls. It does not validate corporate accounts, live AI, production TLS, or production volumes.

For an isolated image contract run, build both Compose images, then use `ci/verify_images.py` only with a synthetic release manifest and locally built image tags. It creates a uniquely named internal Docker network and temporary volumes and removes its own test resources. Do not point it at production data.

## Interpreting results

- Backend `initialize_database()` requires schema v4 without migration approval in production. Local development/test automatically applies additive migrations; never use test commands against production paths.
- `/health` indicates process/config availability, not AI connectivity, SSO readiness, storage capacity, or mapping correctness.
- Model-provider metadata checks and AI inference require separately authorized network access. Tests mock these calls.
- Frontend CSS Autoprefixer warnings in scan-history styles are known non-blocking build warnings; they do not establish runtime correctness.
- Avoid logging `.env`, Compose-resolved environment, cookies, provider responses, raw exception messages, images, or production database contents.

For unresolved owner decisions, see [`handoff.md`](handoff.md); for historical reports, see [`archive/`](archive/).
