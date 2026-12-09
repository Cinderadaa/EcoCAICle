# Azure Tags Plan B Implementation Plan

> **For agentic workers:** Execute this plan inline in the current checkout. Do not commit or push; the user explicitly requires a working-tree handoff only.

**Goal:** Replace the Plan B inference engine with Azure Computer Vision Image Analysis Tags while preserving the existing `/predict` → canonical schema → MappingService → persistence → frontend flow.

**Architecture:** `internal_api/azure_tags.py` owns the Azure binary request, response redaction, exact two-tag adapter, capability metadata, and canonical classification output. `internal_api/app.py` keeps request validation, image persistence, MappingService invocation, response envelopes, and history writes. Unknown tags and condition-dependent mappings remain no-bin results; no provider switch or alternate inference route exists.

**Tech Stack:** FastAPI, Python standard library `urllib`, SQLite/JSONL persistence, Next.js frontend, Docker Compose.

## Global Constraints

- Azure Computer Vision endpoint uses binary image body, `Ocp-Apim-Subscription-Key`, `Content-Type`, `api-version=2024-02-01`, `features=tags`, and `language=en`.
- Exact allowlist is `glass bottle` and `plastic bottle`; all other tags are unknown.
- `visible_condition="unknown"`, `has_liquid=null`, and `has_food_scraps=null` when Tags cannot assess them.
- Capability metadata is `condition_assessment="unsupported"`, `liquid_assessment="unsupported"`, and `food_scraps_assessment="unsupported"`.
- Existing rulebook matching is unchanged; unknown condition never becomes `clean_dry`.
- Unknown, ambiguous, or condition-dependent no-match results have no bin and never use Bin 1 fallback.
- Plan B has one local ignored root `.env`; no `.env.example`, `.env.local`, secret output, commit, push, or remote changes.
- No legacy inference provider, client, dependency, environment variable, model name, prompt, log, document, test, or fallback remains in Plan B.
- Do not copy or retain database files, image history, Docker volumes, `.venv`, `node_modules`, `.next`, or existing secret files in the new checkout.

---

### Task 1: Add failing Azure client and adapter tests

**Files:**
- Create: `internal_api/tests/test_azure_tags.py`

**Interfaces:**
- Tests will define the required `AzureTagsClient`, `adapt_azure_tags`, and redaction behavior before implementation.

- [ ] **Step 1: Write the failing tests**

Cover these independent behaviors:

```python
class AzureTagsTests(unittest.TestCase):
    def test_client_posts_original_bytes_with_subscription_header(self):
        ...

    def test_glass_bottle_exact_tag_becomes_glass_canonical_classification(self):
        ...

    def test_plastic_bottle_does_not_become_pet(self):
        ...

    def test_broad_tags_become_unknown(self):
        ...

    def test_multiple_exact_material_tags_are_ambiguous(self):
        ...

    def test_unsupported_condition_signals_are_null_and_annotated(self):
        ...

    def test_raw_response_redacts_secret_like_fields(self):
        ...
```

Use a local fake opener/HTTP response for the client test; do not call Azure or print a key. Assert the exact request body bytes, `Content-Type`, and `Ocp-Apim-Subscription-Key` header.

- [ ] **Step 2: Run the new tests and verify the expected RED state**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_tags
```

Expected: import or missing-symbol failures because `internal_api/azure_tags.py` does not exist yet.

---

### Task 2: Implement the Azure Tags client and exact adapter

**Files:**
- Create: `internal_api/azure_tags.py`
- Test: `internal_api/tests/test_azure_tags.py`

**Interfaces:**
- `AzureTagsClient(endpoint: str, api_key: str, api_version: str, timeout_seconds: int = 60)`
- `AzureTagsClient.analyze(image_bytes: bytes, mime_type: str) -> dict[str, object]`
- `adapt_azure_tags(raw_response: Mapping[str, object]) -> dict[str, object]`
- `redact_response(value: object) -> object`

- [ ] **Step 1: Implement only the request client**

The client must:

```python
request = urllib.request.Request(
    url=endpoint_with_api_version_and_fixed_tag_query,
    data=image_bytes,
    headers={
        "Ocp-Apim-Subscription-Key": api_key,
        "Content-Type": mime_type,
        "Accept": "application/json",
    },
    method="POST",
)
```

Use `urllib.request.urlopen` with a bounded timeout, parse one JSON object, reject non-object responses, and raise a safe provider error that never includes the key or request body. The endpoint query is fixed to `features=tags&language=en`; no provider or feature switch is exposed.

- [ ] **Step 2: Run the client test and verify GREEN**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_tags.AzureTagsTests.test_client_posts_original_bytes_with_subscription_header
```

