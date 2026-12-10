# API contracts

[Documentation index](README.md)

## Conventions and boundaries

Browser requests use the confirmed public Next.js origin: production `https://ecocaicle.appclouddd.com` or local development `http://localhost:3002`. Registered OAuth callbacks are respectively `https://ecocaicle.appclouddd.com/auth/callback` and `http://localhost:3002/auth/callback`. These URL/registration confirmations are not verification of live connectivity. Public Origin and redirect are supplied through environment configuration, not new application literals. FastAPI routes below are internal (`http://backend:8001` in Compose); do not publish port 8001. Implementations: `Backend/internal_api/app.py`, `back_office.py`, and `Frontend/app/api/`.

FastAPI also exposes its default `/docs`, `/redoc`, `/openapi.json` internally; there is no checked-in Next proxy for those paths. Many admin routes parse JSON manually, so generated OpenAPI alone does not describe their complete request schemas.

Administrative, history, review and image endpoints require `ecoaicle_session`. Administrative mutations additionally require **exact configured Origin** and `X-CSRF-Token` from authenticated `/auth/me`. SSO start needs Origin but no existing session; callback relies on state/transaction cookie instead. Responses in protected backend namespaces are no-store. No bearer/shared reviewer token authorizes them.

Unless noted, successful JSON routes return HTTP 200, including create, publish and soft-delete. Typical admin errors are `{"detail":{"error":"<code>"}}`; parser errors use `invalid_request`. Do not assume every route/error uses a single envelope.

## Classification

### Request

```http
POST /api/classify
Content-Type: multipart/form-data; boundary=...

file: <image bytes>
```

Next forwards to `POST /predict` with optional `x-scan-cycle-id`/`x-reset-cycle-id`. These correlate diagnostics, not authorization. FastAPI generates the canonical request UUID; proxy-generated error IDs may differ. `X-Request-ID` is set by backend prediction middleware but the Next JSON proxy does not explicitly relay that header.

- Next: streamed multipart body ≤11 MiB; image file ≤10 MiB; upstream deadline 185 s.
- Backend: default file ≤10 MiB, configurable up to 100 MiB; JPEG/PNG/GIF/BMP/TIFF/WebP signatures; empty/unsupported file 400, oversized 413, missing required upload normally 422.
- Browser prediction helper: 180 s deadline.
- Deployment location and provider/model are trusted server settings, not multipart options.

Authorized local synthetic test only (this stores an image and can incur inference cost):

```sh
curl --fail-with-body -F 'file=@/path/to/approved-synthetic-image.jpg' \
  http://localhost:3002/api/classify
```

### Canonical classification/mapping fields

Normal mapped responses include these fields; compatibility duplicates are also present.

| Field | Type / semantics |
|---|---|
| `request_id`, `location_id`, `model`, `prompt_version` | Strings identifying request, trusted location and selected inference configuration |
| `object_name_th`, `waste_category`, `material_subtype` | Normalized object/material classification |
| `confidence` | Number 0–1; not a calibrated probability |
| `medicine_remaining` | `present`, `empty`, `unknown` |
| `wireless_earbud_case_type` | `wireless_earbud_charging_case`, `non_electronic_storage_case`, `unknown` |
| `resin_identification_code` | String `1`–`7` or `unknown` |
| `visible_condition` | `clean_dry`, `food_or_liquid_contaminated`, `unknown` |
| `has_food_scraps`, `has_liquid`, `visible_object_detected` | Booleans |
| `top_candidates` | Exactly three usable candidates in complete classifications; each has name, category, subtype, score |
| `prediction` | Nested canonical fields plus `wasteType`, `itemNameTh`, `hasFoodScraps`, `hasLiquid` aliases |
| `bin_id`, `bin_number`, `bin_name` | Backend-resolved destination; nullable for unavailable/error/no-object outcomes |
| `mappedBin` | `{id, number, nameTh, wasteType, mappingVersion, fallback}` or null |
| `mapping_version` | Published snapshot version used for mapping |
| `classification_status` | `confirmed`, `unknown`, `low_confidence`, `unavailable`; special `invalid_capture`/`api_error` |
| `mapping_fallback`, `mapping_reason` | Explicit fallback flag and decision reason |
| `mapping_rule_name`, `confidence_threshold_used` | Nullable selected override/custom-rule audit metadata |
| `object_name_override_applied` | Boolean audit field; do not infer all override behavior solely from this flag |
| `status` | `success`, `unknown`, `missing_mapping`, `no_waste_detected`, `api_error` |
| `review_flags` | Glass/PET candidate presence, gap and review-needed metadata |
| `preparation` | Guidance object described below |
| `qwen_input_source`, `qwen_input_width`, `qwen_input_height` | Historical field names used for either provider's prepared input |
| `qwen_latency_ms`, `total_latency_ms` | Nullable measured timings; not throughput guarantees |

