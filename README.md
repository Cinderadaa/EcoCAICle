# EcoAICle

EcoAICle is a camera-based waste-sorting kiosk and corporate Back Office. A Next.js application proxies images to FastAPI; Qwen/LiteLLM or approval-gated Azure OpenAI classifies the object, and a deterministic location rulebook chooses the physical bin. SQLite holds configuration, sessions, and relational scan records; private filesystem storage holds original images and JSONL history/reviews.

## Documentation

Start with the **[technical documentation index](docs/README.md)**.

- [Developer setup](docs/onboarding.md)
- [Architecture and data flow](docs/architecture.md)
- [Frontend](docs/frontend.md) · [Backend](docs/backend.md) · [API contracts](docs/api-contract.md)
- [Database and persistence](docs/database.md)
- [AI providers](docs/ai-providers.md) · [Mapping and rulebooks](docs/mapping.md)
- [Corporate SSO/OAuth and security](docs/authentication-security.md)
- [Configuration reference](docs/configuration.md)
- [Deployment and operations](docs/deployment.md)
- [Testing and troubleshooting](docs/testing-troubleshooting.md)
- [Known limitations and handoff checklist](docs/handoff.md)
- [Documentation provenance and historical evidence](docs/provenance.md)

Documentation describes verified **working-tree source**, not a verified running production environment. External AI serving, corporate identity registration, Nginx/TLS, Jenkins/Harbor policy, and Infisical provisioning require infrastructure-owner confirmation.

## Repository

| Path | Purpose |
|---|---|
| `Frontend/` | Next.js App Router kiosk, Back Office, server-side proxies |
| `Backend/internal_api/` | FastAPI, provider policy, mapping, authentication, storage |
| `Backend/internal_api/schema/` | SQLite migrations v1–v4 |
| `tests/` | Isolated backend/frontend tests, E2E, evaluation helpers |
| `examples/` | Non-runtime sample location configuration |
| `Build-jenkinsfile`, `Deploy-Jenkinsfile` | Jenkins build/push to Harbor and SSH `docker run` deployment; see [deployment](docs/deployment.md) |
| `ci/` | Gated release/deploy tooling, not called by the Jenkinsfiles |
| `docker-compose.yml` | Two-service application stack; no AI model server |
| `docs/` | Current handoff guides and explicitly historical documents |

## Quick validation

After [installing dependencies](docs/onboarding.md):

```sh
PYTHONPATH=Backend .venv/bin/python tests/backend/run_tests.py --suite all
corepack pnpm --dir Frontend test
corepack pnpm --dir Frontend build
.venv/bin/python tests/frontend/run_e2e.py
```

Use only isolated test data. Keep local configuration in the ignored root `.env`; never commit it or print resolved secret-bearing configuration. Production deployment is approval-gated; setup and validation do not authorize deployment.
