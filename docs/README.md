# EcoAICle documentation

## Reading paths

**Developer:** [onboarding](onboarding.md) → [architecture](architecture.md) → [frontend](frontend.md)/[backend](backend.md) → [API contracts](api-contract.md) → [testing](testing-troubleshooting.md).

**Handoff:** [configuration](configuration.md) → [database](database.md) → [authentication/security](authentication-security.md) → [deployment path](deployment.md) → [owner checklist](handoff.md).

**AI/policy maintainer:** [AI providers](ai-providers.md) → [mapping](mapping.md) → [API](api-contract.md).

## Current guides

- [Onboarding](onboarding.md)
- [Architecture](architecture.md)
- [Frontend](frontend.md)
- [Backend](backend.md)
- [API contracts](api-contract.md)
- [Database and migrations](database.md)
- [AI providers](ai-providers.md)
- [Mapping and rulebooks](mapping.md)
- [Authentication and security](authentication-security.md)
- [Configuration](configuration.md)
- [Gated deployment](deployment.md)
- [Testing and troubleshooting](testing-troubleshooting.md)
- [Handoff readiness](handoff.md)
- [Evidence scope](provenance.md)
- [Archived historical documents](archive/)

## Confirmed public URLs

Production: `https://ecocaicle.appclouddd.com`, registered callback `https://ecocaicle.appclouddd.com/auth/callback`. Local development: `http://localhost:3002`, registered callback `http://localhost:3002/auth/callback`.

These owner-confirmed URLs and registrations do not establish live connectivity. Supply public Origin/callback via environment variables; see [configuration](configuration.md#confirmed-public-urls-and-registered-callbacks). Historical archive statements remain historical, not current registration evidence.

## Evidence rules

- **Implemented** means present in the working tree, not deployed or externally approved.
- **Tested** means the named local/synthetic checks ran; it does not imply production identity, AI, network, or data readiness.
- **Blocked / not verified** items are listed in [handoff readiness](handoff.md).
- Archived documents preserve superseded information and must not be treated as current operational instructions.

The working tree contains a broad pre-existing application refactor plus handoff hardening. No commit, push, production deployment, live migration, or shared-infrastructure change was performed.