Expected: PASS.

- [ ] **Step 3: Implement exact tag adaptation**

Normalize only case and surrounding whitespace. Match the complete normalized tag name against:

```python
EXACT_TAGS = {
    "glass bottle": {
        "object_name_th": "ขวดแก้ว",
        "waste_category": "glass",
        "material_subtype": "glass",
    },
    "plastic bottle": {
        "object_name_th": "ขวดพลาสติก",
        "waste_category": "plastic",
        "material_subtype": "rigid_plastic",
    },
}
```

Do not use substring matching or synonyms. Keep all Azure tag names and confidence values in `azure_tags` and `top_candidates`. Represent non-allowlisted candidates with canonical `unknown` fields. If more than one distinct exact allowlist tag exists, return unknown/ambiguous. Return `None` for unsupported condition/liquid/food signals and attach all three `*_assessment="unsupported"` fields. Set recognized exact confidence from Azure; set unknown primary confidence to `0.0`.

- [ ] **Step 4: Implement recursive secret redaction**

Copy mappings/lists recursively. Replace values for keys whose normalized name contains `key`, `token`, `authorization`, `password`, `secret`, or `credential` with `"[REDACTED]"`. Do not redact ordinary tag names or confidence values. Never include request headers in the raw response object.

- [ ] **Step 5: Run all Azure tests and verify GREEN**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_tags
```

Expected: all Azure client/adapter tests pass.

---

### Task 3: Make MappingService preserve old rule matching without unsafe fallback

**Files:**
- Modify: `internal_api/mapping_service.py`
- Modify: `internal_api/mapping_config.py`
- Modify: `internal_api/config/locations/ICT-001.json`
- Create or modify: `internal_api/tests/test_azure_mapping_safety.py`

**Interfaces:**
- `MappingService.resolve(..., has_food_scraps: Optional[bool] = None, has_liquid: Optional[bool] = None, ...) -> MappingDecision`
- New no-destination decision status: `condition_unknown`.

- [ ] **Step 1: Add failing mapping safety tests**

Tests must assert:

```python
def test_unknown_condition_does_not_match_clean_recyclable_rule_or_bin_one():
    decision = service.resolve(
        location_id="ICT-001",
        waste_category="glass",
        material_subtype="glass",
        confidence=0.94,
        object_name_th="ขวดแก้ว",
        visible_condition="unknown",
        has_food_scraps=None,
        has_liquid=None,
    )
    self.assertEqual(decision.classification_status, "condition_unknown")
    self.assertIsNone(decision.bin_id)
    self.assertFalse(decision.mapping_fallback)


def test_true_condition_signal_remains_contaminated_not_clean():
    ...


def test_unknown_classification_never_uses_bin_one_fallback():
    ...
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_mapping_safety
```

Expected: current implementation returns Bin 1 or rejects `None` boolean inputs.

- [ ] **Step 3: Implement minimal optional-signal handling**

Change condition parameters to optional. Apply the contamination override only when a signal is exactly `True`; leave the normalized condition as `unknown` for `None`/unknown values. Add `condition_unknown` to the allowed non-confirmed fallback statuses.

- [ ] **Step 4: Preserve rulebook order and suppress only unsafe fallback**

Do not add new material/bin rules. When the existing condition-dependent rulebook cannot match because visible condition is unknown, return a `MappingDecision` with null bin fields, `classification_status="condition_unknown"`, `mapping_fallback=False`, and `mapping_reason="condition_assessment_unsupported"`. For `unknown`, `low_confidence`, and `condition_unknown`, never call or return the configured Bin 1 fallback in this Plan B config.

- [ ] **Step 5: Run mapping tests and the pre-existing mapping suite**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_mapping_safety internal_api.tests.test_ict001_plastic_policy
```

Expected: new safety tests and retained rule-order tests pass after updating assertions that previously required unsafe Bin 1 fallback.

---

### Task 4: Integrate Azure adapter into `/predict` and persistence

**Files:**
- Modify: `internal_api/app.py`
- Modify: `internal_api/database.py`
- Modify: `internal_api/schema/v1.sql`
- Modify: `internal_api/scan_history.py`
- Modify: `internal_api/review_service.py` only where metadata field names are exposed
- Test: `internal_api/tests/test_azure_predict_flow.py`

