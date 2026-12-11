# AI servers, inference and provider configuration

[Documentation index](README.md)

## Implemented versus external

The repository implements an **AI HTTP client and policy/mapping pipeline**, not a GPU model server. The default internal route is Qwen through LiteLLM; Docker Compose seeds new installations with Azure OpenAI GPT-4o instead (requires the existing Azure allowlist, credentials and approval gate). LiteLLM deployment, underlying model weights, GPU topology, queues, replicas, model licensing, service availability and corporate CA/network policies are external responsibilities and were not verified here. Azure resource/deployment provisioning and data-processing approval are also external.

`docker-compose.yml` runs no LiteLLM, Ollama or Azure emulator. YOLO/ResNet work in `tests/backend/evaluation/` or historical reports is not an active classifier/detector service.

## Provider routing

`Backend/internal_api/provider_router.py` implements `prepare()` and `complete()` adapters:

| Provider ID | Preparation / transport | Availability |
|---|---|---|
| `litellm` | Optional pixel tray crop; RGB resize/JPEG; OpenAI-compatible chat completions | Default internal Qwen transport; server-allowlisted model |
| `azure_openai` | Central normalized scan crop, JPEG; Azure deployment chat completions | Server allowlist + explicit approval + valid HTTPS endpoint/key |
| `ollama_native` | Qwen preprocessing; native `/api/chat` JSON schema | Legacy development/test opt-in only; disabled in root Compose |

There is **no automatic provider fallback**. Each scan snapshots saved `AISettings(version,provider,model,timeout_seconds)` using a `ContextVar`. Model/provider/timeout may be changed through protected Back Office APIs; endpoints, keys and approval gates cannot.

### Catalog and persistence

`ai_configuration.py` validates `ECOAICLE_AI_MODELS` as an internal-provider JSON object, for example:

```json
{"litellm":["qwen3.8:27b"]}
```

Names must be Qwen identifiers (last slash-delimited part begins with `qwen`), nonempty and ≤150 characters; lists are bounded. This variable does **not** accept Azure as an object key. Azure deployment names come separately from `ECOAICLE_AZURE_MODELS`, a JSON array, e.g. `["approved-vision-deployment"]` (illustrative, not a provisioned resource).

Startup seeds settings from `ECOAICLE_AI_DEFAULT_PROVIDER` and `ECOAICLE_AI_DEFAULT_MODEL` (falling back to `QWEN_PROVIDER` and `QWEN_MODEL`), with `QWEN_TIMEOUT_SECONDS`, only when no saved row exists. Docker Compose defaults the initial selection to `azure_openai` / `gpt-4o`. Existing installations must select Azure OpenAI / GPT-4o in Back Office to change the saved selection. Later changes to these defaults do not overwrite the database. Saves use optimistic `expected_version`, append an audit entry, and take effect for subsequent scans. Removing a persisted model from the approved catalog can make configuration/startup unavailable; coordinate catalog and saved-selection changes.

## Qwen / LiteLLM

Sources: `app.py`, `model_request.py`, `provider_router.py`.

- Default model `qwen3.8:27b`, provider `litellm`, timeout 60 s (valid 5–180).
- Source default API base: `https://genai-local.boonrawd.co.th/litellm/v1`. This is a checked-in default, **not proof of endpoint readiness or authorization**.
- `/chat/completions` is appended if absent. URL must be HTTPS without userinfo/query/fragment; loopback HTTP is permitted only outside production.
- Optional `QWEN_API_KEY` is sent as Bearer auth; `QWEN_API_KEY_FILE` takes precedence. TLS uses the system CA or `QWEN_CA_BUNDLE`. Redirects are refused.
- Original bytes are decoded by Pillow, optionally cropped by `QWEN_TRAY_CROP=x1,y1,x2,y2` pixel coordinates, converted to RGB, downscaled to `QWEN_MAX_IMAGE_SIDE=1024` longest edge without upscaling, encoded JPEG quality 85. Invalid crop settings are ignored with a safe warning.
- Request uses one user message with prompt text and base64 image data URL, `stream=false`, `temperature=0`, `response_format={"type":"json_object"}`. No LiteLLM completion-token cap is added by `model_request.py`.
- Response content comes from `choices[0].message.content`; reasoning is never promoted to classification. Truncated/empty/invalid content fails validation.
- Qwen endpoint, key, CA and preprocessing constants are read at module import; changing these requires controlled process restart.

Default prompt label `qwen-waste-classification-v13` is defined in `app.py`. `ECOCAICLE_PROMPT_VERSION` changes the **label**, not the prompt text. Do not relabel a different prompt as an old version to claim reproducibility.

## Shared classification contract

The prompt asks for material/object evidence only, not bins. Required evidence includes Thai object name, category, subtype, object visibility/reason, condition, confidence, exactly three candidates, and food/liquid booleans. Qwen additionally requires resin and wireless-earbud-case metadata. `medicine_remaining` defaults unknown except that identified medicine blister subtype requires the field.

