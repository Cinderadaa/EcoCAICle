# Azure Objects Alongside Tags Implementation Plan

> **For agentic workers:** Execute inline in the current checkout. Preserve the existing user changes; do not commit or push.

**Goal:** Require exactly one clear Azure-detected object in the central scan crop before tag-based bin mapping, and return/store its original-image bounding box.

**Architecture:** Extend the existing Azure Image Analysis request to ask for `tags,objects` once. The Azure adapter validates detections and translates crop-relative boxes to original-image coordinates; a small pure resolver selects one candidate using the existing location confidence threshold. `/predict` maps only Azure tags after that gate, and the frontend displays only the selected object.

**Tech Stack:** Existing Python stdlib/FastAPI/Pillow and Node built-in tests; no new dependencies.

## Global Constraints

- Azure Tags remain the only source for bin mapping; never map or canonicalize from an object name.
- A no-object, ambiguous-object, unclear-object, or invalid/out-of-crop detection returns no result and no bin.
- A selected object with unmappable tags uses `พบวัตถุ แต่ยังยืนยันวัสดุ/ถังไม่ได้`.
- `azure_objects` entries include `object_name`, `confidence`, `bounding_box`, `coordinate_space="original_image"`, and `selected`.
- Bounding boxes are converted from central-crop pixels to original-image pixels using the exact crop origin; width and height are unchanged.
- Persist in existing inference JSONL/history only; do not change SQLite schema or stored original image.
- Keep current Azure API version, endpoint, credentials, and single request; add no dependencies or live-Azure tests.
- Preserve the working-tree-only handoff; do not commit or push.

---

### Task 1: Test and implement Azure object extraction and selection

**Files:**
- Modify: `internal_api/azure_tags.py`
- Create: `internal_api/azure_objects.py`
- Modify: `internal_api/Dockerfile`
- Test: `internal_api/tests/test_azure_tags.py`
- Create: `internal_api/tests/test_azure_objects.py`
- Modify: `internal_api/tests/test_container_import.py`

**Interfaces:**
- `crop_image_to_scan_zone(image_bytes, mime_type) -> CentralScanCrop`, with crop bytes/MIME and original dimensions/crop bounds.
- `adapt_azure_tags(raw_response, crop) -> dict`, retaining `azure_tags` and adding validated `azure_objects` with unselected candidates.
- `select_primary_azure_object(objects, confidence_threshold) -> AzureObjectSelection`, returning status, objects with selected flags, and the single selected object if one qualifies.

- [ ] Add a fake-client request test asserting `features=tags,objects` and all existing request fields remain unchanged.
- [ ] Add adapter tests for valid detections, malformed boxes, boxes outside crop bounds (including an invalid box beside a valid candidate), label confidence ties, and crop-to-original offset conversion (e.g. a 1280x720 source has crop origin `(256,108)`).
- [ ] Add resolver tests: one candidate at/above threshold is selected; two qualifying candidates yield ambiguous with none selected; no detections yields no-object; only low-confidence or unclear labels yield unclear with none selected.
- [ ] Run `python3 -m unittest internal_api.tests.test_azure_tags internal_api.tests.test_azure_objects` and verify the new assertions fail before implementation.
- [ ] Implement the crop metadata type and reuse its exact bounds for cropping and coordinate conversion.
- [ ] Change the fixed Azure feature query from `tags` to `tags,objects`; validate each object box and nested tag/confidence before producing normalized entries.
- [ ] Select only when exactly one clear object meets the existing location `confidence_threshold`; mark every other candidate `selected=false`.
- [ ] Add the new production module to the backend Docker `COPY` list and update the container-import assertion.
- [ ] Run the focused backend tests and verify they pass.

### Task 2: Gate `/predict` on one selected object and persist the result

**Files:**
- Modify: `internal_api/app.py`
- Modify: `internal_api/scan_history.py`
- Test: `internal_api/tests/test_azure_predict_flow.py`
- Test: `internal_api/tests/test_scan_database.py`

- [ ] Update fake Azure payloads in the flow tests to include one valid central object where the test expects tag mapping.
- [ ] Add failing flow tests proving no selected object, multiple qualifying objects, an out-of-crop box, and a below-threshold object return no bin even when tags contain `glass bottle`.
- [ ] Add failing tests proving a selected `bottle` object plus only a `bottle` tag does not map, while a selected object plus exact `glass bottle` tag maps Bin 5 from tags.
- [ ] Add a failing test for selected object plus unknown tag returning the exact Thai message and no bin.
- [ ] Add assertions that `azure_objects` and `azure_object_status` are returned, the selected flag is persisted to JSONL, and scan-history metadata exposes the normalized objects.
- [ ] Run `python3 -m unittest internal_api.tests.test_azure_predict_flow internal_api.tests.test_scan_database` and verify the new assertions fail before implementation.
- [ ] Call the object resolver after Azure adaptation. If its status is not selected, return the existing no-result/unknown envelope with no bin and skip tag-to-bin resolution. If selected, run the unchanged exact tag resolver.
- [ ] Set the required selected-object/unmapped-tag message; persist `azure_objects` and object status through `_safe_inference_record` and include them in the scan-history metadata whitelist.
- [ ] Run the focused flow/history tests and verify they pass.

### Task 3: Preserve and display only the selected object in the frontend

**Files:**
- Modify: `Frontend/src/lib/wasteClassification.js`
- Modify: `Frontend/src/components/WasteResult.js`
- Test: `Frontend/src/lib/azureTags.test.js`
- Modify: `Frontend/e2e/results.spec.js`

- [ ] Add failing normalization tests for `azure_objects` and the selected object's original-image coordinates.
- [ ] Add a result test that accepts multiple stored detections but displays only the entry with `selected === true`; assert no object label appears when none is selected and no-bin message appears for an unmapped tag.
- [ ] Run the focused Node test before implementation and verify it fails.
- [ ] Preserve `azure_objects` in authoritative response normalization; render only the selected item's name, confidence, and bounding box coordinates with an accessible label. Leave tag-to-bin presentation authoritative and unchanged.
- [ ] Run `node --test Frontend/src/lib/azureTags.test.js` and, if installed, the focused Playwright result test.

### Task 4: Contract and final proof

**Files:**
- Modify: `internal_api/API_CONTRACT.md`
- Modify: `internal_api/PHASE4_STORAGE.md`
- Modify: `DEPLOYMENT_AZURE_POC.md`

- [ ] Document the `azure_objects` shape, original-image coordinate space, object gate statuses, and selected-object/unmapped-tag message.
- [ ] Run `python3 -m unittest internal_api.tests.test_azure_tags internal_api.tests.test_azure_objects internal_api.tests.test_azure_predict_flow internal_api.tests.test_scan_database internal_api.tests.test_container_import`.
- [ ] Run `node --test Frontend/src/lib/azureTags.test.js Frontend/src/lib/singleObjectGate.test.js` and attempt the focused Playwright result test only if its dependency is present.
- [ ] Run `git diff --check`; inspect the final changed paths to ensure unrelated existing user changes remain untouched.
- [ ] Do not call Azure live, alter SQLite schema, or modify Compose/configuration for this feature.
