# Corporate SSO, OAuth client and security

[Documentation index](README.md)

## Evidence and original documentation

Current implementation: `Backend/internal_api/corporate_auth.py`, `authorization.py`, `web_security.py`, `back_office.py`, and `Frontend/app/auth/callback/route.js`.

The original in-repository SSO access-policy/debug notes are preserved verbatim at [`archive/corporate-sso-debug.md`](archive/corporate-sso-debug.md). Relevant protocol and policy information is consolidated here. `corporate_auth.py` refers to an attached **AppCloudDD OAuth guide**, but no standalone copy was found in the inspected working tree or reachable documentation filenames/history. That external original cannot be reproduced or claimed preserved from unavailable material. Obtain the owner-approved original client guide/registration record and compare it with this source-verified contract before production acceptance. No client IDs, tokens or secrets are reproduced here.

## Access policy

**Every successfully authenticated corporate identity with a valid subject and display name receives Back Office access.** Provider role claims are ignored: no corporate administrator role is configured, mapped or required. The application stores internal `administrator` permission for all valid corporate identities to preserve its shared authorization contract.

This is broad corporate access, not role-based restriction to a selected administrative group. Security owners must explicitly accept that policy. The backend still checks application sessions on protected routes; arbitrary headers, JWT-looking strings, API keys and old shared reviewer tokens do not authenticate administrators.

## Confirmed public URLs and registration status

The project owner confirms production base URL **`https://ecocaicle.appclouddd.com`** and registered callback **`https://ecocaicle.appclouddd.com/auth/callback`**; local development uses **`http://localhost:3002`** and registered callback **`http://localhost:3002/auth/callback`**.

