# Playwright UI tests

## Run

Start the application separately on http://localhost:3002 (`npm run dev` in `Frontend`), then:

```sh
cd Frontend
npm ci
npx playwright install chromium --only-shell
npm run test:e2e
npm run test:e2e:report
```

For interactive/headed UI mode, install the full browser with `npx playwright install chromium`, then run `npm run test:e2e:ui`.

```sh
# One project or spec
npm run test:e2e -- --project=chromium
npm run test:e2e -- e2e/history.spec.js
# Another running environment
PLAYWRIGHT_BASE_URL=http://localhost:3002 npm run test:e2e
```

## Coverage

31 cases run against desktop Chromium and mobile Chromium (Pixel 7 emulation):

- Kiosk welcome, scan entry, and camera-denied handling.
- About page: all ten destinations, fallback documentation, safe external link.
- Unknown-page 404.
- Result rendering and real sticker-image loading for all ten backend-provided bins.
- Missing/malformed session data, explicit unknown fallback, missing mapping, API error.
- Object-removal reset, navigation back to welcome, stored-result clearing.
- History list, detail dialog, closing, refresh, status/category/review filters, pagination.
- History empty state, POC dataset switch, 404/500 handling and recovery.
- Review metrics, queue detail, status filtering, reviewer validation.
- Confirm/correct/unreviewable annotation payloads, reviewer persistence.
- Empty/error review queues and error-explorer navigation/filtering.

History and review API calls are intercepted with deterministic fixtures. Annotation POSTs never reach the backend. Result tests seed session storage. Tests do not delete or change existing records. Screenshots, videos and traces are retained on failure; the HTML report is written to `Frontend/playwright-report/`.

## Scope limitations

These are UI regression tests, not proof that every application behavior works. They do not validate real AI accuracy, backend persistence, physical camera hardware, touchless motion/frame-quality gates, real capture-to-prediction requests, preparation guidance, or all browser engines. Mobile runs are emulation, not a physical phone. Use `npm test` for existing library tests and `Frontend/CAMERA_PILOT_TESTS.md` for hardware acceptance checks. Real backend integration testing should use an isolated test dataset before enabling writes.
