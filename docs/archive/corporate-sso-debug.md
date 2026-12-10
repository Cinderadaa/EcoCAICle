# Corporate SSO access policy

## Policy

Every successfully authenticated corporate user with a valid identity can access
Back Office. Provider role claims are ignored entirely: no role field is required,
validated, mapped, or logged. There is no corporate administrator-role setting.

A valid identity still requires a nonempty subject (`id`) and display name
(`username` or `name`), with the existing size and control-character limits.
Invalid identity data redirects to `/login?error=unauthorized`; this is no longer
a corporate-role denial.

Corporate sessions retain the internal `administrator` permission solely for
compatibility with the shared Back Office API/session contract. This permission is
granted to every authenticated corporate identity, not derived from provider
roles. Isolated local-development authentication and its authorization rules are
unchanged.

## Preserved security

- SSO start requires the exact configured public Origin.
- Authorization Code flow uses S256 PKCE and the exact registered callback URI.
- State is expiring, single-use, and bound to an HttpOnly browser cookie.
- Token exchange and bearer-authenticated `/api/user` retrieval are required.
- Provider tokens are transient, never stored or returned to the browser.
- Application sessions remain opaque, hashed, expiring, and revocable.
- Production cookies remain Secure and HttpOnly, with SameSite=Lax.
- Protected endpoints require authentication; mutations require Origin and CSRF.
- Uvicorn access queries are redacted; diagnostics do not expose OAuth secrets or
  identity/role claim values. Historical logs are not retroactively sanitized.

## Verification

Run from the repository root:

```sh
PYTHONPATH=Backend .venv/bin/python tests/backend/run_tests.py --suite integration
cd Frontend && pnpm test
```

Route integration tests mock only provider calls and exercise SSO start, PKCE
exchange arguments, callback, session creation, authenticated Back Office access,
CSRF rejection, logout/revocation, and state replay rejection. Missing and arbitrary
role claims permit access; invalid identities, invalid tokens, and provider
failures remain rejected. Query-redaction tests use the real Uvicorn formatter.

This verifies the application flow without logging into a real corporate account.
Source changes require deployment before they affect running containers. No
infrastructure topology, proxy settings, or live services need modification for
this policy change; only obsolete role-setting references were removed from
Compose, the environment template, and the deployment assertion.