This confirms intended public URLs and callback registration, not successful live DNS/TLS, proxy routing, provider access or login. Deployment still needs independent connectivity and end-to-end SSO acceptance. Supply Origin and redirect settings through environment variables as shown in [configuration](configuration.md#confirmed-public-urls-and-registered-callbacks); do not introduce environment-specific literals into application logic.

## Source-verified provider/client contract

| Item | Implemented value/behavior |
|---|---|
| Provider | AppCloudDD accounts service, external to this repository |
| Authorization endpoint | `https://accounts.appclouddd.com/oauth/authorize` |
| Token endpoint | `https://accounts.appclouddd.com/oauth/token` |
| Profile/validation endpoint | `https://accounts.appclouddd.com/api/user` |
| Grant | Authorization Code with S256 PKCE |
| Scope | `openid` |
| Development callback | **`http://localhost:3002/auth/callback`** |
| Production callback | **`https://ecocaicle.appclouddd.com/auth/callback`** |
| Client setting | `ECOAICLE_CORPORATE_OAUTH_CLIENT_ID` |
| Redirect setting | `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI`, exact environment/callback match required |
| Client secret | Not sent or resolved by this adapter; PKCE code exchange includes client ID/verifier, not a client secret |
| Provider token storage | Access token transient in backend memory only; no access/refresh token persisted or sent to browser |

The confirmed production hostname spelling is exactly `ecocaicle`. Source reads public Origin and callback from `ECOAICLE_ADMIN_ORIGIN` and `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI`. It requires the callback to equal the configured Origin plus `/auth/callback` exactly, without deriving either value from request/forwarded headers. Production requires HTTPS; development is restricted to loopback origins. There are no environment-specific domain literals in this validation. Changing domains still requires provider registration and approved environment configuration. Environment must be exactly `development` or `production` for `_oauth_profile()`.

The scope does not imply implemented OIDC discovery, ID-token/JWT signature verification, JWKS handling or refresh flow. This client validates identity using the documented bearer-authenticated `/api/user`, not an ID token. Provider endpoint contracts and registration are external dependencies, not established by source alone.

## End-to-end flow

```mermaid
sequenceDiagram
  participant B as Browser
  participant N as Next.js
  participant F as FastAPI
  participant D as SQLite
  participant P as AppCloudDD
  Note over B,N: Production base: https://ecocaicle.appclouddd.com
  Note over B,N: Local base: http://localhost:3002
  Note over B,P: URLs and callback registration confirmed; live connectivity unverified
  B->>N: POST /api/auth/sso-start with Origin
  N->>F: POST /auth/sso-start
  F->>F: Check exact Origin and client/callback profile
  F->>D: Store state hash, binding hash, PKCE verifier, redirect, 5-minute expiry
  F-->>B: authorization_url + HttpOnly transaction cookie (via Next)
  B->>P: Redirect with state and S256 challenge
  alt Production registered callback
    P-->>B: https://ecocaicle.appclouddd.com/auth/callback (code and state)
  else Local registered callback
    P-->>B: http://localhost:3002/auth/callback (code and state)
  end
  B->>N: Callback with transaction cookie
  N->>F: Callback query + transaction cookie; manual redirects
  F->>D: Atomically consume matching unexpired transaction
  F->>P: Form POST code/client_id/redirect_uri/code_verifier
  P-->>F: Bearer access token
  F->>P: GET /api/user with Bearer token
  P-->>F: Identity profile
  F->>F: Validate subject and display name; ignore roles
  F->>D: Store hashed opaque application session
  F-->>N: 303 /back-office; clear transaction cookie, set session
  N-->>B: Allowlisted redirect and Set-Cookie headers
```

Authorization request parameters: `response_type=code`, `client_id`, exact `redirect_uri`, `scope=openid`, `state`, `code_challenge`, `code_challenge_method=S256`.

Token request is form-encoded with `grant_type=authorization_code`, `code`, `client_id`, `code_verifier`, `redirect_uri`; profile GET carries `Authorization: Bearer <access_token>`. Both provider requests refuse redirects, use 10-second deadlines and a 1 MiB response bound. Token response must contain nonempty safe string `access_token` and case-insensitive `token_type=bearer`.

Profile subject `id` must be nonempty string or integer (not boolean), stringified ≤512 characters. Display name is nonempty stripped `username` or fallback `name`, ≤256 characters. Control characters are rejected. Roles are not logged or consulted.

## Transactions, cookies and sessions

| Item | Behavior |
|---|---|
| State | 32 random bytes encoded URL-safe (43 characters); hash stored, single use |
| PKCE verifier | URL-safe random verifier, S256 challenge; transient verifier stored until transaction consumption/expiry |
| Transaction TTL | 300 seconds |
| Transaction cookie | `ecoaicle_oauth_tx`, HttpOnly, SameSite=Lax, path `/auth/callback`, Secure in production |
| Session cookie | `ecoaicle_session`, HttpOnly, SameSite=Lax, path `/`, Secure in production |
| Session TTL | 8 hours (`admin_auth.SESSION_SECONDS`), opaque token; SHA-256 token hash in SQLite |
| CSRF | Random per-session value stored in DB and returned by `/auth/me`; required header for protected mutations |
| Logout | Deletes current application's session row and cookie; no implemented corporate/global provider logout |
| Cleanup | Expired corporate transactions/sessions cleaned at startup and SSO start; expiry always checked on authentication |

State is bound to the browser by a separate cookie binding hash. Transaction consumption uses `BEGIN IMMEDIATE` and deletes the row before provider exchange, so replay or retry after consumption fails. A failed exchange requires starting a new login. Duplicate/missing/malformed callback parameters are rejected. Session cookies are not signed JWT claims and cannot be constructed from client-side identity fields.

`Frontend/app/auth/callback/route.js` forwards only the well-formed transaction cookie, follows no upstream redirect, and permits only `/back-office` or fixed login-error targets. Its 25-second proxy deadline accommodates the sequential token and userinfo requests (10 seconds each) plus overhead. Failure redirects are relative to preserve the browser's public origin even when Next sees an internal proxy hostname.

## Authorization, Origin and CSRF

`authorization.require_admin()` requires internal `administrator`. For non-GET/HEAD/OPTIONS requests it checks exact Origin against `ECOAICLE_ADMIN_ORIGIN` and constant-time CSRF equality. `web_security.public_origin()` accepts HTTPS, or HTTP only on loopback, without credentials/path/query/fragment. Missing Origin is rejected; forwarding/spoofed identity headers are not a substitute.

Protected families: `/admin`, `/review`, `/scan-history`, plus authenticated `/auth/me` and logout. Pages validate sessions server-side before rendering. Stored image access applies the same authentication and path containment restrictions. Feature flags are not access control.

`/predict`, `/health` and the kiosk are not session-protected. There is no implemented inference rate limiter or kiosk authorization token. Restrict network exposure/egress at the deployment boundary; exposing private FastAPI endpoints or an unrestricted public kiosk can incur inference/storage abuse.

## Local-development authentication

`admin_auth.py` is enabled only when `ECOAICLE_LOCAL_AUTH_ENABLED=1` **and** environment is development/test. Production cannot opt in, and root Compose hard-disables it. No default account exists. Provisioning is interactive; password hashes use scrypt N=131072/r=8/p=1, per-password salt, with bounded password workers. Login limits are five attempts per peer/username bucket per 15 minutes; true network peer is used, not forwarded IP. Sessions are hashed/revocable; local cookies are SameSite=Strict with Secure determined by configured HTTPS origin.

This retained adapter is test/development compatibility, not a corporate fallback. Normal Next auth proxy does not expose password login.

## Logging and credential handling

- `RedactAccessQuery` strips query strings from Uvicorn access log arguments. It does not sanitize old logs, Nginx logs, browser history, third-party tracing or every frontend log.
- OAuth diagnostics record stage/outcome and identity-valid boolean, not identity claims, codes, state, provider tokens or raw provider exceptions.
- Callback responses use no-store and no-referrer. Reverse-proxy logging must independently omit OAuth queries/cookies; no Nginx config is checked in.
- Configuration audit details use an allowlist and secret-like key filtering. User notes/identity labels still require privacy controls.
- Credentials resolve server-side only; optional `_FILE` sources are not automatically mounted by Compose.
- TLS verification is enabled; provider redirects are refused. Do not disable certificate validation as a troubleshooting workaround.

## Production investigation and pending fixes

Read-only container inspection and public requests established:

- The public kiosk `/` returned 200 and still contained `tt-admin-entry`, whereas current source removes that link. The running frontend image ID begins `2b7fc4af541a`; its compiled home route still contains the old entry.
- Production `/login` returned 200. `POST /api/auth/sso-start` with Origin `https://ecocaicle.appclouddd.com` returned **403 `invalid_origin`**, before any provider authorization/code exchange.
- The running backend image ID begins `422a427945cd`, has no OCI revision label, and its source hashes differ from the working tree. Its environment selects `development`, allowed Origin `http://localhost:3002`, and callback `http://localhost:3002/auth/callback`; its OAuth cookies are therefore not Secure. This is the exact observed production flow blocker, not a provider-role failure.
- The running OAuth profile uses authorization endpoint `https://accounts.appclouddd.com/oauth/authorize`, `response_type=code`, `scope=openid`, S256 PKCE and the **localhost** redirect. No authorization URL is returned to the production browser because the Origin check rejects the start request first. Client ID/state/challenge values were not logged.
- Callback routing is reachable: a bare public `/auth/callback` request returns the expected 303 login failure without a code/state. Existing backend logs show prior token-exchange/userinfo/session successes, but do not establish a successful login through the registered production callback.
- The ignored root `.env` also had conflicting production callback/localhost Origin and duplicate development-mode entries. Pending local configuration now has one production mode, production Origin and registered production callback. Rendered Compose was checked without printing secrets. This does not update any running container or the external Infisical source of truth.

Source fixes remove kiosk admin/login navigation, enforce environment-owned same-origin callback validation, keep callback-error redirects relative, and increase callback proxy timeout. State, S256 PKCE, cookie binding, single-use consumption, token/profile validation, hashed sessions, logout and Origin/CSRF remain enforced.

Validation: **190 backend tests, 57 frontend tests, production frontend build, and 78 isolated Chromium E2E cases passed**. The production-callback regression traces authorization parameters, transaction-bound verifier, exact token-exchange redirect, identity retrieval, Secure session creation, authenticated access, CSRF/logout and replay rejection using mocked provider calls. No live corporate code/token was obtained or exchanged, and no image was deployed. The running images remain stale; live end-to-end production login must be accepted only after a separately authorized rollout with the corrected environment.

## Security acceptance gaps

No verified penetration test, CSP/HSTS/Nginx hardening, dependency/image vulnerability acceptance, SSO registration audit, inference abuse controls, encryption-at-rest, automatic retention or backup revocation procedure is provided. The broad corporate-access policy and images potentially containing people/background require explicit owner approval. See [handoff checklist](handoff.md).