**Interfaces:**
- `/predict` remains `POST multipart/form-data` with field `file`.
- The app creates one configured `AzureTagsClient` and calls it with the validated original image bytes and detected MIME type.
- Persistence records contain `azure_tags`, `azure_raw_response`, `condition_assessment`, `liquid_assessment`, and `food_scraps_assessment`.

- [ ] **Step 1: Add failing mocked Azure `/predict` flow tests**

Cover:

```python
def test_predict_returns_canonical_glass_material_without_bin_when_condition_unknown():
    ...


def test_predict_returns_unknown_without_bin_for_broad_bottle_tag():
    ...


def test_predict_does_not_send_api_key_or_headers_in_response_or_history():
    ...
```

Patch only the Azure client seam; use a real test image fixture and assert the response contains canonical fields, null condition signals, capability metadata, raw sanitized tags, no bin, and a retry/no-result status.

- [ ] **Step 2: Run the new flow tests and verify RED**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_predict_flow
```

Expected: current `/predict` still tries the removed model request path or has no Azure fields.

- [ ] **Step 3: Replace provider configuration with required Azure configuration**

Load only:

```python
AZURE_API_ENDPOINT = os.environ.get("AZURE_API_ENDPOINT", "").strip()
AZURE_API_KEY = os.environ.get("AZURE_API_KEY", "")
AZURE_API_VERSION = os.environ.get("AZURE_API_VERSION", "2024-02-01").strip()
```

Fail closed at startup/configuration if endpoint, key, or version is empty/invalid. Do not provide another provider, model switch, or fallback.

- [ ] **Step 4: Replace the inference call while retaining request/storage/mapping envelopes**

Use the validated original image for Azure. Adapt the response, call MappingService with `None` condition signals, and build the existing response envelope with `mappedBin`/legacy bin fields null when the decision has no destination. Store only the redacted raw response and canonical Azure metadata.

- [ ] **Step 5: Rename persisted provider metadata to Azure/generic names**

Remove provider-specific legacy columns/fields from `v1.sql`, `database.py`, `scan_history.py`, and related response serializers. Add JSON columns/fields needed for Azure tags and sanitized raw response. Plan B volumes are disposable, so initialize the fresh schema without a compatibility migration for old local data.

- [ ] **Step 6: Run flow tests and verify GREEN**

Run:

```bash
python3 -m unittest internal_api.tests.test_azure_predict_flow internal_api.tests.test_azure_tags internal_api.tests.test_azure_mapping_safety
```

Expected: all pass with no provider-specific legacy request path.

---

### Task 5: Keep the existing frontend result flow but remove destination inference and legacy metadata

**Files:**
- Modify: `Frontend/src/lib/wasteClassification.js`
- Modify: `Frontend/app/result/result.js`
- Modify: `Frontend/src/components/WasteResult.js` if needed for no-bin/retry presentation
- Modify: `Frontend/src/lib/wasteClassification.test.js`
- Create/modify: `Frontend/src/lib/azureTags.test.js`

**Interfaces:**
- Existing `normalizeClassificationResponse` remains the frontend entry point.
- It preserves `null` condition signals and exposes `azure_tags`/`azure_raw_response`.
- It never derives a bin from category, frontend defaults, or unknown status.

- [ ] **Step 1: Add failing frontend tests**

Assert:

```javascript
test('condition_unknown preserves null signals and no destination', () => {
  const result = normalizeClassificationResponse({
    status: 'condition_unknown',
    classification_status: 'condition_unknown',
    prediction: {
      waste_category: 'glass',
      material_subtype: 'glass',
      visible_condition: 'unknown',
      has_liquid: null,
      has_food_scraps: null,
    },
    mappedBin: null,
    azure_tags: [{ name: 'glass bottle', confidence: 0.94 }],
  });
  assert.equal(result.mappedBin, null);
  assert.equal(result.prediction.hasLiquid, null);
  assert.equal(result.prediction.hasFoodScraps, null);
});