Supported categories: `general`, `pet_bottle`, `plastic`, `paper`, `glass`, `metal`, `ewaste`, `fuel`, `hazardous`, `infectious`, `unknown`. For the complete subtype/condition catalog, see [AI contract](ai-providers.md) or authenticated `GET /admin/mapping-schema`.

Illustrative **partial** successful response, using bootstrap ICT-001 data (not a recorded live request):

```json
{
  "request_id": "example-request",
  "location_id": "ICT-001",
  "waste_category": "paper",
  "material_subtype": "paper",
  "object_name_th": "กระดาษ",
  "confidence": 0.9,
  "visible_condition": "clean_dry",
  "has_food_scraps": false,
  "has_liquid": false,
  "bin_id": "ICT-001-B04",
  "bin_number": 4,
  "bin_name": "กระดาษ",
  "mapping_version": "ICT-10-bin-v6",
  "classification_status": "confirmed",
  "mapping_fallback": false,
  "mapping_reason": "clean_dry_recyclable_material",
  "status": "success"
}
```

Compatibility fields include `classificationStatus`, `binNumber`, `binName`, `mappingFallback`, `mappingReason`, `rawCategory`, `normalizedWasteType` and nested `mappingDecision` (`rawCategory`, `normalizedWasteType`, `binNumber`, `binName`, `mappingFallback`, `classificationStatus`, `mappingKeyUsed`, `mappingReason`, `mappingRuleName`, `confidenceThresholdUsed`, `objectNameOverrideApplied`). New clients should prefer canonical snake-case fields, while reading backend mapping rather than recomputing destinations.

### Preparation

`preparation` includes `required`, `reason`, `version`, `signal`, `signal_value`, `guidance_mode`, `has_food_scraps`, `has_liquid`, `shared_disposal_destination`, `container_disposal`, `steps`, `limitation_th`. It is also exposed at `disposal.preparation` in normal mapped responses.

When applicable, steps first point to the configured food/liquid separation point, then the same backend-mapped container bin. The designated separation point is **not** a numbered bin. If guidance is unsafe/unavailable, `required=false`, destinations are null and steps empty. A fallback must not be presented as a confirmed recyclable preparation route.

### Outcome and error contracts

| Outcome | HTTP | Contract |
|---|---|---|
| Confirmed mapping | 200 | `status=success`, normally `classification_status=confirmed` |
| Unknown/below threshold | 200 | `status=unknown`; normally Bin 1 fallback, subject to explicit safety overrides |
| No verified destination | 200 | `status=missing_mapping`, `classification_status=unavailable`, null bin |
| Explicit absent object | 200 | `status=no_waste_detected`, `classification_status=invalid_capture`, `valid_prediction=false`, `visible_object_detected=false`, null bin, retry message |
| Common model content invalid/incomplete | 200 | Minimal body below; not the normal classification envelope |
| Provider failure | 502 / 504 | `status=api_error`, null bin, structured safe detail; 504 for recognized timeout |
| Provider blocked | 403 / 422 / 503 | Often middleware `{"detail":{"error":"<policy code>"}}` before file processing |
| Storage failure | 503 | Structured image-save error or `detail.status=api_error`, `detail.error=inference_record_storage_unavailable` |
| Unreachable/non-JSON backend at Next | 502 / 504 or upstream error status | Proxy-created `api_error` envelope; mapping version null |

