# EcoAICle — Historical As-Built System and Technical Evidence Report

> This report's evidence date is 2026-11-24. Its branch, runtime, file-layout, security, and readiness statements are historical and must not be treated as current evidence. Use the current production handoff audit before making deployment decisions.

**Audit mode:** read-only repository/runtime inspection. No source, service, database, mapping, credential, or model configuration was changed. This report intentionally excludes secrets, tokens, personal information, and image contents.

**Evidence date:** 2026-11-24 (repository and runtime timestamps are retained where relevant).

## 1. Executive Summary

EcoAICle is a kiosk-oriented waste-classification system. A Next.js frontend captures a camera frame and proxies it to a FastAPI backend. The backend validates and stores the original image, resizes an in-memory copy, calls a configured Qwen-compatible vision endpoint, parses a constrained JSON response, and independently maps the classification to an ICT-001 physical bin. SQLite is dual-written for relational reference/audit data; append-only JSONL and filesystem storage remain the primary local scan/review history surfaces.

**Current production classification path:** Qwen, not ResNet18 and not YOLO. YOLO is retained only in historical/experimental code and documentation. The current repository prompt is `qwen-waste-classification-v13`, with material-first PET/glass handling. The latest commit is pushed to `boonrawd/main`; a running backend restart/rebuild is required before repository prompt changes can be assumed active in the deployed container.

**Readiness conclusion:** functionally integrated for controlled kiosk operation, but not evidenced as production-ready for unattended high-consequence deployment. The principal gaps are limited paired human-labeled evaluation, incomplete subtype/condition/bin ground truth, no automatic retention/deletion, unresolved deployment security/privacy governance, and unverified equivalence between checked-out source and running image/environment.

## 2. Repository and Runtime Identity

| Item | Evidence |
|---|---|
| Repository | `/var/www/YOLO-TRAIN/EcoAlCle_RADA` |
| Branch/commit | `main`, `50e721ad444da68cb67470d66588098337827cca` |
| Latest commit | `2026-11-24T11:03:38+07:00`, `fix(backend): prioritize material before liquid classification` |
| Working tree | Clean at audit time; local `main` ahead of `boonrawd/rada/ecoaicle-update` by 28 commits |
| Backend | Running container `ecoalcle_rada-backend-1`, healthy; internal port 8001, not host-published |
| Frontend | Running container `ecoalcle_rada-frontend-1`; host port 3002 published |
| Runtime health | Backend container healthcheck repeatedly returned HTTP 200 for `/health`; exact runtime model/config value was not copied into this report |
| Storage mounts | Backend volumes mounted at `/var/lib/ecoaicle` and `/var/lib/ecoaicle/sqlite` |
| Related services | LiteLLM, Ollama, PostgreSQL, Redis, n8n, Qdrant and other organization services were running; their role in this application is not fully verified |

**Source/runtime equivalence:** Not verified. Container image build time, image digest, and all effective environment values were not established without exposing configuration. Repository defaults and running-container values must be treated as separate evidence.

## 3. System Architecture

```mermaid
flowchart LR
  Camera[Browser kiosk camera] --> Next[Next.js frontend :3002]
  Next -->|/api/classify multipart proxy| API[FastAPI backend :8001 internal]
  API --> Validate[Image signature/size validation]
  Validate --> Store[Original image + JSONL audit]
  Validate --> Prep[In-memory RGB/JPEG resize, max side 1024]
  Prep --> Qwen[Qwen-compatible vision endpoint]
  Qwen --> Parse[JSON normalization and validation]
  Parse --> Map[ICT-001 MappingService]
  Map --> Result[Bin/routing response]
  API --> SQLite[(SQLite relational audit/reference)]
  Next --> Result
  API --> Review[Protected review/history APIs]
  Review --> Next
```

### Implemented components

- `Backend/internal_api/app.py`: FastAPI lifecycle, `/predict`, `/health`, parsing, Qwen request, mapping, persistence and review/history routes.
- `Backend/internal_api/mapping_config.py` and `Backend/internal_api/mapping_service.py`: validated location configuration and backend-authoritative mapping.
- `Backend/internal_api/inference_storage.py`: filesystem image storage and append-only JSONL records.
- `Backend/internal_api/review_service.py`: reviewer queue, revisioned annotations and evaluation metrics.
- `Backend/internal_api/database.py` plus `Backend/internal_api/schema/v1.sql`: SQLite initialization, reference seeding and scan dual-write.
- `Frontend/app`: kiosk camera flow, result screen, scan history, review and proxy routes.

