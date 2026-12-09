# Azure-only Plan B deployment

This proof of concept is isolated from the main deployment. Its app snapshots
live under `Frontend/azure-poc/` and `Backend/azure-poc/internal_api/`. It uses
`Backend/azure-poc/docker-compose.azure-poc.yml`, the ignored root `.env.azure-poc`, and named volumes
`ecoaicle_azure_poc_backend_data` and `ecoaicle_azure_poc_sqlite_data`.

Before starting, fill in:

```dotenv
AZURE_OPENAI_ENDPOINT=https://<resource>.openai.azure.com
AZURE_OPENAI_API_KEY=<api-key>
AZURE_OPENAI_API_VERSION=2024-08-01-preview
AZURE_OPENAI_DEPLOYMENT=<vision-deployment-name>
```

Do not print, commit, or share the key. The backend has no host port; only the
frontend is published on `127.0.0.1:3002`.

```bash
docker compose -p ecoaicle_azure_poc \
  --env-file .env.azure-poc \
  -f Backend/azure-poc/docker-compose.azure-poc.yml up --build -d

docker compose -p ecoaicle_azure_poc \
  --env-file .env.azure-poc \
  -f Backend/azure-poc/docker-compose.azure-poc.yml down
```

The backend health check only confirms that the configured Azure client can be
loaded and the API is serving. A real scan is required to verify the Azure
OpenAI classification and bin mapping together; use a test image only after
the Azure values are present.
