# EcoCAICle Plan B `/predict` API contract

Plan B sends one Azure OpenAI GPT-4o Vision chat completion request per scan,
asking for the same canonical classification schema Plan A/Qwen used (object
name, waste category, material subtype, condition, liquid/food-scraps
signals, confidence, ranked `top_candidates`). The validated classification
is resolved against the existing `MappingService`/bin rulebook — the same
authority Plan A used — never against an exact-tag string match.

## Request

```http
POST /predict
Content-Type: multipart/form-data
```

The required multipart field is `file`. The backend uses the static
`ECOCAICLE_LOCATION_ID` setting and does not trust a client-supplied location.

## Classification request and validation

The validated original upload is stored unchanged. The vision model receives
an in-memory JPEG crop covering 20%–80% of the width and 15%–85% of the
height; no crop file is persisted.

The model must return strict JSON with these required keys: `object_name_th`,
`waste_category`, `material_subtype`, `visible_object_detected`,
`classification_reason`, `visible_condition`, `confidence` (0–1),
`top_candidates`, `has_food_scraps`, `has_liquid`. `medicine_remaining`
(`present`/`empty`/`unknown`) is required whenever `material_subtype` is
`medicine_blister_pack`. `top_candidates` must contain exactly 3 complete
objects (`object_name_th`, `waste_category`, `material_subtype`,
`confidence`), each with `waste_category`/`material_subtype` from the
configured enums and ranked in non-increasing confidence order.

Any missing field, wrong type, out-of-range confidence, or malformed
`top_candidates` entry fails closed: the request returns `status: "api_error"`
and **no bin**, including no Bin 1 fallback. The same applies to a transport
failure (timeout, non-2xx HTTP response, unparseable content) talking to
Azure OpenAI.

`visible_object_detected: false` (nothing to classify in the frame) is a
*valid* response, not an error: it returns `status: "unknown"`,
`classification_status: "no_object"`, and no bin.

## Mapping

A validated classification is passed to `MappingService.resolve()` with
`location_id`, `waste_category`, `confidence`, `object_name_th`,
`material_subtype`, `visible_condition`, `has_food_scraps`, `has_liquid`, and
`medicine_remaining`, and `classification_reason`. Plan B opts into configured rulebook validation and
preparation routes; the ordered rulebook still decides the bin for each
category/subtype/condition. Default callers (including Plan A) retain the
previous mapping behavior.
The 10-bin location rulebook is the sole bin authority; this path never matches
an exact tag or invents a category-to-bin mapping.

An unsupported product inside transparent packaging uses
`classification_reason: "unsupported_product_in_transparent_packaging"` and
returns `classification_status: "unknown"` with no bin. This keeps the bag
from being treated as the waste item. Other visible but unclear items and
low-confidence everyday waste use Bin 1; hazardous, infectious, and electronic
waste still require their supported route. These Bin 1 results are marked as
fallbacks. A low-confidence Bin 1 response uses `status: "success"` so the
backend destination can render, while retaining
`classification_status: "low_confidence"`. A configured category/subtype
mismatch also routes to Bin 1; it is never reinterpreted as Bin 8.

Clean PET, glass, metal cans, rigid plastic, and stretch plastic follow the
configured material rules. A dirty recyclable with a configured preparation
route keeps its rulebook destination and returns `disposal.state:
"preparation_required"`. The instruction asks the user to wash or empty it, let
it dry, and scan again. Liquid-only PET/glass keeps the shorter instruction to
pour the water out and scan again, with its destination sticker shown.
Unclear cleanliness routes recognized everyday recyclables to Bin 1, except
PET/glass with both `has_food_scraps: false` and `has_liquid: false`, which
keeps its configured bin. General waste maps directly to Bin 1. Bin 8/RDF uses
its configured material subtype; rigid plastic can use that destination after
the preparation flow.

## Response shape

A successful, confirmed mapping:

```json
{
  "request_id": "uuid",
  "location_id": "ICT-001",
  "prediction": {
    "waste_category": "glass",
    "object_name_th": "ขวดแก้ว",
    "material_subtype": "glass",
    "medicine_remaining": "unknown",
    "visible_object_detected": true,
    "classification_reason": "",
    "visible_condition": "clean_dry",
    "has_food_scraps": false,
    "has_liquid": false,
    "top_candidates": [ { "object_name_th": "ขวดแก้ว", "waste_category": "glass", "material_subtype": "glass", "confidence": 0.94 } ],
    "confidence": 0.94
  },
  "mappedBin": {
    "id": "ICT-001-B05",
    "number": 5,
    "nameTh": "ขวดแก้ว",
    "mappingVersion": "ICT-10-bin-v7",
    "fallback": false,
    "imageUrl": "/glass.png",
    "stickerImageUrl": "/New%20UI%20Mapping/5.png",
    "mappingReason": "clean_dry_recyclable_material",
    "mappingRuleName": null
  },
  "preparation": { "required": false, "action_required": null, "instruction_th": null },
  "action_required": null,
  "disposal": {
    "state": "ready",
    "bin": { "id": "ICT-001-B05", "number": 5, "nameTh": "ขวดแก้ว", "imageUrl": "/glass.png", "stickerImageUrl": "/New%20UI%20Mapping/5.png", "fallback": false },
    "mapping_reason": "clean_dry_recyclable_material",
    "mapping_rule_name": null,
    "message_th": null,
    "action_required": null,
    "instruction_th": null,
    "preparation": { "required": false }
  },
  "classification_status": "confirmed",
  "mapping_fallback": false,
  "status": "success",
  "valid_prediction": true
}
```

An invalid/unsupported model response or transport failure:

```json
{ "status": "api_error", "bin_number": null, "mapping_fallback": false }
```

Contaminated recyclable items return their configured destination sticker with
`disposal.state: "preparation_required"`. `action_required` is
`"empty_container"` for liquid-only PET/glass and `"prepare_and_rescan"` for
other contamination. The response instruction asks the user to prepare the
material and scan again; it does not represent completed disposal. A clean
rescan returns `disposal.state: "ready"`. Unsupported products inside
transparent packaging return `disposal.state: "unavailable"`, no bin, and
`message_th: "ยังไม่สามารถระบุถังได้"`.

Transport or persistence failures return `status: "api_error"` and no bin.
Azure raw responses (`azure_raw_response`) are returned and stored only after
recursive secret-key redaction. API keys, endpoints, headers, and unredacted
responses are never returned or logged.

## Persistence and frontend ownership

The existing SQLite schema is unchanged. The active location mapping version
uses the existing scan mapping-version relation. Classification fields
(`object_name_th`, `waste_category`, `material_subtype`, `visible_condition`,
`has_food_scraps`, `has_liquid`, `top_candidates`, `classification_reason`,
`visible_object_detected`) and disposal state/action are persisted in the
existing append-only inference record; scan-history schema is unchanged.

The frontend renders the backend `disposal` contract (bin ID/number/name,
configured icon and sticker references, mapping reason, and preparation
instructions). `mappedBin` remains a compatibility alias. It does not derive a
destination from an object name/category or maintain a separate bin table; a
configured Bin 1 fallback is shown only when the backend marks it as mapped.
