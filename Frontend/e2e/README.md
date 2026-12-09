# Playwright UI tests

## Run

Use the isolated runner from the repository root (existing Python/Node dependencies and Playwright Chromium must be installed):

```sh
npm --prefix Frontend run build
.venv/bin/python Backend/internal_api/scripts/run_back_office_e2e.py
```

The runner creates random test-only credentials and sessions, a private temporary SQLite database/storage tree, and loopback-only backend/frontend processes on unused ports. It blocks ALL backend AI networking, verifies configuration/session persistence across a backend process restart, and then runs both browser projects. Legacy Ollama is explicitly opted into only inside this test environment for backward-compatibility coverage; production provider choices are Qwen/LiteLLM and approval-gated Azure OpenAI. It stops its own processes on completion. Logs, reports and failure artifacts are retained in the printed temporary directory, not the repository's tracked report files.

Do not target a deployed application: these tests now include real authentication and configuration writes, strictly against the isolated test database. Existing History/Review content and annotation calls remain mocked. Running Playwright directly requires equivalent isolated setup and `ECOAICLE_E2E_SESSION`/`ECOAICLE_E2E_PASSWORD`; there are no reusable test credentials.

## Coverage

35 cases run against desktop Chromium and mobile Chromium (Pixel 7 emulation), 70 executions total:

- Kiosk welcome, scan entry, and camera-denied handling.
- About page: all ten destinations, fallback documentation, safe external link.
- Unknown-page 404.
- Result rendering and real sticker-image loading for all ten backend-provided bins.
- Missing/malformed session data, explicit unknown fallback, missing mapping, API error.
- Object-removal reset, navigation back to welcome, stored-result clearing.
- History list, detail dialog, closing, refresh, status/category/review filters, pagination.
- History empty state, POC dataset switch, 404/500 handling and recovery.
- Review metrics, queue detail, status filtering, authenticated read-only reviewer identity.
- Confirm/correct/unreviewable annotation payloads; no browser-asserted reviewer persistence.
- Unauthenticated page redirects and administrative API rejection.
- Login/logout, saved configuration/history and reload persistence.
- Connection-test feedback using mocks, never real inference.
- Disabled Azure selection until approval; synthetic browser fixtures exercise Azure provider/model selection, timeout, text-probe feedback and save without changing the server approval gate.
- Empty/error review queues and error-explorer navigation/filtering.

History and review API calls are intercepted with deterministic fixtures. Annotation POSTs never reach the backend. Result tests seed session storage. Only the runner's temporary configuration, sessions and test account are changed; existing application records are not touched. Screenshots, videos, traces and the HTML report use the runner's private temporary artifact directory.

## Scope limitations

These are UI regression tests, not proof that every application behavior works. They do not validate real AI accuracy, backend persistence, physical camera hardware, touchless motion/frame-quality gates, real capture-to-prediction requests, preparation guidance, or all browser engines. Mobile runs are emulation, not a physical phone. Use `npm test` for existing library tests and `Frontend/CAMERA_PILOT_TESTS.md` for hardware acceptance checks. Real backend integration testing should use an isolated test dataset before enabling writes.