Supported subtypes (from `mapping_config.py`):

```text
pet_bottle, stretch_plastic, rigid_plastic, plastic_straw, plastic_spoon,
multilayer_packaging, medicine_blister_pack, snack_sachet, coffee_sachet,
refill_pouch, non_recyclable_foam, plastic_coated_paper,
non_recyclable_dry_plastic, paper, cardboard, glass, metal, e_waste,
hazardous, infectious, general, unknown
```

Scores must be numbers 0–1, not booleans; each candidate contains `object_name_th`, `waste_category`, `material_subtype`, `confidence`. Candidate one is normalized to the primary classification; alternatives above its confidence may be dropped, causing the complete-response requirement to fail rather than fabricating candidates. Invalid/incomplete common output returns a review-needed result, not a guessed classification. Parser compatibility does not mean arbitrary provider output is trusted.

Bottle reasoning is material-first: liquid/cleanliness must not establish PET versus glass. Narrow normalization handles contradictory PET/rigid-plastic or glass/metal evidence and legible resin/body evidence. Local object aliases are configuration-driven. Smartphone/charging-case/medicine signals are classification metadata; physical disposal remains deterministic and separate.

## Azure OpenAI

Sources: `provider_policy.py`, `azure_openai.py`, `provider_router.py`.

Required server configuration:

```dotenv
ECOAICLE_AZURE_MODELS=["approved-vision-deployment"]
ECOAICLE_AZURE_INFERENCE_APPROVED=1
AZURE_OPENAI_ENDPOINT=https://<owner-approved-resource-host>
AZURE_OPENAI_API_VERSION=2024-08-01-preview
# Provide AZURE_OPENAI_API_KEY or AZURE_OPENAI_API_KEY_FILE securely.
```

These are illustrative names, not authorization to enable external image transmission. Approval must be exactly `1`; the selected deployment must be in the allowlist. Endpoints require HTTPS with no credentials/query/fragment; key/version must be present. Gate checks precede preprocessing/network inference and are repeated in the client request path. Errors include `external_inference_not_approved`, `azure_deployment_not_approved`, `azure_server_configuration_incomplete`.

Transport contract:

```http
POST https://<resource>/openai/deployments/<url-encoded-deployment>/chat/completions?api-version=<version>
api-key: <server-resolved key>
Content-Type: application/json
```

- Central crop bounds `(0.20,0.15,0.80,0.85)` select the central 60% width/70% height, rounded to pixels. Crop is JPEG quality 90; it does not use Qwen's max-side resize/tray-crop path.
- Sends system prompt plus user image/text, temperature 0, JSON-object response format, `max_completion_tokens=700`.
- No redirects; bounded 2 MiB response. Requires `finish_reason=stop`, parsable object and strict enum/type/candidate matching/ranking validation.
- Azure prompt differs from Qwen (including contained-item handling in transparent packaging). The adapter sets unsupported resin and earbud evidence to `unknown`; it does not infer observations from labels.
- Validated output enters the common parser and `MappingService`, not a separate Azure bin table.
- Prompt identifier is `azure-poc-` plus the first 16 SHA-256 hex characters of the Azure prompt. The historical name does not imply a separate running Azure-only POC stack.
- Azure diagnostic extraction redacts key/endpoint/deployment-like details. Never log raw transport exception bodies or image data.

A configured Azure catalog/UI status proves only configuration, not live connectivity, regional governance, deployed model family, vision capability or approved capacity. The code does not establish an enterprise Azure deployment name or current GPT model/version.

## Explicit connection tests

`POST /admin/ai/test-connection` is operator-triggered, never a periodic health check:

- LiteLLM: GET `<base>/models`, check exact model ID, bounded metadata body; no image/inference.
- Legacy Ollama: GET `/api/tags` when allowed.
- Azure: **synthetic text-only chat completion**, max 16 completion tokens, timeout at most 10 s. It can incur token cost and is approval-gated. It proves chat access, not vision accuracy.

The `ai_configuration.py` test function docstring mentions metadata-only checks, but the Azure branch is explicitly a text probe. `/health` never calls any provider.

## Evaluation and limitations

Use isolated policy/parser tests by default. Scripts under `tests/backend/evaluation/` include golden evaluation, prompt regression, benchmarks and offline summarization; inspect arguments/network behavior before use. Real evaluations require approved images, credentials, budget and separately authorized endpoints.

Historical performance reports are retained under `docs/archive/`. Their Qwen cohorts were unpaired and selectively reviewed, subtype/condition/bin labels incomplete, and tiny golden samples not production guarantees. No active retraining/fine-tuning/weight registry is implemented. Current throughput, model accuracy, calibration, external queue/GPU capacity and provider-specific latency need measured acceptance evidence.