Exact common invalid-content body:

```json
{"ok":false,"category":null,"needs_review":true,"reason":"response_empty_or_invalid_json"}
```

This body does not contain a normal root `request_id` or `status`. Do not guess a bin from it. Azure adapter validation failures can instead reach the 502 branch. No-object handling requires explicit visibility false and consistent unknown evidence; a visible unsupported item is a normal unknown classification, not invalid capture.

## Authentication routes

| Method / internal path | Browser path | Request / response |
|---|---|---|
| POST `/auth/sso-start` | `/api/auth/sso-start` | Exact Origin; returns `{authorization_url}`, sets transaction cookie |
| GET `/auth/callback` | `/auth/callback` | Provider `code`, `state` query + transaction cookie; 303 `/back-office` or allowlisted login error |
| GET `/auth/sso-callback` | Legacy `/api/auth/sso-callback` | Internal compatibility alias; not the registered browser callback |
| GET `/auth/me` | `/api/auth/me` | `{username, role, csrf_token, subject, issuer}` |
| POST `/auth/logout` | `/api/auth/logout` | Session + Origin + CSRF; `{ok:true}`, revoke/delete cookie |
| POST `/auth/login` | No normal Next login proxy | Development/test only; `{username,password}` → session/CSRF identity; disabled in production |

Full provider protocol, callback exact values, cookie scope and failure reasons: [SSO/security](authentication-security.md).

## AI configuration APIs

Browser prefix is `/api/admin`; internal prefix is `/admin`.

| Method / suffix | Contract |
|---|---|
| GET `/ai/providers` | `{providers:[{id,label,models,enabled,...}], external_openai:{...}}`; safe readiness metadata, no credentials |
| GET `/ai/configuration` | `{version,provider,model,timeout_seconds}` |
| PUT `/ai/configuration` | Same provider/model/timeout plus `expected_version` integer ≥1; returns new revision; stale write 409 `configuration_version_conflict` |
| GET `/ai/configuration/history` | `limit=20` (1–100), `offset=0`; `{items,limit,offset}` of AI configuration audit entries |
| POST `/ai/test-connection` | `{provider,model,timeout_seconds}` → `{ok,provider,model,message}`; explicit external action, Azure text probe may cost tokens |

Settings bodies reject unknown fields; provider/model must be server-allowlisted and timeout must be a strict integer 5–180. Azure save/probe/inference additionally needs server approval/profile. Endpoint/key editing is not an API capability.

Example configuration update (illustrative, send only to an isolated authorized target):

```json
{"provider":"litellm","model":"qwen3.8:27b","timeout_seconds":60,"expected_version":1}
```

## Locations, bins, rulebooks and audit

Let `L=/admin/locations/{location_id}`. Browser equivalent replaces `/admin` with `/api/admin`.

| Method / route | Body / response |
|---|---|
| GET `/admin/locations` | `{items:[location...]}` including bins, published snapshot/version, draft/timestamp |
| POST `/admin/locations` | Location payload below; returns location |
| GET / PUT / DELETE `L` | Read / update location / soft-deactivate; DELETE returns inactive location, not row removal |
| POST `L/bins` | Bin payload below; returns bin |
| PUT / DELETE `L/bins/{bin_id}` | Update / soft-deactivate; returns bin |
| PUT `L/draft` | `{config:<full location config>}` → `{config}`; saving does not publish |
| POST `L/validate` | `{config}` → `{valid,location_id,mapping_version,warnings}` |
| POST `L/simulate` | `{config,attributes:{...}}` → `{valid,decision,matched_rule,preparation,fallback_reason,warnings}`; no AI or publish |
| POST `L/publish` | `{config}` → `{location_id,mapping_version,published_at,config}` |
| GET `L/versions` | `{items:[{id,location_id,version,rules_hash,activated_at,retired_at,config_json}]}` |
| POST `L/versions/{version}/rollback` | No required payload; republishes historical content with a new rollback version |
| GET `/admin/mapping-schema` | Waste/subtype/condition/medicine/fallback enums and custom condition fields |
| GET `/admin/audit-logs` | `limit=100` (1–500), `offset=0`; `{items,limit,offset}` with allowlist-sanitized `details` |

