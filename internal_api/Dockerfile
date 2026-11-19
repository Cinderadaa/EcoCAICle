# syntax=docker/dockerfile:1.7
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    QWEN_MODEL=qwen3.8:27b \
    QWEN_PROVIDER=litellm \
    OLLAMA_BASE_URL=http://127.0.0.1:11434 \
    QWEN_TIMEOUT_SECONDS=60

WORKDIR /app

COPY requirements.txt ./
RUN --mount=type=secret,id=local_ca,required=false \
    if [ -f /run/secrets/local_ca ]; then \
        pip install --cert /run/secrets/local_ca --no-cache-dir -r requirements.txt; \
    else \
        pip install --no-cache-dir -r requirements.txt; \
    fi

COPY app.py historical_poc.py mapping_config.py mapping_service.py model_request.py inference_storage.py review_service.py scan_history.py database.py ./internal_api/
COPY config ./internal_api/config
COPY schema ./internal_api/schema/

RUN useradd --create-home appuser \
    && mkdir -p /var/lib/ecoaicle/sqlite /var/lib/ecoaicle/phase4 \
    && chown -R appuser:appuser /app /var/lib/ecoaicle
USER appuser

EXPOSE 8001

CMD ["uvicorn", "internal_api.app:app", "--host", "0.0.0.0", "--port", "8001"]
