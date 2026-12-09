# EcoAICle

EcoAICle is a Next.js waste-sorting kiosk and Back Office, backed by a FastAPI classification service. The active Azure OpenAI integration reuses the shared classification pipeline and deterministic location `MappingService`; the Azure-only POC snapshot remains isolated for reference and does not replace the active application.

## Repository layout

- `Frontend/` — active kiosk, Back Office, API proxies, and frontend tests.
- `Backend/internal_api/` — active FastAPI application, provider routing/policy, configuration, and backend tests.
- `Backend/Dockerfile` and `Backend/requirements.txt` — active backend image definition and dependencies.
- `Frontend/azure-poc/` — isolated Azure POC frontend snapshot.
- `Backend/azure-poc/internal_api/` — isolated Azure POC backend snapshot and POC tests.
- `Backend/azure-poc/docs/` — POC plans and deployment notes.
- `docker-compose.yml` — active application stack.
- `Backend/azure-poc/docker-compose.azure-poc.yml` — isolated POC stack; use only when explicitly testing the POC.

The POC snapshot is not imported by the active app. Active Azure provider code is in `Backend/azure_openai.py`, `Backend/provider_router.py`, and `Backend/provider_policy.py`; active UI is in `Frontend/app/back-office/`.

## Local validation

```bash
PYTHONPATH=Backend .venv/bin/python -m unittest discover -s Backend/internal_api/tests -p 'test_*.py'
cd Frontend && npm test && npm run build
```

The active Docker Compose file builds the main application from `Backend/` and `Frontend/`. POC credentials belong in the ignored root `.env.azure-poc`; never commit environment files or credentials.