### Experimental/deprecated/planned boundaries

- **Implemented:** Qwen production classifier, local mapping, scan persistence, review UI/API, SQLite dual-write.
- **Experimental:** ResNet18 PET/glass checkpoints and evaluation; Qwen prompt regression; historical POC dataset; person-detector/YOLO POC.
- **Deprecated/not active:** YOLO crop/detection in the active inference path (removed in commit `c198797`).
- **Planned/unresolved:** retraining/fine-tuning, automated retention, production-grade identity/access control, encryption/backup policy, food-scrap physical destination.
- **Not verified:** external Qwen endpoint internals, GPU/model serving capacity, image backup/restore, monitoring/alerting and deployment CI/CD.

## 4. AI Classification Pipeline

1. Browser captures a stable camera frame, performs client-side presence/brightness checks, and submits one multipart image.
2. Next.js bounds the multipart body to approximately 11 MiB, then proxies `/predict` with a 185-second proxy deadline.
3. FastAPI validates image bytes by signature, with a default 10 MiB image limit and supported JPEG/PNG/GIF/BMP/TIFF/WebP signatures.
4. The original accepted bytes are persisted before model invocation. A separate in-memory image is converted to RGB, optionally tray-cropped, resized to maximum side 1024, and JPEG-encoded.
5. Qwen receives a chat-completions-style request with the image and prompt. Repository defaults are provider `litellm`, model `qwen3.8:27b`, timeout 60 seconds.
6. The v13 prompt explicitly requires material-first reasoning for bottles: PET/glass material cues precede independent liquid/condition fields; liquid must not imply PET.
7. Parser normalizes category, subtype, resin code, condition, confidence and candidates. Candidate 1 is aligned to the primary result; physical bin fields from the model are not trusted.
8. Empty/invalid model content becomes `needs_review` (not a guessed waste class); transport/model failures become `api_error`; explicit absent-object output becomes `no_waste_detected`/`invalid_capture` without a bin.
9. Backend mapping resolves the physical destination and optional preparation instructions. Qwen never selects the physical bin.
10. Response, JSONL record and SQLite record are written with timing, model/prompt version, mapping reason and review flags.

```mermaid
sequenceDiagram
  participant U as Kiosk browser
  participant F as Next.js proxy
  participant B as FastAPI
  participant S as Filesystem/JSONL
  participant Q as Qwen endpoint
  participant M as MappingService
  participant D as SQLite
  U->>F: POST multipart image
  F->>B: bounded proxy request
  B->>B: validate and resize in memory
  B->>S: save original + review seed
  B->>Q: vision classification JSON request
  Q-->>B: response / timeout / error
  B->>B: parse and normalize
  B->>M: category, subtype, confidence, condition
  M-->>B: bin and preparation decision
  B->>S: append inference record
  B->>D: relational dual-write
  B-->>F: structured result
  F-->>U: result/error response
```

## 5. Business Rules

Active location is `ICT-001` / `ICT Kiosk`, mapping version `ICT-10-bin-v6`, global confidence threshold `0.70`, and ten enabled bins. The authoritative physical rulebook is `ICT-physical-bin-rules-v4`.

| Rule | Implemented behavior |
|---|---|
| Bin 1 | General/landfill fallback for unknown, low-confidence, unsupported, contaminated or unknown-condition plastic-family cases |
| Bin 2 | Clean, dry PET beverage bottle subtype only; local PET confidence override can apply at 0.60 when exact conditions are met |
| Bin 3 | Clean, dry flexible film/bag (`stretch_plastic`) only; generic plastic does not select this bin |
| Bin 4 | Paper/cardboard |
| Bin 5 | Glass |
| Bin 6 | Metal |
| Bin 7 | E-waste, including configured mobile-phone override |
| Bin 8 | Allowlisted clean/dry RDF plastic subtypes, including rigid plastic, straws, spoons and packaging subtypes |
| Bin 9 | Hazardous w
aste; medicine blister with tablets or unknown medicine state is precautionarily hazardous |
| Bin 10 | Infectious waste; configured safety aliases may route low-confidence infectious items while retaining low-confidence status |

Medicine blister rules precede ordinary material rules. A clearly empty blister goes to Bin 1; present/unknown medicine contents go to Bin 9. Food/liquid preparation metadata exists, but the configured `food_contamination_flow` is disabled/unresolved. The newer `preparation` section is enabled for guidance, yet the physical food-scrap destination is not configured as a bin.

## 6. Database Architecture

