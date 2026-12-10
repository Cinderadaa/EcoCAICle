# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ARG OCI_VERSION=local
ARG OCI_REVISION=unknown
LABEL org.opencontainers.image.title="EcoAICle backend" \
      org.opencontainers.image.version="${OCI_VERSION}" \
      org.opencontainers.image.revision="${OCI_REVISION}"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ECOAICLE_ENVIRONMENT=production \
    QWEN_MODEL=qwen3.8:27b \
    QWEN_PROVIDER=litellm \
    QWEN_TIMEOUT_SECONDS=60

# Keep the package under a repository-shaped path so storage safety checks
# can distinguish application source from persistent data in /var/lib.
WORKDIR /app/Backend

COPY requirements.txt requirements.lock ./
RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        pip install --cert /run/secrets/local_ca --no-cache-dir -r requirements.lock; \
    else \
        pip install --no-cache-dir -r requirements.lock; \
    fi

# Explicit production-only source list; root tests/, examples/, and docs/ are not in this build context.
COPY internal_api/app.py internal_api/historical_poc.py internal_api/mapping_config.py internal_api/mapping_service.py internal_api/model_request.py internal_api/inference_storage.py internal_api/review_service.py internal_api/scan_history.py internal_api/database.py internal_api/admin_auth.py internal_api/authorization.py internal_api/web_security.py internal_api/ai_configuration.py internal_api/back_office.py internal_api/back_office_config.py internal_api/azure_openai.py internal_api/provider_router.py internal_api/provider_policy.py internal_api/server_credentials.py internal_api/corporate_auth.py ./internal_api/
COPY internal_api/config ./internal_api/config
COPY internal_api/schema ./internal_api/schema/

RUN useradd --create-home appuser \
    && mkdir -p /var/lib/ecoaicle/sqlite /var/lib/ecoaicle/phase4 \
    && chown -R appuser:appuser /app /var/lib/ecoaicle
USER appuser

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=4)"

EXPOSE 8001

CMD ["uvicorn", "internal_api.app:app", "--host", "0.0.0.0", "--port", "8001", "--no-proxy-headers"]
