# Historical Phase 1–3 Deployment Runbook — Superseded

> **Do not use these commands for current deployment.** This runbook describes the retired Phase 1–3 stack and is retained as historical context only. The current Jenkins deployment job and `ci/deploy-v3.sh` target the two root Compose services; they have not been executed against live infrastructure. Production remains blocked pending owner verification of GitLab/Harbor/Jenkins/Infisical/SSO, isolated persistent volumes, backup and restore procedures, and public proxy/TLS health.

This runbook is prepared for a controlled deployment. It does not restart,
deploy, or change any running service.

## Verified local configuration

### POC inference timeout exception

The backend keeps `QWEN_PROVIDER=litellm` as its default and supports
`QWEN_PROVIDER=ollama_native` as an opt-in route to `OLLAMA_BASE_URL`.
`QWEN_MODEL=qwen3.8:27b` and `QWEN_TIMEOUT_SECONDS=60` are the image defaults.
The LiteLLM request has no configured `max_tokens` cap; the native Ollama
request uses `think=false`, JSON schema output, and `num_predict=300`. Model
reasoning text is never used as classification data.

The local root `.env` overrides the LiteLLM timeout to 180
seconds as a POC exception. Native Ollama requests and the golden comparison
use a fixed 60-second timeout. The 180-second setting does not meet the kiosk
or production response-time requirement and is not approval for production
rollout.

Set the backend runtime variables explicitly when enabling native Ollama;
production remains on the LiteLLM default until the golden evaluation passes:

```text
QWEN_MODEL=qwen3.8:27b
QWEN_PROVIDER=ollama_native
OLLAMA_BASE_URL=http://127.0.0.1:11434
QWEN_TIMEOUT_SECONDS=60
```

The backend image works from `/app/Backend` and copies location configuration
into `/app/Backend/internal_api/config/locations`. The active Compose service
uses that path as its mapping directory. Keep the runtime mapping path aligned
with `Backend/Dockerfile`, `Backend/internal_api/mapping_config.py`, and the
single root `docker-compose.yml`. Startup validation rejects missing or invalid configuration before
the service becomes ready. Mapping changes require a controlled backend
restart; there is no hot reload.

The frontend runtime should also receive `ECOCAICLE_LOCATION_ID=ICT-001` so
proxy-generated `api_error` envelopes use the same static location metadata.
Successful responses still use the backend-provided location ID.

## Port configuration

Use **port 3002 as the single browser-facing app port** for the kiosk,
Scan History, and reviewer pages. Browser requests to `/api/...` stay on this
same origin and Next.js proxies them to FastAPI.

FastAPI listens on port 8001 for internal proxy traffic. Do not publish that
backend port as a user-facing entry point. If frontend and backend run in
separate containers, connect them on a private Docker network and use the
backend service name below:

```text
MODEL_BASE_URL=http://<internal-api-service>:8001
```

For local processes on the same machine, use:

```text
MODEL_BASE_URL=http://127.0.0.1:8001
```

The backend address is consumed only by server-side Next.js proxy routes; users
open `http://localhost:3002`.

### Scan History and Review access

Scan History and Review are served through same-origin frontend API routes. The
frontend proxies requests to the backend service name on the private Docker
network; no browser allowlist or proxy secret is required.

```text
ECOAICLE_SCAN_HISTORY_ENABLED=1
MODEL_BASE_URL=http://backend:8001
ECOCAICLE_REVIEWER_TOKEN=<reviewer-token>
```

Do not set `ECOAICLE_SCAN_HISTORY_ALLOWED_HOSTS`; it is no longer required.
Do not publish port 8001. Only the frontend's port 3002 is browser-facing.

### EcoAlCle service exposure model

The kiosk's only browser-facing application port is **3002**. Browser code must
call same-origin Next.js routes (`/api/classify` and other `/api/...` routes);
it must never call ports 8001 or 8002 directly.

- FastAPI listens on `127.0.0.1:8001` for local deployments, or on an
  un-published private Docker network when containerized. It is not a public
  browser/API port.
- YOLO is not part of the current inference deployment; the backend sends images directly to Qwen.
  FastAPI calls it at `http://127.0.0.1:8002/detect`. A future detector
  container must stay on a private network and must not publish its port to
  `0.0.0.0`.
- Do not change port bindings for existing LiteLLM, Ollama, proxy, n8n,
  database, or other containers as part of EcoAlCle work.

These are intended boundaries, not authorization to restart/redeploy services.
Verify them read-only before deployment and report any deviation rather than
changing a running binding in place.

## Staged deployment procedure

1. Obtain administrator approval for the backend image, runtime environment
   variables, frontend runtime environment change, and controlled restarts.
2. Run the local validation commands:

   ```bash
   PYTHONPATH=Backend PYTHONDONTWRITEBYTECODE=1 python tests/backend/run_tests.py --suite all
   cd Frontend && pnpm test && pnpm build
   ```

3. Build the backend image and verify that
   `/app/config/locations/ICT-001.json` is present inside the image.
4. Start the backend in the staging/change target with:
   `ECOCAICLE_LOCATION_ID=ICT-001` and the mapping directory above.
5. From the frontend container, verify:

   - `GET http://<backend>/health` returns HTTP 200 and `status: ok`.
   - `GET http://<backend>/openapi.json` includes `/predict`.
   - `/predict` exposes the Phase 2 fields `request_id`, `location_id`,
     `bin_id`, `bin_number`, `bin_name`, `mapping_version`,
     `classification_status`, `mapping_fallback`, and `status`.

6. Set the frontend runtime `MODEL_BASE_URL` to the private verified backend
   address and restart the frontend. Publish only the frontend's browser port,
   3002.
7. Run end-to-end smoke tests with a controlled test image/model response:

   - one confirmed prediction for each ICT bin 1–10;
   - unknown classification and low confidence, both resolving to backend
     fallback Bin 1;
   - a test-only location with a missing mapping, returning
     `missing_mapping` and no bin;
   - a model/API outage, returning `api_error` and never `unknown`;
   - a location-specific many-to-one mapping;
   - object name and backend `bin_name` rendering on `/`;
   - sessionStorage restore on `/result`;
   - automatic result reset and return to the idle page;
   - preservation of `has_food_scraps` and `hasFoodScraps` without a food
     destination.

8. Record the deployed `mapping_version` and request IDs from smoke tests.

## Rollback procedure

1. Stop accepting new kiosk requests or place the kiosk in maintenance mode.
2. Restore the previously approved frontend image and its previous
   `MODEL_BASE_URL` value.
3. Restore the previously approved backend image/configuration if the new
   backend was changed.
4. Restart only the affected services with administrator approval.
5. Verify the previous `/health` and `/predict` behavior, then run the
   existing frontend smoke test.
6. Preserve the Phase 1–3 JSON configuration for investigation; do not delete
   or overwrite it during rollback.

## Remaining blockers

- The Phase 1–3 FastAPI container is not currently running in the inspected
  environment.
- The private backend service address must be configured before prediction
  routes can reach FastAPI.
- A live browser smoke test has not been run in this review.