SQLite schema version 1 uses WAL mode, foreign keys and a 10-second busy timeout. Tables are `locations`, `bins`, `mapping_versions`, `scans`, `image_assets`, `inference_attempts`, `classification_results`, `mapping_decisions`, `review_decisions` and `schema_migrations`. Image bytes are not stored in SQLite; object keys, size, SHA-256, dimensions and save status are stored.

Persistence is atomic per relational scan record and is attempted after JSONL persistence. SQLite failure is logged but does not necessarily fail an otherwise completed inference, so JSONL/filesystem and relational counts can diverge. The filesystem path is configured in Docker as `/var/lib/ecoaicle/phase4`; SQLite is `/var/lib/ecoaicle/sqlite/ecoaicle.sqlite3`.

Retention is **not implemented**: `ECOAICLE_RETENTION_DAYS` is advisory metadata only. Access relies on service/container filesystem permissions and route controls; encryption, backups, deletion jobs, key management and formal data governance are **Not verified**.

## 7. Model Evaluation

### Historical Qwen evidence

`docs/error-analysis.md` reports read-only analysis of 497 exact-tag historical requests: qwen3-vl:4b 89, qwen3.8:27b 371, qwen2.5vl:3b 37. Cohorts have zero shared request IDs and are not a paired comparison.

| Model | Historical app response success | Timeout | Reviewed category accuracy | Macro F1 |
|---|---:|---:|---:|---:|
| qwen3-vl:4b | 35/89 (39.3%) | 44/89 | 21/26 (80.8%) | 0.5471 |
| qwen3.8:27b | 353/371 (95.2%) | 14/371 | 159/183 (86.9%) | 0.8075 |
| qwen2.5vl:3b | 20/37 (54.0%) | 3/37 | 1/1 | 1.0000 |

The reviewed denominator is selective and category-only; historical subtype, condition and joined bin labels are generally unavailable. Qwen3.8's separate eight-image golden run recorded 7/8 valid JSON, 5/7 valid category-correct, and 6/7 valid bin-correct results, median 17.844 seconds and P95 27.728 seconds. This is a small evaluation, not a deployment guarantee.

The saved Qwen3-VL golden routes were dominated by 60-second timeouts and had no valid parsed output. These route/provider results must not be interpreted as model-only comparisons.

### ResNet/YOLO evidence

ResNet18 offline POCs were tested outside production. The summarized decision is that v1 scored 0/8 PET on held-out data; POC v3 scored 8/8 PET but only 1/17 glass. The balanced generalization requirement was not met. ResNet remains non-production. YOLO/person-detector work is POC/deprecated from active classification.

**Evaluation limitations:** no sufficiently large paired kiosk test set, no independently verified prevalence distribution, no complete subtype/condition labels, no robust calibration study, and no leakage audit for all historical artifacts were evidenced.

## 8. System Performance

Historical error analysis reports qwen3.8:27b median latency 9.01 s and P95 36.40 s across 371 records; qwen3-vl:4b median 40.04 s/P95 300.11 s; qwen2.5vl:3b median 2.51 s/P95 40.05 s. These are historical, unpaired cohorts with different models/routes.

The current configured path has three relevant deadlines: frontend/UI behavior around 30 seconds (per source comments), backend Qwen timeout 60 seconds, and Next.js proxy timeout 185 seconds. The backend image preprocessing and persistence timings are recorded per scan, but an aggregate current-runtime latency report was not generated in this audit.

Runtime evidence confirms the backend container is healthy and frontend is reachable on port 3002. No `/predict` call was made. Current throughput, concurrency capacity, GPU utilization, queueing, error rate after the latest restart, and end-to-end kiosk success rate are **Not verified**.

## 9. User Interface

The kiosk flow is touchless/camera-oriented: camera initialization and retry, presence detection, stable-frame capture, analysis state, result display, countdown/reset, and recovery on no-waste or backend failure. The result page normalizes legacy and canonical response shapes, shows the recommended result, and automatically returns to the attract screen.

Implemented screens/routes include:

- `/`: camera kiosk/home flow.
- `/result`: classification/result and disposal presentation.
- `/scan-history`: read-only current scan history with filters, thumbnails, candidate list and detail modal.
- `/review`: protected reviewer queue/dashboard.
- `/review/errors`: protected error explorer.
- `/about`: informational page.
- Next.js API proxies for classification, review and scan history.