test('unknown never uses the frontend Bin 1 fallback', () => {
  ...
});
```

- [ ] **Step 2: Run the tests and verify RED**

Run:

```bash
cd Frontend && node --test src/lib/azureTags.test.js src/lib/wasteClassification.test.js
```

Expected: current normalization coerces missing signals and/or preserves the old fallback behavior.

- [ ] **Step 3: Implement the minimal normalization changes**

Use tri-state readers for condition signals: `true`, `false`, or `null`. Pass through Azure tags/raw response. Remove any frontend category-to-bin fallback for unknown/condition-unknown and render the backend no-bin status/retry reason.

- [ ] **Step 4: Run frontend tests and verify GREEN**

Run:

```bash
cd Frontend && npm test
```

Expected: all existing and new tests pass after updating obsolete fallback expectations.

---

### Task 6: Remove legacy provider surface and create Azure-only Compose setup

**Files:**
- Create: `docker-compose.azure-poc.yml`
- Modify: `.gitignore`
- Modify: `internal_api/Dockerfile`
- Modify: `Frontend/Dockerfile` only if required by the final build
- Create: `.env` with blank Azure placeholders; it remains ignored
- Delete: legacy provider client/request modules, provider-specific evaluations/tests/docs/configs/logs identified by repository-wide scan
- Delete: `internal_api/.env`, `Frontend/.env.local` from Plan B checkout

**Interfaces:**
- Compose project name: `ecoaicle_azure_poc`.
- Only `frontend` and `backend` services exist; no local inference service.
- Frontend reaches backend via `http://backend:8001`; backend has no published port.
- Published ports bind to `127.0.0.1` only, using an available frontend port selected during validation.
- Volumes are named only for this Compose project and store SQLite/image/audit data under backend paths.

- [ ] **Step 1: Add a Compose validation test/script**

Validate that the compose file has exactly the two application services, no legacy inference service, backend has no `ports`, frontend has only a loopback binding, and the named volumes are Plan B-specific.

- [ ] **Step 2: Remove legacy files and all references**

Run a repository-wide case-insensitive scan excluding `.git`, ignored build artifacts, and the plan file. Delete provider-specific code/tests/docs rather than leaving dead configuration or comments. Rename generic metadata fields instead of retaining provider names in schema/history/UI.

- [ ] **Step 3: Create only the root `.env`**

Write exactly:

```env
AZURE_API_ENDPOINT=https://ecocaicle-vision.cognitiveservices.azure.com/computervision/imageanalysis:analyze
AZURE_API_KEY=
AZURE_API_VERSION=2024-02-01
ECOCAICLE_LOCATION_ID=ICT-001
```

Do not print or populate the key. Keep `.env` ignored and do not create any example/local env file.

- [ ] **Step 4: Write the Azure-only Compose file**

Pass the root `.env` to backend build/run, set backend storage/database paths inside named volumes, keep backend unexposed, bind frontend to `127.0.0.1:<available-port>`, and set `BACKEND_BASE_URL=http://backend:8001` only as the internal frontend-to-backend URL.

- [ ] **Step 5: Remove copied runtime artifacts from the Plan B checkout**

Delete only in `~/Desktop/EcoAlCle_RADA_azure_poc/`:

```text
.venv/
Frontend/node_modules/
Frontend/.next/
Frontend/.next-dev/
internal_api/.env
Frontend/.env.local
```

Do not touch the source checkout or any server path.

---

### Task 7: Focused verification and stop conditions

**Files:**
- No production files unless a focused verification exposes a defect.

- [ ] **Step 1: Run repository scans**

Verify no legacy provider names, environment variables, prompts, model names, provider switches, fallback paths, or secrets remain in tracked Plan B source/docs/tests.

- [ ] **Step 2: Run tests**

Run:

```bash
python3 -m unittest discover -s internal_api/tests -p 'test_*.py'
cd Frontend && npm test
```

Expected: all focused and retained tests pass; no test calls Azure live.

- [ ] **Step 3: Validate Compose without starting services**

With blank `.env`, run only configuration validation if it succeeds without leaking values. If required Azure values are absent, stop before build/start as required. Do not use a temporary secret file.

- [ ] **Step 4: Validate real Azure readiness without revealing the key**

Check only that the three required `.env` values are non-empty. If any are empty, report `Azure configuration incomplete` and stop before the requested `docker compose ... up -d --build` command.

- [ ] **Step 5: If and only if all values are present, run the requested Compose command and focused health/image test**

Use:

```bash
docker compose -p ecoaicle_azure_poc \
  --env-file .env \
  -f docker-compose.azure-poc.yml \
  up -d --build
```

Then test backend health through the frontend/backend path and scan one test image. Confirm logs contain only Azure provider activity, the response contains Azure tags and no credential, and files are written only below the Plan B named volumes. Stop with:

```bash
docker compose -p ecoaicle_azure_poc \
  --env-file .env \
  -f docker-compose.azure-poc.yml \
  down
```

No commit, push, remote change, or server/Plan A operation is allowed.
