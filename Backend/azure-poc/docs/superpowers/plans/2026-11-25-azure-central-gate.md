# Azure Central Gate and Crop Implementation Plan

> **For agentic workers:** Execute this plan inline in the current checkout. Do not commit or push.

**Goal:** Add a conservative single-foreground gate and in-memory central crop before Plan B Azure Tags while preserving exact config mapping and existing UI/persistence contracts.

**Architecture:** The browser camera path samples the configured central scan zone and rejects frames that do not contain one dominant, stable foreground component. The backend retains the original upload for storage and sends only an in-memory central crop to the existing Azure Tags client. Existing normalized exact-tag mapping and UI rendering remain unchanged.

**Tech Stack:** Existing browser canvas APIs, Python Pillow already present in `internal_api/requirements.txt`, existing AzureTagsClient.

## Global Constraints

- Plan B only; do not change Plan A.
- Do not change Azure request endpoint, headers, API version, mapping config, SQLite schema, Docker ports, or UI layout.
- Do not use YOLO or add a detection dependency.
- Preserve the original uploaded image in existing storage; crop only in memory for Azure.
- Fail closed: rejected/multiple/unclear foreground must not call Azure.
- Exact normalized tag mapping and Bin 1 prevention remain unchanged.

---

### Task 1: Add failing in-memory crop tests

**Files:**
- Modify: `internal_api/azure_tags.py`
- Test: `internal_api/tests/test_azure_tags.py`

- [x] Add a test that creates a synthetic image in memory, calls `crop_image_to_scan_zone`, and verifies a 1280x720 input becomes 768x504 without writing a file.
- [x] Run the focused test and verify RED because the helper does not exist.
- [x] Implement the fixed central ROI `(20%, 15%)` through `(80%, 85%)` using Pillow and `BytesIO`; return JPEG bytes and `image/jpeg`.
- [x] Run the focused test and verify GREEN.

### Task 2: Integrate backend crop without changing mapping

**Files:**
- Modify: `internal_api/app.py`
- Test: `internal_api/tests/test_azure_predict_flow.py`

- [x] Add a failing assertion that the fake Azure client receives the central crop dimensions while the flow still returns the same mapped Bin 5/2 behavior.
- [x] Call `crop_image_to_scan_zone` after validation/storage and before `AZURE_TAGS_CLIENT.analyze`.
- [x] Keep the original `image_bytes` for storage; pass only the crop bytes to Azure.
- [x] Record `azure_input_source="central_crop"` in the existing inference record without changing the SQLite schema.
- [x] Run the focused Azure flow tests and verify GREEN.

### Task 3: Add single-foreground gate

**Files:**
- Create: `Frontend/src/lib/singleObjectGate.js`
- Modify: `Frontend/src/lib/cameraLifecycle.js`
- Modify: `Frontend/app/page.js`
- Test: `Frontend/src/lib/singleObjectGate.test.js`
- Test: `Frontend/src/lib/cameraLifecycle.test.js`

- [x] Add pure tests for one dominant component passing, two separated components failing, and near-full-frame/person-like foreground failing.
- [x] Implement grayscale difference connected components on the existing 64x48 sample, with a fixed central scan-zone sample and fail-closed thresholds.
- [x] Extend `waitForStableCameraFrame` with an optional gate callback; existing callers without it retain current behavior.
- [x] Wire the live Plan B capture readiness path to the gate and central scan-zone reference. Rejected frames remain in the existing waiting state and do not call `captureAndScan`.
- [x] Run focused frontend tests and verify GREEN.

### Task 4: Final proof

- [x] Run backend focused tests, frontend focused tests, and `git diff --check`.
- [x] Build/restart only the backend if needed; do not call Azure as part of automated tests.
- [x] Confirm original-image file content/storage behavior is unchanged and no crop file is created.
- [x] Report the fixed ROI, gate method, evidence, and any conservative false-negative risk.
