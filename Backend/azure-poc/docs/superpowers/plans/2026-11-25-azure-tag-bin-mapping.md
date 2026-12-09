# Azure Tag-to-Bin Mapping Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Execute this plan task-by-task with focused test checkpoints. Do not commit or push.

**Goal:** Make Plan B resolve Azure Tags directly through location config into a bin response/UI/history without creating canonical Qwen classification or calling `MappingService`.

**Architecture:** `internal_api/azure_tags.py` extracts validated Azure tag name/confidence pairs and redacts the raw response. `internal_api/mapping_config.py` validates the location-owned `azure_tag_mapping` entries; `internal_api/azure_tag_mapping.py` performs normalized exact matching and returns mapped/conflict/unknown/low-confidence decisions. `/predict` consumes that decision directly and preserves the existing request, image, history, and SQLite paths without changing the schema. The frontend renders the Azure selection and authoritative `mappedBin` without any category-to-bin fallback.

**Tech Stack:** Python stdlib/FastAPI, immutable JSON location config, existing JSONL/SQLite persistence, Next.js/Node test runner, Playwright.

## Global Constraints

- Plan B only; do not touch Plan A/server paths.
- Keep `AzureTagsClient` request behavior unchanged.
- Do not call `MappingService` from the Azure `/predict` path.
- Do not change `internal_api/schema/v1.sql` or Docker files.
- Do not expose endpoint, headers, API key, raw secrets, or unredacted Azure response.
- Exact normalized tag matching only; no substring/synonym/tag rewriting.
- `plastic bottle` is configured as Bin 2 (`ขวดพลาสติก PET`).
- Unknown, conflicting, and low-confidence mappings have `mappedBin=null` and no Bin 1 fallback.

---

### Task 1: Add failing config-mapping tests

**Files:**
- Create: `internal_api/tests/test_azure_tag_mapping.py`
- Modify: `internal_api/config/locations/ICT-001.json` only after RED verification

**Interfaces:**
- `resolve_azure_tag_mapping(tags, config) -> AzureTagMappingDecision`
- Decision fields: `status`, `selected_tag`, `selected_confidence`, `bin_id`, `bin_number`, `bin_name_th`, `mapping_version`, `message`

- [x] Test exact `glass bottle` → Bin 5 with configured label/version.
- [x] Test exact `plastic bottle` → Bin 2 with configured label.
- [x] Test unknown tag → `status=unknown`, no bin, exact Thai message.
- [x] Test two different configured exact tags → `status=conflict`, no selected bin.
- [x] Test confidence below the entry threshold → `status=low_confidence`, no bin.
- [x] Test normalization is case/whitespace only and does not substring-match.
- [x] Run the mapping tests after implementation; the resolver/config path is GREEN.

### Task 2: Implement config-owned exact tag resolver

**Files:**
- Modify: `internal_api/mapping_config.py`
- Create: `internal_api/azure_tag_mapping.py`
- Modify: `internal_api/config/locations/ICT-001.json`
- Test: `internal_api/tests/test_azure_tag_mapping.py`

- [x] Add immutable config fields `azure_tag_mapping_version` and normalized `azure_tag_mappings` to `LocationMappingConfig`.
- [x] Validate `azure_tag_mapping.version` and `entries`; require unique normalized tags, enabled configured bins, exact bin number/name agreement, Thai labels, and thresholds in `[0,1]`.
- [x] Add entries for `glass bottle` → Bin 5 and `plastic bottle` → Bin 2, each with explicit `bin_id`, `bin_number`, `bin_name_th`, and `confidence_threshold`.
- [x] Implement resolver using only `normalize_object_name_th` equality. Ignore non-configured tags; treat multiple distinct configured exact tags as conflict; choose the highest-confidence duplicate of one tag; reject confidence below that entry’s threshold.
- [x] Return the configured mapping version and `ยังไม่พบ tag ที่ map ถังได้` for all non-mapped decisions.
- [x] Run the mapping tests and verify GREEN.

### Task 3: Make Azure extraction non-canonical and integrate direct mapping

**Files:**
- Modify: `internal_api/azure_tags.py`
- Modify: `internal_api/app.py`
- Test: `internal_api/tests/test_azure_tags.py`
- Test: `internal_api/tests/test_azure_predict_flow.py`

- [x] Change the Azure adapter seam to return only validated `azure_tags` and redacted `azure_raw_response`; remove hardcoded `EXACT_TAGS` canonical classification behavior.
- [x] In `/predict`, call the extractor, then `resolve_azure_tag_mapping` with `MAPPING_CONFIG`; do not call `MAPPING_SERVICE.resolve` or derive visible condition/liquid/food fields.
- [x] Build the response with `azure_tags`, `azure_selected_tag`, `azure_selected_confidence`, `azure_mapping_status`, `azure_mapping_version`, `mapping_message`, and authoritative `mappedBin`/bin fields. Use `status=success` only for a mapped bin; use `status=unknown` with no bin for all non-mapped decisions.
- [x] Keep `mapping_fallback=false`; never construct Bin 1 from an unmapped tag.
- [x] Keep Azure latency/log payloads safe and do not include raw response or credentials.
- [x] Update focused backend tests for exact, unknown, conflict, low-confidence, no fallback, and absence of canonical condition fields.
- [x] Run the focused backend test suite.

### Task 4: Persist selected tag with existing storage surface

**Files:**
- Modify: `internal_api/app.py`
- Modify: `internal_api/database.py`
- Modify: `internal_api/scan_history.py`
- Test: `internal_api/tests/test_scan_database.py`

- [x] Add `azure_selected_tag`, `azure_selected_confidence`, `azure_mapping_status`, and `azure_mapping_version` to JSONL history records and history metadata exposure.
- [x] Keep SQLite schema and the protected database writer unchanged; preserve location mapping version through existing `scans.mapping_version_id`. The existing SQLite tag payload has no selected-tag column, so selected fields are persisted in the append-only inference record.
- [x] Do not fabricate `classification_results` rows for direct Azure mapping; persist the inference/tags and existing scan metadata safely.
- [x] Add a focused persistence assertion that selected tag and mapping version are represented in the inference record.
- [x] Run the focused backend suite, including database persistence tests.

### Task 5: Render Azure mapping fields without fallback

**Files:**
- Modify: `Frontend/src/lib/wasteClassification.js`
- Modify: `Frontend/src/components/WasteResult.js`
- Modify: `Frontend/app/result/result.js` only if selected-tag restore needs it
- Modify: `Frontend/src/lib/azureTags.test.js`
- Modify: `Frontend/e2e/results.spec.js`

- [x] Preserve Azure tags, selected tag/confidence, mapping status/version/message, and `mappedBin` in normalized UI data.
- [x] Render the selected Azure tag, tag confidence, available tag list, and mapped bin; render `ยังไม่พบ tag ที่ map ถังได้` for unknown/conflict/low-confidence/no-bin states.
- [x] Keep `getAuthoritativeBin` as the only destination source; do not infer a bin from a category or use Bin 1 fallback.
- [x] Add exact-match and unknown/conflict/low-confidence/no-bin regression cases.
- [x] Run the focused frontend unit tests. The Playwright E2E was not run because frontend dependencies are not installed in the workspace.

### Task 6: Final focused verification

- [ ] Run `git diff --check` and verify only Plan B files changed; confirm no schema, Docker, Plan A, or Azure client request changes.
- [ ] Run the complete focused backend/frontend commands from Tasks 3–5.
- [ ] Do not call Azure live as part of tests; use fake responses/fixtures only.
- [ ] Report config format, root flow, changed files, test results, and any existing build warnings.
