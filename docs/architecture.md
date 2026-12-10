# System architecture and data flow

[Documentation index](README.md)

## Public entry points

| Environment | Confirmed public base URL | Registered OAuth callback |
|---|---|---|
| Production | `https://ecocaicle.appclouddd.com` | `https://ecocaicle.appclouddd.com/auth/callback` |
| Local development | `http://localhost:3002` | `http://localhost:3002/auth/callback` |

These are owner-confirmed URLs/registrations, **not verified live connectivity**. Set the public Origin and callback through `ECOAICLE_ADMIN_ORIGIN` and `ECOAICLE_CORPORATE_OAUTH_REDIRECT_URI`; private `MODEL_BASE_URL` remains separate. See [configuration](configuration.md#confirmed-public-urls-and-registered-callbacks).

## System boundaries

EcoAICle separates **visual classification** from **physical disposal policy**. Models identify object/material/condition and confidence; only `MappingService` chooses a location-specific bin. Browser-supplied locations and model-supplied bin recommendations are not authoritative.

```mermaid
flowchart LR
  subgraph Client[Browser]
    Camera[Camera and frame-quality heuristics]
    Kiosk[Kiosk and result presentation]
    Admin[Authenticated Back Office / history / review]
    Camera --> Kiosk
  end
  Proxy["Production: https://ecocaicle.appclouddd.com<br/>External HTTPS proxy; live connectivity unverified"]
  Local["Local: http://localhost:3002"]
  Next[Next.js :3002\nPages and same-origin API proxies]
  API[FastAPI :8001\nPolicy / classification / mapping]
  DB[(SQLite v4\nconfig / sessions / relational scans)]
  FS[(Private filesystem\noriginal images and JSONL)]
  Qwen[External LiteLLM / Qwen serving]
  Azure[External Azure OpenAI deployment\napproval-gated]
  SSO[External AppCloudDD OAuth provider]
  Kiosk --> Proxy
  Admin --> Proxy
  Proxy --> Next
  Kiosk --> Local
  Admin --> Local
  Local --> Next
  Next --> API
  API --> DB
  API --> FS
  API --> Qwen
  API --> Azure
  API --> SSO
  Admin -->|Authorization redirect| SSO
  SSO -->|"Registered: https://ecocaicle.appclouddd.com/auth/callback"| Proxy
  SSO -->|"Registered: http://localhost:3002/auth/callback"| Local
```

The root Compose stack implements exactly `backend` and `frontend`. There is no checked-in GPU/model-server, Nginx, PostgreSQL, Redis, queue, object-storage service, or Supabase integration used by active application source. `@supabase/supabase-js` is a dependency declaration, not evidence of a live Supabase database.

## Scan sequence

```mermaid
sequenceDiagram
  participant B as Browser
  participant N as Next.js
  participant F as FastAPI
  participant D as SQLite
  participant S as Filesystem/JSONL
  participant A as Selected AI provider
  B->>B: Acquire camera; stabilize and capture frame
  B->>N: POST /api/classify (multipart file)
  N->>N: Bound multipart body and file size
  N->>F: POST /predict with scan-cycle headers
  F->>D: Snapshot AI settings; load published deployment-location mapping
  F->>F: Validate signature/size; provider-specific image preparation
  F->>S: Persist original image, then unreviewed seed
  Note over F,S: Failed original-image save blocks inference
  F->>A: Prepared image and constrained classification prompt
  A-->>F: Classification / incomplete response / error
  F->>F: Validate and normalize; detect absent object
  F->>F: Deterministic mapping and preparation guidance
  F->>S: Append inference record (required)
  F->>D: Transactional relational scan dual-write (best effort)
  F-->>N: Structured JSON outcome and HTTP status
  N-->>B: Forward JSON and status
  B->>B: Present backend bin or explicit retry/error; reset
```

Important ordering: provider preparation happens **before** original-image save; original bytes are saved **before network inference**. Unsupported/corrupt uploads that fail preparation may never receive an inference row. Ground-truth seed failure is logged but does not block inference. Inference JSONL append failure returns 503. SQLite scan-write failure is logged and does not undo the JSONL/image or successful result.

## Configuration and control plane

- `Backend/internal_api/app.py` initializes SQLite migrations, expired OAuth/session cleanup, AI settings, identity adapters, mapping, and storage at startup.
- `Backend/internal_api/back_office_config.py` stores editable location/bin metadata, drafts, immutable published snapshots, and audit entries.
- A valid published database mapping wins over JSON. `Backend/internal_api/config/locations/ICT-001.json` is bootstrap/import data, not a file watched for runtime changes.
- `/predict` reloads the current published snapshot for `ECOCAICLE_LOCATION_ID` per scan. The deployment location is fixed by server environment, not Back Office UI selection.
- AI settings are versioned in SQLite and captured in a request-local `ContextVar` by `/predict` middleware. Endpoint URLs, credentials, approval gates, preprocessing, and prompts remain server-owned.
- No automatic cross-provider failover occurs.

## Persistence ownership

| Data | Authoritative surface used by active consumers |
|---|---|
| Locations, bins, mapping versions/drafts | SQLite; JSON only bootstrap/import |
| AI selection/history; configuration audit | SQLite |
| OAuth transactions and application sessions | SQLite |
| Original scan image | Filesystem, relative object key |
| History list, review queue and category labels | Inference and annotation JSONL plus images |
| Relational scan/classification/mapping audit | SQLite dual-write; not history's source |
| Kiosk temporary result/state | Browser `sessionStorage`, not durable ground truth |

There is no distributed transaction spanning the browser, provider, filesystem, JSONL and SQLite. Backups/reconciliation must account for all persistence surfaces. See [database](database.md).

## Trust boundaries and deployment

The browser only calls same-origin Next.js routes. FastAPI is private in Compose; port 3002 is bound to host loopback for an owner-managed HTTPS reverse proxy. The kiosk classify route is not authenticated; administrative APIs and stored images require a valid session. External AI requests can transmit image content and require data-governance approval. Original images may include hands/background; the code does not add face blurring.

Health checks verify process/configuration reachability, not upstream inference quality, corporate login, disk capacity, or public TLS. See [handoff](handoff.md) for unresolved production obligations.