Location body: `{id?, name, timezone="UTC", description="", active=true}`. `id` is operationally required for create; update uses path ID. IDs match `^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$`; name nonempty ≤160.

Bin body: `{id?, bin_number, name, waste_stream=[], active=true, display_order=0, color="#64748b", instructions=""}`. `bin_number` is a **string** in the admin API/database; mapping config uses numeric `bin_number`. `waste_stream` is stored as JSON text. IDs are required for create. Fields use strict strings/integers where declared by `back_office.py`.

Simulation attributes follow `MappingService.resolve`: `waste_category`, `confidence`, optional `object_name_th`, `material_subtype`, `visible_condition`, `has_food_scraps`, `has_liquid`, `medicine_remaining`. Do not put a second location ID inside attributes.

Publish rejects missing/inactive location, mismatched location name, missing/extra bins, mismatched bin active/name/number metadata, invalid configuration and reused versions (422/409). See [mapping workflow](mapping.md).

## History and reviews

| Method / internal route | Browser route / contract |
|---|---|
| GET `/scan-history` | `/api/scan-history`; `limit=20` (1–100), `offset=0`, optional `status`, `waste_category`, `bin_number`, `needs_glass_pet_review=false`; `{items,total,limit,offset,has_more}` |
| GET `/scan-history/images/{request_id}` | `/api/scan-history/{requestId}/image`; original binary image, no-store/nosniff; 404 unavailable |
| GET `/scan-history/poc` | `/api/scan-history/poc`; same pagination, optional `ground_truth_source`, `waste_category`, `bin_number`; returns items and provenance summary |
| GET `/scan-history/poc/images/{request_id}` | `/api/scan-history/poc/{requestId}/image`; original retrospective image |
| GET `/review/queue` | `/api/review/queue`; filters below; `{items,total,limit,offset,categories,location_id,data_quality}` |
| GET `/review/metrics` | `/api/review/metrics`; derived coverage/classification/mapping/latency metrics |
| GET `/review/errors` | `/api/review/errors?error_type=...`; error explorer |
| POST `/review/annotations/{request_id}` | `/api/review/annotations/{request_id}`; body below → `{request_id,annotation,review}` |
| GET `/review/images/{image_id:path}` | `/api/review/images/{relative image key}`; binary protected image |

Review queue defaults: `review_status=all` (`all`, `pending`, `reviewed`, `unreviewable`); optional `predicted_category`, `location_id`, `date_from`, `date_to` (`YYYY-MM-DD`); `limit=50` (1–100), `offset=0`. History requires the feature flag on both proxy/backend. Review error filters are validated by `review_service.py`, not arbitrary SQL parameters.

```json
{"review_action":"label","category":"paper","note":"Optional human review note","expected_revision":0}
```

`reviewer_id`, if supplied by a client, is replaced with authenticated server identity. `label` requires an available image and canonical category (`cardboard` aliases to `paper`); `unreviewable`/`skip` must omit category. Note ≤2000 characters; revision nonnegative integer. Stale/duplicate label or missing image conflicts return 409. Image paths are constrained to the storage images tree, never arbitrary absolute paths.

## Proxy-specific limits

Admin JSON body ≤8 KiB, review ≤64 KiB, backend strict admin parser ≤1 MiB. Administrative/review/history upstream timeout 15 s; page authentication timeout 5 s. OAuth callback has a 25 s upstream deadline to accommodate sequential backend token/user requests of up to 10 s each; failure redirects remain relative to the browser origin. These differences are real operational constraints, not identical end-to-end SLAs.