The frontend deliberately treats backend mapping/status fields as authoritative and displays unknown/API-error states distinctly. Browser accessibility, multilingual content correctness, camera hardware coverage, and kiosk usability under all lighting conditions are only partly evidenced by source/tests; field acceptance evidence is **Not verified**.

## 10. Testing and Quality Assurance

The repository contains numerous backend unit/integration-style tests and frontend unit/E2E tests. Identified backend tests cover database, scan persistence, mapping policy, medicine blister rules, no-waste capture, model request payload, resize, overrides, prompt behavior, Qwen benchmark helpers, proxy access, wireless earbud cases and historical POC metrics. Frontend tests cover camera lifecycle, prediction requests, result normalization, scan history/review proxies/status and state transitions. E2E specs cover history, pages, results and review.

The test suite was not executed during this audit. Therefore current pass/fail status, browser matrix, coverage, dependency-vulnerability status, load testing and CI enforcement are **Not verified**. Tests that call external Qwen or `/predict` should remain opt-in; offline tests and pure helpers are the safe default.

## 11. Development History

Selected milestones from Git history:

- `58b11ac` — initial EcoAlCle project.
- `62487bb` — object detection branch.
- `97ad3ba` and related commits — YOLO crop/overlay experiments.
- `c198797` — removed YOLO from the active inference pipeline.
- `93b3100` — Qwen image resizing.
- `f7c2a04` — SQLite scan dual-write persistence.
- `11dba43` — internal Docker access for history/review.
- `8ab2801` — benchmark/classification/Docker updates.
- `50e721a` — material-first PET/glass prompt v13 update.

The repository contains documentation for Phase 4 storage, Phase 5 review, prompt regression and classifier comparison. Some documentation examples/defaults still mention prompt v9 or v11 while source currently defaults to v13; documentation/runtime alignment is therefore a known consistency gap.

## 12. Requirements Traceability Matrix

No standalone SRS or authoritative requirements baseline was found in the inspected repository. The following is a source-derived traceability matrix, not a formal compliance determination.

| Derived requirement | Evidence | Status |
|---|---|---|
| Camera-based kiosk scan | `Frontend/app/page.js` camera lifecycle and capture | Implemented |
| Validate image before inference | `inference_storage.py`, `/predict` | Implemented |
| Use Qwen for production classification | `app.py`, Docker/env model configuration | Implemented; active container exact model not independently verified |
| Material-first PET/glass classification | v13 `PROMPT`, prompt tests, latest commit | Implemented in repository; runtime activation pending rebuild/restart |
| Backend owns physical-bin mapping | `Backend/internal_api/mapping_service.py`, API contract, ICT-001 JSON | Implemented |
| Safe unknown/low-confidence fallback | mapping rulebook and tests | Implemented |
| No-object retry/no bin | `_no_waste_response`, frontend handling, tests | Implemented |
| Persist image and inference audit | Phase 4 storage and JSONL | Implemented |
| Relational persistence | SQLite schema/database dual-write | Implemented, operational parity not verified |
| Human review and metrics | review service/UI/docs | Implemented locally |
| Automatic retention/deletion | docs explicitly state advisory only | Not implemented |
| Production identity provider/audit-grade reviewer auth | token comparison only | Not implemented / insufficient |
| Food-scrap physical destination | config status unresolved/disabled | Planned/unresolved |
| ResNet production deployment | POC evidence and decision | Explicitly not planned/currently blocked |
| Formal accuracy threshold on diverse kiosk data | no adequate paired evidence | Not verified |

## 13. Current System Readiness

| Area | Assessment |
|---|---|
| Repository build/configuration | Ready for controlled rebuild; source is internally coherent with noted stale docs |
| Backend service health | Running and healthy at audit time |
| Frontend availability | Running and reachable on port 3002 |
| Core classification/mapping flow | Implemented |
| Qwen production choice | Appropriate current decision relative to failed ResNet POCs |
| Prompt v13 deployment | Repository committed/pushed; running container activation not verified |
| Data collection/review | Available and suitable for continued human labeling |
| Accuracy evidence | Insufficient for strong production claims |
| Security/privacy governance | Incomplete for non-local deployment |
| Operational observability | Useful structured fields, but historical records lack some raw response diagnostics |
| Overall | Controlled pilot/operational use with human oversight; not demonstrated as full production readiness |

## 14. Known Limitations

