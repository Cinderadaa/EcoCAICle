# Mapping engine, locations, bins and rulebooks

[Documentation index](README.md)

## Ownership and configuration

`Backend/internal_api/mapping_config.py` validates/normalizes configuration; `mapping_service.py` resolves immutable location configurations. `back_office_config.py` persists metadata, drafts and snapshots. AI never selects a physical bin, and generic `plastic` does not mean stretch-plastic Bin 3.

Runtime uses the published SQLite snapshot for deployment `ECOCAICLE_LOCATION_ID` (default `ICT-001`), reloaded per scan. JSON `Backend/internal_api/config/locations/ICT-001.json` and `examples/locations/ICT-001.json` are bootstrap/example inputs, not runtime hot-reload authorities.

A full configuration includes `schema_version`, `location_id`, `location_name`, `mapping_version`, `enabled`, bins, `classification_policy`, category mapping, object overrides, ordered rulebook and preparation. Validation checks references, supported taxonomy/condition fields, enabled destinations, safety structure and rule forms. Authenticated `/admin/mapping-schema` provides enums.

## Bootstrap ICT-001 policy

The following describes **checked-in bootstrap data**, not a verified production database:

- Location `ICT-001`, name `ICT Kiosk`.
- Mapping version `ICT-10-bin-v6`; rulebook version `ICT-physical-bin-rules-v4`.
- Global classification confidence threshold 0.70.
- Ten enabled bins with IDs `ICT-001-B01` through `ICT-001-B10`.

| Bin | Destination | Important constraints |
|---|---|---|
| 1 | General/landfill | Unknown, below-threshold or unsupported fallback; clearly empty medicine blister |
| 2 | PET beverage bottles | PET subtype/body evidence, compatible condition; narrow clean/dry 0.60 override |
| 3 | Stretch plastic | Flexible film/bag subtype only, not generic rigid plastic |
| 4 | Paper/cardboard | Compatible subtype/condition |
| 5 | Glass | Material evidence independent of liquid |
| 6 | Metal | Compatible material subtype |
| 7 | E-waste | Category or explicit configured object alias |
| 8 | RDF/fuel | Explicit clean/dry eligible subtype allowlist, not all plastic |
| 9 | Hazardous | Includes identified blister with medicine present/unknown, after confidence handling |
| 10 | Infectious | Category or configured alias safety route |

Do not implement this table as frontend routing logic. Published versions may differ; consume actual backend decisions.

## Resolution order

```mermaid
flowchart TD
  Input[Trusted location and normalized classifier evidence] --> Names[Configured object-name overrides]
  Names -->|Override accepted| Bin[Configured destination and audit reason]
  Names -->|No accepted override| Confidence[Configured narrow confidence overrides]
  Confidence -->|Accepted| Bin
  Confidence -->|Not accepted| Gate[Unknown / effective confidence gate]
  Gate -->|Unknown or low confidence| Fallback[Bin 1 fallback with explicit status/reason]
  Gate -->|Confirmed| Rules[Evaluate ordered rules / first match]
  Rules --> Bin
  Rules -->|No supported destination| Missing[Unavailable or configured fallback]
  Bin --> Prep[Optional safe preparation guidance]
```

Specific implemented behavior:

1. Reject location mismatch. Normalize category/subtype/condition/medicine/confidence. Visible food or liquid forces contaminated mapping condition.
2. Apply configured name overrides using their declared match type and minimum/bypass threshold. Bootstrap uses **contains**, not the old exact-name-only infectious override:
   - Phone aliases route e-waste Bin 7 with threshold bypass.
   - Computer-mouse aliases require ≥0.50 and route Bin 7.
   - Listed infectious aliases require ≥0.50 and route Bin 10.
   - Below global threshold, accepted overrides retain `low_confidence`, are not generic fallback, and use their configured `local_object_name_override_*` reason. The current low-confidence helper does not necessarily set the override audit flag true; retain reason/status as well.
