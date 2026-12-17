# syntax=docker/dockerfile:1.7

# ---- Infisical CLI — ล็อกเวอร์ชัน + ตรวจ checksum (ไฟล์จาก GitHub release ของ Infisical) ----
# อัปเดต: เปลี่ยนเวอร์ชัน + sha256 จาก checksums.txt ของ release นั้น (https://github.com/Infisical/cli/releases)
FROM debian:bookworm-slim AS infisical
ARG INFISICAL_CLI_VERSION=0.45.17
ARG INFISICAL_CLI_SHA256_AMD64=b7b81cb536bf37e44c63296c8672c931df2ca623842091bd87b80fc8e6f58693
ARG INFISICAL_CLI_SHA256_ARM64=d8ceb9147a3002b1cfe5ffd6748d66ccaf274e28eb790f6454a927303ce4c242
RUN apt-get update && apt-get install -y --no-install-recommends curl ca-certificates && rm -rf /var/lib/apt/lists/*
RUN set -eu; \
    arch="$(dpkg --print-architecture)"; \
    case "$arch" in \
      amd64) sum="$INFISICAL_CLI_SHA256_AMD64" ;; \
      arm64) sum="$INFISICAL_CLI_SHA256_ARM64" ;; \
      *) echo "ไม่รองรับเครื่อง $arch" >&2; exit 1 ;; \
    esac; \
    curl -fsSL -o /tmp/infisical.deb "https://github.com/Infisical/cli/releases/download/v${INFISICAL_CLI_VERSION}/infisical_${INFISICAL_CLI_VERSION}_linux_${arch}.deb"; \
    echo "$sum  /tmp/infisical.deb" | sha256sum -c -; \
    dpkg -i /tmp/infisical.deb; \
    cp "$(command -v infisical)" /infisical; \
    /infisical --version

# ---- runtime (1 container = 1 process ของแอป · infisical เป็นแค่ตัวเปิดแล้วส่งสัญญาณต่อให้ uvicorn) ----
FROM python:3.12-slim

ARG OCI_VERSION=local
ARG OCI_REVISION=unknown
LABEL org.opencontainers.image.title="EcoAICle backend" \
      org.opencontainers.image.version="${OCI_VERSION}" \
      org.opencontainers.image.revision="${OCI_REVISION}"

# ค่า config ของแอป (QWEN_*, AZURE_*, OAuth ฯลฯ) มาจาก Infisical ตอน runtime — ไม่ฝังใน image
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    TZ=Asia/Bangkok \
    ECOAICLE_ENVIRONMENT=production \
    INFISICAL_DOMAIN=https://env-rd.boonrawd.co.th \
    INFISICAL_PROJECT_ID=0bb5de49-9fae-4437-8348-fd5db7ed03aa \
    INFISICAL_ENV=prod \
    INFISICAL_DISABLE_TELEMETRY=1

# ca-certificates: Infisical CLI (Go) ต้องใช้ตรวจใบรับรอง HTTPS ของ env-rd.boonrawd.co.th
RUN apt-get update && apt-get install -y --no-install-recommends tzdata ca-certificates && rm -rf /var/lib/apt/lists/*
COPY --from=infisical /infisical /usr/local/bin/infisical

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
COPY internal_api/app.py internal_api/historical_poc.py internal_api/mapping_config.py internal_api/mapping_service.py internal_api/model_request.py internal_api/inference_storage.py internal_api/review_service.py internal_api/scan_history.py internal_api/database.py internal_api/admin_auth.py internal_api/authorization.py internal_api/web_security.py internal_api/ai_configuration.py internal_api/back_office.py internal_api/back_office_config.py internal_api/kiosk_configuration.py internal_api/azure_openai.py internal_api/provider_router.py internal_api/provider_policy.py internal_api/server_credentials.py internal_api/corporate_auth.py ./internal_api/
COPY internal_api/config ./internal_api/config
COPY internal_api/schema ./internal_api/schema/

RUN useradd --create-home appuser \
    && mkdir -p /var/lib/ecoaicle/sqlite /var/lib/ecoaicle/phase4 \
    && chown -R appuser:appuser /app /var/lib/ecoaicle
USER appuser

HEALTHCHECK --interval=10s --timeout=5s --start-period=20s --retries=6 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/health', timeout=4)"

EXPOSE 8001

# ไม่มี INFISICAL_UNIVERSAL_AUTH_CLIENT_ID → รัน uvicorn ตรงๆ ด้วย env ที่ได้รับ (dev/local)
# มี → login ด้วย universal-auth แล้วให้ infisical inject secrets เข้า uvicorn
#      (ลบ token / client id / client secret ออกจาก env ของแอปก่อนเริ่ม)
# Infisical-managed startup always uses production application policy, even if
# an injected secret says development. Direct dev/local startup above is unchanged.
CMD ["sh", "-c", "set -e; APP='uvicorn internal_api.app:app --host 0.0.0.0 --port 8001 --no-proxy-headers'; if [ -z \"$INFISICAL_UNIVERSAL_AUTH_CLIENT_ID\" ]; then exec $APP; fi; INFISICAL_TOKEN=\"$(infisical login --method=universal-auth --domain=\"$INFISICAL_DOMAIN\" --silent --plain)\" || exit 1; export INFISICAL_TOKEN; unset INFISICAL_UNIVERSAL_AUTH_CLIENT_SECRET; exec infisical run --silent --domain=\"$INFISICAL_DOMAIN\" --projectId=\"$INFISICAL_PROJECT_ID\" --env=\"$INFISICAL_ENV\" -- env -u INFISICAL_TOKEN -u INFISICAL_UNIVERSAL_AUTH_CLIENT_ID ECOAICLE_ENVIRONMENT=production $APP"]
