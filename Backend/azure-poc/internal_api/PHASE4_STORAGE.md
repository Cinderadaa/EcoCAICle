# Plan B image storage and inference logging

The backend stores each accepted image and one append-only inference record.
The record preserves the Azure evidence and the backend mapping decision without
exposing credentials.

## Local configuration

```bash
export AZURE_OPENAI_ENDPOINT='https://<resource>.openai.azure.com'
export AZURE_OPENAI_API_KEY='local-only-secret'
export AZURE_OPENAI_API_VERSION='2024-08-01-preview'
export AZURE_OPENAI_DEPLOYMENT='local-only-deployment'
export ECOCAICLE_LOCATION_ID=ICT-001
export ECOAICLE_STORAGE_ROOT=/tmp/ecoaicle-azure-poc
export ECOCAICLE_REVIEWER_TOKEN='local-only-review-token'
python -m uvicorn internal_api.app:app --host 127.0.0.1 --port 8001
```

Supported storage settings:

| Setting | Default | Behavior |
| --- | --- | --- |
| `ECOAICLE_STORAGE_ROOT` | `/tmp/ecoaicle-phase4-data` | Approved filesystem root outside the source tree. |
| `ECOCAICLE_MAX_IMAGE_BYTES` | `10485760` | Maximum accepted upload size. |
| `ECOCAICLE_RETENTION_DAYS` | unset | Metadata only; no automatic deletion. |

Azure settings are required at backend startup. Configuration changes require a
controlled restart.

## Filesystem layout

```text
<ECOAICLE_STORAGE_ROOT>/
  images/YYYY/MM/DD/<request_id>.<detected-extension>
  logs/inference.jsonl
  review/ground_truth.jsonl
```

Directories use restrictive permissions. Client filenames are not used as
storage paths, and no public route serves the storage root.

## Inference record

Each record contains the canonical classification, mapping outcome, image
association, provider metadata, latency, and:

- `azure_tags`: normalized tag names and confidence values;
- `azure_objects`: validated detections, selection flags, and original-image bounding boxes;
- `azure_object_status`: outcome of the single-object selection gate;
- `azure_raw_response`: recursively redacted Azure JSON;
- `visible_condition: "unknown"`, nullable `has_liquid` and
  `has_food_scraps`, plus explicit `unsupported` capability metadata;
- `status`, `classification_status`, `mapping_reason`, and nullable bin fields.

Unknown, low-confidence, condition-unknown, and Azure-error records never gain a
Bin 1 fallback. A saved image is retained when inference or mapping fails. If
image persistence fails, Azure is not called.

The inference fields are returned by Scan History. SQLite continues to store only the fields supported by its existing schema; Azure objects remain in the inference JSONL record.
The ground-truth seed is separate from inference output and starts with null
labels; reviewer actions append revisions rather than rewriting model records.
