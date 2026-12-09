# EcoCAICle Azure-only Plan B

This isolated proof of concept sends uploaded images to an Azure OpenAI
GPT-4o Vision deployment for a canonical waste classification (the same
schema Plan A/Qwen used), then resolves it through the existing
`MappingService`/bin rulebook.

Unknown, ambiguous, low-confidence, or condition-unsupported results have no
physical bin and never fall back to Bin 1. This preserved standalone POC is
separate from the active `Backend/azure_openai.py` provider integration. Azure
keys remain in the ignored root `.env.azure-poc` only.

## Local checks

```bash
cd Backend/azure-poc
python -m unittest discover -s internal_api/tests -p 'test*.py'
cd ../../Frontend/azure-poc
npm test
```

## Docker

Fill `AZURE_OPENAI_ENDPOINT`, `AZURE_OPENAI_API_KEY`, and
`AZURE_OPENAI_DEPLOYMENT` in `.env.azure-poc`, then use only
`Backend/azure-poc/docker-compose.azure-poc.yml`. The build uses the isolated
`Frontend/azure-poc` and `Backend/azure-poc/internal_api` snapshots. The frontend
is published on localhost:3002; the backend has no host port. See
`Backend/azure-poc/DEPLOYMENT_AZURE_POC.md`.
