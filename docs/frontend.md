# Frontend architecture

[Documentation index](README.md)

## Framework and layout

`Frontend/package.json` declares Next.js 14.2.10, React 18.3.x, TypeScript, and Playwright. The application uses the App Router under `Frontend/app/`, JavaScript client components plus a TypeScript classification handler. Imports use the `@/` aliases defined by `Frontend/tsconfig.json`. Global presentation is in `app/layout.js` and `app/globals.css`; static bin stickers/icons live in `Frontend/public/`.

`Frontend/next.config.js` enables React Strict Mode, uses `.next-dev` for development and `.next` for production, and loads only approved frontend variables from the root `.env`. There is no active Supabase client usage in the inspected application source despite its package dependency.

## Page and route inventory

All paths in this table are relative to `Frontend/`.

| Browser URL | Source | Responsibility / access |
|---|---|---|
| `/` | `app/page.js` | Public camera kiosk; inline capture, analysis and result flow |
| `/result` | `app/result/page.js`, `result.js` | Public stored-result compatibility view; sessionStorage normalization/reset |
| `/about` | `app/about/page.js` | Public explanation of waste destinations |
| `/login` | `app/login/page.js` | Corporate SSO entry/error presentation |
| `/auth/callback` | `app/auth/callback/route.js` | Public OAuth redirect handler, strict upstream redirect allowlist |
| `/back-office` | `app/back-office/page.js` | Protected AI provider/model/timeout configuration and test/save/history |
| `/back-office/locations` | `app/back-office/locations/page.js` | Protected location create/edit/deactivate |
| `/back-office/locations/[id]` | `app/back-office/locations/[id]/page.js` | Protected location-specific detail |
| `/back-office/bins` | `app/back-office/bins/page.js` | Protected bin metadata/create/edit/deactivate |
| `/back-office/rulebooks` | `app/back-office/rulebooks/page.js` | Protected visual/advanced JSON editor, simulation, publish, versions, rollback |
| `/back-office/audit-logs` | `app/back-office/audit-logs/page.js` | Protected configuration audit display |
| `/back-office/scan-history` | `app/back-office/scan-history/page.js` | Protected history in workspace; feature-gated |
| `/scan-history` | `app/scan-history/page.js`, `scan-history.js` | Protected standalone current/retrospective history, filters/details |
| `/review` | `app/review/page.js` | Protected review queue/dashboard |
| `/review/errors` | `app/review/errors/page.js` | Protected classification/mapping error explorer |

`app/back-office/layout.js`, `app/review/layout.js`, and `app/scan-history/layout.js` use server-side protection via `src/lib/adminSession.js` and shared layouts. `requireAdminPage()` validates cookie syntax, calls private `/auth/me` with a 5-second deadline and no cache, and redirects to `/login` unless the internal role is `administrator`. Backend authorization is still mandatory; a page guard is not an API boundary.

## Camera and state lifecycle

`app/page.js` owns the camera stream, device selection, retries, visibility recovery, presence/stability checks, capture, and stale-operation guards. Camera handling uses `src/lib/cameraLifecycle.js`; motion/pixel/brightness heuristics are not a semantic object detector. No active MediaPipe/YOLO browser detector establishes an exact object count.

```mermaid
stateDiagram-v2
  [*] --> SCANNING
  SCANNING --> CAPTURING
  SCANNING --> AUTO_RESET
  CAPTURING --> ANALYZING
  CAPTURING --> ERROR
  ANALYZING --> RESULT
  ANALYZING --> ERROR
  RESULT --> AUTO_RESET
  ERROR --> AUTO_RESET
  AUTO_RESET --> SCANNING
```

`src/lib/ttState.js` defines these allowed transitions and the outer `idle`, `scan`, `result` states. State/results use `sessionStorage` keys including `tt:state` and `tt:last`; browser result data is ephemeral, not an audit record. Captures are canvas images, with the home capture helper limiting the longest dimension to 1280. Backend preprocessing is independent.