- Qwen cohorts are unpaired, selective and class/subtype imbalanced.
- Historical logs do not consistently retain raw response bodies, HTTP status, finish reason, JSON diagnostics or complete candidates.
- Reviewer labels are mostly category-only; subtype, condition and bin labels are sparse or absent for joined historical requests.
- Image-quality annotations are not linked to model request IDs, so causal capture-quality conclusions are unsupported.
- Prompt and documentation versions are inconsistent in older documents.
- Backend and frontend source/runtime/image equivalence is not proven.
- Storage retention is advisory; no deletion lifecycle exists.
- Reviewer token is shared-secret access, not identity management.
- No formal backup, encryption-at-rest, disaster recovery, or public exposure review was evidenced.
- Food/liquid preparation and food-scrap destination semantics are not fully resolved.
- ResNet18 does not generalize adequately on the held-out PET/glass evidence and must not be deployed.

## 15. Missing Evidence

The following should be collected with read-only or controlled procedures before a stronger readiness claim:

1. Effective, sanitized runtime configuration and image digest, compared with the checked-out commit.
2. Current SQLite row counts/schema integrity and JSONL/filesystem reconciliation.
3. Current aggregate latency/error metrics after the latest restart, without invoking `/predict`.
4. Paired same-image Qwen evaluations with human labels for category, subtype, condition, expected bin and capture quality.
5. Independent held-out kiosk test split with strict train/test separation and diverse shapes, lighting, angles, labels and liquid states.
6. Browser/device/camera acceptance results and accessibility review.
7. Load/concurrency, timeout, restart/recovery and storage-failure tests in an isolated environment.
8. Backup/restore, retention/deletion, encryption, access-control and privacy approvals.
9. Formal SRS/acceptance criteria and signed requirements traceability.
10. Decision and implementation evidence for food-scrap destination handling.

## 16. Evidence Index

- `Backend/internal_api/app.py` — active FastAPI pipeline, v13 prompt, model calls, parsing, error handling, routes.
- `internal_api/mapping_service.py` — authoritative mapping decision order and fallback logic.
- `Backend/internal_api/config/locations/ICT-001.json` — ICT-001 bins, thresholds, overrides, preparation and rulebook.
- `Backend/internal_api/inference_storage.py` — image validation, permissions, JSONL persistence and retention configuration.
- `Backend/internal_api/scan_history.py` — read-only scan history and traversal-safe image lookup.
- `Backend/internal_api/review_service.py` — review workflow, revisions and evaluation calculations.
- `Backend/internal_api/database.py`, `Backend/internal_api/schema/v1.sql` — SQLite lifecycle and schema.
- `docs/api-contract.md` — API semantics and mapping contract.
- `docs/phase4-storage.md`, `docs/` (review details are described in the Back Office source and API tests) — local storage/review design and limitations.
- `docs/error-analysis.md` — historical Qwen metrics and evidence limits.
- `docs/classifier-comparison.md` — model/runtime comparison history.
- `tests/backend/evaluation/run_prompt_regression.py` — prompt experiment scope and non-benchmark status.
- `tests/backend/`, `tests/frontend/` — test inventory (not executed in this audit).
- `docker-compose.yml`, `Backend/Dockerfile`, `Frontend/Dockerfile` — deployment topology and volumes.
- Git history through `50e721a` — development milestones and active branch identity.
- Read-only runtime observations — Docker container status/health, published frontend port, backend internal healthcheck and mounted volume names.

### Safe read-only follow-up commands for unavailable evidence

```bash
# Repository/runtime identity
 git status --short --branch
 git rev-parse HEAD
 docker ps --format '{{.Names}}\t{{.Image}}\t{{.Status}}\t{{.Ports}}'
 docker inspect <backend-container> --format '{{.Config.Image}} {{.State.Health.Status}} {{json .Mounts}}'

# Backend health only; does not invoke classification
 docker exec <backend-container> python -c \
   'import urllib.request; print(urllib.request.urlopen("http://127.0.0.1:8001/health", timeout=5).read().decode())'

# SQLite integrity/counts; read-only connection recommended
 docker exec <backend-container> python - <<'PY'
import sqlite3, os
p=os.environ['ECOAICLE_DATABASE_PATH']
con=sqlite3.connect(f'file:{p}?mode=ro', uri=True)
print(con.execute('pragma integrity_check').fetchone())
for t in ('scans','image_assets','inference_attempts','classification_results','mapping_decisions','review_decisions'):
    print(t, con.execute(f'select count(*) from {t}').fetchone()[0])
PY

# Historical log aggregation without calling /predict or Qwen
wc -l /var/lib/ecoaicle/phase4/logs/inference.jsonl
find /var/lib/ecoaicle/phase4/images -type f | wc -l
```
