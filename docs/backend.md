# Backend architecture and business logic

[Documentation index](README.md)

## Entry point and lifecycle

`Backend/internal_api/app.py` exports `app = FastAPI(title="EcoCAICle API")`. Docker starts `uvicorn internal_api.app:app --host 0.0.0.0 --port 8001 --no-proxy-headers` from `/app/Backend` as `appuser`.

Startup (`load_mapping_foundation`) performs:

1. SQLite initialization/migrations v1–v4.
2. Expired corporate transaction/session cleanup.
3. AI setting bootstrap or validation of the existing saved revision.
4. Corporate OAuth and identity-provider registration; optional gated local-development adapter.
5. Published mapping load for the configured deployment location; JSON bootstrap only if needed.
6. Storage configuration validation and directory initialization; fail startup on unsafe/unwritable storage.
7. Review/history service construction.

Middleware snapshots the AI configuration for each `/predict` request and checks provider approval before inference processing. A separate prediction middleware generates a UUID, sanitizes scan-cycle headers and records timings. Administrative middleware protects `/admin`, `/review`, `/scan-history`, applies no-store/nosniff, and sanitizes selected failure responses.

A stale source comment above mapping globals says JSON changes require restart. Current behavior is more specific: **environment/bootstrap file changes require restart/import; database publish is refreshed per scan**. Follow executed functions, not that historical comment.

## Module ownership

All paths below are under `Backend/internal_api/`.

| Module | Responsibility |
|---|---|
| `app.py` | Routes, lifecycle, image preparation orchestration, Qwen transport/parser, model outcome, mapping and persistence |
| `back_office.py` | Auth/admin HTTP routes, strict payload parsing, administration middleware |
| `back_office_config.py` | Durable locations/bins, draft validation/simulation, publish/rollback snapshots, audit filtering |
| `ai_configuration.py` | Allowlisted provider catalog, versioned settings, optimistic concurrency, explicit connection tests |
| `provider_policy.py` | Azure approval/catalog/profile validation; legacy Ollama gate |
| `provider_router.py` | Provider interface/adapters and no-fallback dispatch |
| `model_request.py` | LiteLLM/Ollama request bodies and classification JSON schema |
| `azure_openai.py` | Central crop, Azure request/validation, redacted diagnostics |
| `mapping_config.py` | Configuration schemas, enums, normalization, reference validation, immutable config objects |
| `mapping_service.py` | Ordered deterministic bin and preparation resolution |
| `database.py`, `schema/` | SQLite migrations, reference seed, atomic relational scan writes |
| `inference_storage.py` | Signature/byte validation, atomic image save, serialized append-only JSONL |
| `scan_history.py` | Read-only inference-log list/filter and safe image resolution |
| `review_service.py` | Queue, revisioned annotations, category/mapping metrics and errors |
| `historical_poc.py` | Read-only retrospective dataset with explicit ground-truth provenance |
| `authorization.py` | Principal, pluggable identity adapter, administrator/Origin/CSRF enforcement |
| `corporate_auth.py` | AppCloudDD PKCE transactions, profile validation, opaque sessions and OAuth logging |
| `admin_auth.py` | Explicit development/test local account adapter, provisioning and login limits |
| `web_security.py` | Public-origin validation and exact Origin enforcement |
| `server_credentials.py` | Server-only secret resolution, including optional `_FILE` sources |

## Classification outcome logic

`POST /predict` loads the active published mapping into a per-scan mapper/version. It accepts only the `file` field as inference input, not a client-selected location, provider, endpoint, prompt or bin.

The selected adapter prepares the image; original bytes are then persisted. Inference runs through `asyncio.to_thread`, so blocking provider HTTP does not directly block the event loop. There is no repository-managed task queue, batch scheduler or distributed rate limiter.

Model content is validated separately from transport success. The common parser normalizes names/categories/subtypes/evidence and candidates; it contains compatibility handling and narrow policy corrections (PET/glass conflicts, configured object aliases). Exactly three usable candidates are required by the complete-response path. Reasoning-only content is not a classification.

| Condition | Result |
|---|---|
| Valid visible object with confirmed mapping | HTTP 200, `status=success` |
| Unknown category or below-threshold score | HTTP 200, normally `status=unknown`, explicit configured fallback |
| Valid category without available mapping | HTTP 200, `status=missing_mapping`, no guessed bin |
| Explicit consistent absent-object decision | HTTP 200, `status=no_waste_detected`, `classification_status=invalid_capture`, no bin |
| Incomplete/invalid common model content | HTTP 200, minimal `ok=false`, `needs_review=true` response; no mapping |
| Provider network/request failure | Normally 502; recognized timeout 504; provider-policy failure uses its 403/422/503 code |
| Original image cannot be saved | 503, no inference call |
| Inference JSONL cannot append | 503; do not report completed success |
| SQLite scan dual-write fails | Log exception type; preserve existing response/JSONL |

Azure validation errors occur in its adapter before the common parse fallback and can therefore yield an API error rather than the minimal `needs_review` shape. Invalid image decoding and mapping refresh failures can occur outside the structured error branches; do not assume every backend failure uses one envelope.

## Review and history business logic

- History reads `logs/inference.jsonl`, sorts/paginates/filter results and resolves stored original images without arbitrary filesystem access. Feature flag `ECOAICLE_SCAN_HISTORY_ENABLED=1` is required.
- Reviews read inference JSONL plus append-only annotations. A file lock serializes annotation revision checking/writes. `expected_revision` prevents silent stale updates.
- Actions are `label`, `unreviewable`, or `skip`; labels become final `confirm`/`correct`, unreviewable is final, skip is non-final. Repeating an unchanged final label or using a stale revision returns 409.
- `app.py` replaces submitted `reviewer_id` with the authenticated principal's server-derived ID. Corporate reviewer IDs hash issuer/subject into a safe legacy identifier.
- Metrics use final reviewed canonical category labels. API failures are tracked separately; category-only expected-bin calculations do not independently validate subtype/condition-aware physical policy.
- `historical_poc.py` distinguishes human-verified data from derived/demo provenance; retrospective display is not new inference or training.
- `review_decisions` exists in SQLite schema but the active annotation workflow appends JSONL; there is no automatic annotation-to-SQLite synchronization in the inspected submit path.

## Operational constraints

`/health` reports saved model/provider and process/config availability without probing AI. HTTP health alone does not establish writable storage for a future scan, provider approval/connectivity, SSO reachability or policy accuracy. In-memory fallback counters/logs are not an exported monitoring system. Raw provider responses/keys should not be added to diagnostics. See [testing/troubleshooting](testing-troubleshooting.md) and [handoff](handoff.md).