`src/lib/predictRequest.js` uses a **180,000 ms** request deadline and scan-cycle headers. Next's upstream deadline is 185,000 ms. Older comments/documents referring to a 30-second UI deadline are not the current helper constant. Home uses `SCAN_RESET_SECONDS=15`; the standalone result helper uses `RESULT_RESET_SECONDS=10`. Do not assume one reset timer applies to every view.

## Components and libraries

| Source under `Frontend/` | Purpose |
|---|---|
| `src/components/WasteResult.js` | Shared result presentation using normalized classification and backend mapping |
| `src/components/BinSticker.js` | Destination sticker assets |
| `src/components/PreparationFlow.js` | Food/liquid separation and mapped-container steps |
| `src/components/ResultCountdown.js` | Result countdown |
| `src/components/GlobalDisclaimer.js` | Shared limitations/disclaimer |
| `src/components/AdminLayout.js`, `AdminLogout.js` | Protected workspace shell/logout |
| `src/components/admin/AdminWorkspace.js` | React context for location selection and persisted location/bin/config loading |
| `src/components/admin/UI.js` | Shared headings, notices, modals, badges and audit table |
| `app/components/review/ReviewDashboard.js` | Implemented queue/errors dashboard and annotations |
| `src/components/review/ReviewDashboard.js` | Compatibility re-export, not a second implementation |
| `src/lib/wasteClassification.js` | Canonical/legacy response normalization; preserve error/unknown distinction |
| `src/lib/resultFlow.js`, `resultPresentation.js` | Result validity, reset and display decisions |
| `src/lib/preparationGuidance.js` | Preparation presentation helpers |
| `src/lib/reviewDashboard.js`, `scanHistoryStatus.js`, `pocScanHistory.js` | Dashboard/history filtering and presentation |
| `src/lib/adminClient.js` | Session/CSRF-aware administrative requests |
| `src/lib/adminProxy.js`, `scanHistoryProxy.js`, `proxyError.js` | Server-side bounded proxy and safe error helpers |

Workspace selection changes the administrative editing context only. It does not change the kiosk's trusted deployment location. Rulebook forms preserve built-in safety rules, provide custom conditions/preparation guidance, and expose advanced full JSON import/editing; backend validation remains authoritative.

## Server-side API proxies

| Next handler | Backend target |
|---|---|
| `app/api/classify/route.ts` | `POST /predict` |
| `app/api/admin/[...path]/route.js` | Allowlisted `/admin/...` resources |
| `app/api/auth/[action]/route.js` | GET `me`, legacy `sso-callback`; POST `sso-start`, `logout` |
| `app/auth/callback/route.js` | GET `/auth/callback`, manual redirect handling |
| `app/api/review/[...path]/route.js` | Validated queue/metrics/errors/annotations/image paths |
| `app/api/scan-history/route.js` | GET `/scan-history` |
| `app/api/scan-history/[requestId]/image/route.js` | GET `/scan-history/images/{requestId}` |
| `app/api/scan-history/poc/route.js` | GET `/scan-history/poc` |
| `app/api/scan-history/poc/[requestId]/image/route.js` | GET `/scan-history/poc/images/{requestId}` |

Only a syntactically valid `ecoaicle_session` cookie and Origin/CSRF proof are forwarded for administrative calls. Arbitrary identity headers/shared reviewer credentials are not synthesized. OAuth callback forwards only the transaction cookie; it relays the allowlisted relative 303 target and multiple Set-Cookie headers.

`proxyAdmin()` permits 8192-byte JSON bodies and has a 15-second upstream deadline; review allows 65536-byte bodies; FastAPI administrative parsing allows 1 MiB. Consequently a configuration accepted directly by the backend can be too large for the browser admin proxy. See [API contracts](api-contract.md).

## Frontend limitations

- Primarily Thai user-facing strings; this documentation is English, not a localization implementation.
- Camera permissions/device names, lighting and physical hardware require field acceptance.
- `NEXT_PUBLIC_*` values used in client bundles are normally compiled at build time; Compose runtime variables alone need not update them.
- Client confidence/display preferences do not override backend bin mapping.
- No production browser/visual accessibility certification is implied by the E2E suite.
