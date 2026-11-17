# Local-only backend Docker environment

This Compose project builds/runs the FastAPI backend only. It publishes port 8001 on localhost, does not mount host image/storage directories, and does not include env files, credentials, datasets, test images, or weights in the Docker build context. Qwen is left as an external LiteLLM provider with a reserved `.invalid` URL and no API key, so the local setup cannot accidentally reach a provider. Do not call `/predict` until valid local Qwen credentials and an approved provider URL are configured.

The ignored `.env.local` contains safe defaults. `.env.local.example` is a credential-free template. YOLO defaults to disabled; its configured URL is reachable from a container via Docker Desktop's `host.docker.internal` hostname.

## Build on this Mac

The Mac's trusted TLS inspection certificate is passed to BuildKit as a temporary secret for pip only; it is not copied into the source tree or image:

```bash
security find-certificate -a -p -c 'b.boonrawd.co.th' /Library/Keychains/System.keychain > /tmp/ecoalcle-backend-build-ca.pem
docker build --secret id=local_ca,src=/tmp/ecoalcle-backend-build-ca.pem \
  -t ecoalcle-local-backend:local \
  -f /Users/itrdspare/Desktop/EcoAlCle_backup/EcoAlCle_RADA/internal_api/Dockerfile \
  /Users/itrdspare/Desktop/EcoAlCle_backup/EcoAlCle_RADA/internal_api
rm -f /tmp/ecoalcle-backend-build-ca.pem
```

## Start and health check

```bash
docker compose -f /Users/itrdspare/Desktop/EcoAlCle_backup/EcoAlCle_RADA/internal_api/local_docker/compose.yaml up -d
curl -fsS http://127.0.0.1:8001/health
```

The backend container receives `YOLO_DETECTOR_URL=http://host.docker.internal:8002/detect`, `YOLO_DETECTOR_ENABLED=0`, and `YOLO_DETECTOR_MODE=shadow` from `.env.local`. To opt in to a future shadow test, set `YOLO_DETECTOR_ENABLED=1` in `.env.local` and recreate the backend container. For a future crop-mode test, also set `YOLO_DETECTOR_MODE=crop`; keep the detector URL unchanged. The current source must implement/consume those variables before toggling them can trigger detector calls.

## Stop and start

```bash
docker compose -f /Users/itrdspare/Desktop/EcoAlCle_backup/EcoAlCle_RADA/internal_api/local_docker/compose.yaml stop
docker compose -f /Users/itrdspare/Desktop/EcoAlCle_backup/EcoAlCle_RADA/internal_api/local_docker/compose.yaml start
```