3. Clean/dry PET category/subtype with no food/liquid and confidence ≥0.60 but <0.70 can use the narrow Bin 2 confidence override. It records rule/threshold metadata.
4. RDF threshold overrides for eligible clean/dry `rigid_plastic` and `plastic_straw` allow ≥0.60 when the RDF rule conditions apply. Other items use the global threshold.
5. Unknown/low-confidence cases fall back before ordinary ordered rules. A medicine blister below confidence threshold does not automatically bypass that gate.
6. Confirmed evidence evaluates ordered rules, first applicable match:
   - Identified medicine blister with `present`/`unknown` → Bin 9; `empty` → Bin 1.
   - Infectious → 10, hazardous → 9, e-waste → 7.
   - Compatible recyclable subtype → 2/3/4/5/6 for clean/dry or configured contaminated-with-preparation path.
   - RDF allowlist clean/dry → 8.
   - Explicit final fallback → 1 with reason.

RDF allowlist: multilayer packaging, snack/coffee sachets, refill pouch, non-recyclable foam, plastic-coated paper, non-recyclable dry plastic, rigid plastic, straw, spoon. PET and stretch plastic are not RDF subtypes. Unknown cleanliness is not clean/dry.

The current bootstrap allows contaminated recyclable routes only when a valid preparation path exists. Older documents saying **all contaminated plastic always goes to Bin 1** are superseded: a compatible PET/stretch-plastic recyclable route may be accepted after preparation. RDF still requires clean/dry in bootstrap configuration. Unsupported/unknown-condition items remain fallback.

Without an ordered rulebook, compatibility category mapping can serve other categories, but generic plastic still cannot choose a bin based on category alone.

## Custom rules

Custom ordered entries have `rule_type="custom"`, a unique rule ID/reason, destination and conditions. Supported conditions include category/subtype/condition/medicine arrays, food/liquid booleans, minimum confidence, eligible normalized object names. Contaminated custom matches require the preparation flag and an actual enabled preparation path.

Safety name/confidence handling and global confidence gating run before custom ordered entries. Rulebook validation/UI protect built-in safety rules; custom order is significant. Diagnostics identify potential `unreachable_rule`, `duplicate_rule`, `conflicting_rules` warnings. These are warnings, not a complete formal proof and not automatically a publication rejection. Review them explicitly.

## Preparation versus destination

`resolve_preparation()` combines food/liquid/visible contamination evidence, requires an enabled eligible category and confirmed non-fallback container mapping, then builds two steps:

1. Separate residue/liquid at `ICT-001-FOOD-LIQUID-SEPARATION` (designated point, not numbered bin).
2. Dispose of container in the same mapped bin.

Bootstrap `preparation.enabled=true`, version `ICT-preparation-v1`. The older `food_contamination_flow` remains disabled/unresolved with no food bin. Do not infer physical food/liquid infrastructure from a guidance label; its real location/handling must be accepted by operations.

## Authoring workflow

```mermaid
flowchart LR
  Metadata[Create/edit location and bins] --> Draft[Save full mapping draft]
  Draft --> Validate[Validate schema and warnings]
  Validate --> Simulate[Simulate representative evidence; no AI]
  Simulate --> Publish[Publish unique snapshot/version transactionally]
  Publish --> Runtime[Subsequent scans load published snapshot]
  Publish --> History[Immutable version history]
  History --> Rollback[Republish historical content with new rollback version]
  Rollback --> Runtime
```

1. Create the location and all bins in Back Office. IDs are stable and soft-delete preserves history.
2. Build/import a **complete** location JSON configuration; the UI's initial empty config is not a complete publishable rulebook.
3. Save draft. Save checks location identity but is not full validation or activation.
4. Validate and simulate category/subtype/condition/medicine/confidence edge cases, including every destination, unknown/low score, contamination and missing paths.
5. Publish a unique `mapping_version`. Backend verifies active location, exact location name, identical bin-ID set, and matching enabled/name/number metadata. It hashes canonical JSON, retires the prior active version, inserts the new version, removes draft and audits in one transaction.
6. Verify subsequent isolated scans reference the intended version; changing bin metadata alone does not change a published snapshot.
7. Rollback republishes prior content with `<version>-rollback-<time_ns>` and updates rulebook version. It does not delete history. Current metadata checks still apply, so incompatible changed/deactivated bins can prevent historical republish.

Unlike AI save, draft/publish lacks `expected_version` optimistic concurrency. Concurrent editors can replace drafts or publish distinct versions sequentially; use operator coordination. There is one active kiosk location per backend environment even though Back Office can manage multiple locations.
