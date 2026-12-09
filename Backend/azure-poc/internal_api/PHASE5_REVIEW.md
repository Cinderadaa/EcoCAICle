# Plan B local review and Scan History

The reviewer surface reads immutable Plan B inference records and appends
human-review annotations. It does not change Azure inference records or expose
the storage directory.

## Local startup

Use one local reviewer token and bind the browser-facing app to loopback:

```bash
export AZURE_OPENAI_ENDPOINT='https://<resource>.openai.azure.com'
export AZURE_OPENAI_API_KEY='local-only-secret'
export AZURE_OPENAI_DEPLOYMENT='local-only-deployment'
export ECOCAICLE_LOCATION_ID=ICT-001
export ECOAICLE_STORAGE_ROOT=/tmp/ecoaicle-azure-poc
export ECOCAICLE_REVIEWER_TOKEN='local-only-review-token'
python -m uvicorn internal_api.app:app --host 127.0.0.1 --port 8001
```

The Next.js server proxy uses `BACKEND_BASE_URL=http://127.0.0.1:8001` and
holds `ECOCAICLE_REVIEWER_TOKEN`; the browser does not receive the token.
Open `http://127.0.0.1:3002/review`. Backend port 8001 is internal.

## Audit semantics

Reviewer actions append to:

```text
<ECOAICLE_STORAGE_ROOT>/review/ground_truth_annotations.jsonl
```

Actions are revisioned and stale revisions return HTTP 409. Missing images can
only be marked unreviewable. Expected bins come from the active location
configuration, never from Azure or a frontend category lookup.

The dashboard reports scan counts, review status, classification accuracy,
bin-routing accuracy, error rates, and latency only for final human labels.
Azure transport errors remain telemetry and are not treated as ordinary
classification mistakes.

## Access and privacy

- Reviewer routes require loopback access and `X-Reviewer-Token`.
- The Next.js proxy exposes only allowlisted review paths.
- Image responses use traversal checks and `Cache-Control: no-store`.
- Image/log permissions, backups, encryption, and retention require an approved
  deployment policy before non-local use.
