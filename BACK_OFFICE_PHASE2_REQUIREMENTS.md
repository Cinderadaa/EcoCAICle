# Back Office follow-up backend requirements

The current redesign intentionally adds no persistent schemas, migrations, or writes for location, bin, or rulebook configuration. The location and rulebook editors keep draft state in the browser tab. Their publish and rollback affordances are explicitly local previews; only the existing AI configuration API retains server-backed save, history, and health-check behavior.

Before production multi-location administration, implement and review:

1. Authenticated, CSRF-protected, audit-attributed location CRUD with immutable identifiers, status, descriptions, and optimistic versions.
2. Per-location bin sets with unique stable IDs and display order; category and instruction metadata; safe deactivation checks against every mapping, fallback, and preparation reference.
3. Versioned rulebook drafts and published snapshots. Reuse `Backend/internal_api/mapping_config.py` validation and `MappingService` evaluation semantics, including object aliases, confidence exceptions, per-material thresholds, conditions, preparation, and fallback. Validate all active bin references atomically at publish.
4. An explicit trusted location-resolution policy. Keep AI provider/model settings independent of site bins. Do not trust a browser-supplied location as authoritative for kiosk predictions.
5. Authenticated list/detail, audit, version-history, rollback, and read-only simulation endpoints, with pagination, concurrency control, and provenance.
6. Review location-filter support for Scan History only after its backend query contract supports it. Review queue already accepts a location filter. The Audit Logs page currently has no supported endpoint.
7. Define stable schemas and migration/rollback strategy only after approval. No database migration or production configuration write was made in this UI iteration.
