# Runbook

## Service overview

| Component | Health check | Logs |
|---|---|---|
| Gateway (Container App, external) | `GET /healthz` | Log Analytics `ContainerAppConsoleLogs_CL` (`ca-cic-<env>-gateway`) |
| API (Container App, internal) | `GET /health` (shows llm, retriever, orchestrator) | `ca-cic-<env>-api` |
| PostgreSQL Flexible Server | Azure portal metrics, `pg_isready` | server logs |
| Azure OpenAI / AI Search | Azure Monitor metrics, diagnostic logs | `AzureDiagnostics` |
| Power Automate approval flow | Flow run history | Flow analytics |

Correlate a user report with `X-Correlation-Id` (returned by the gateway on every response) across
gateway and API logs, then with `GET /requests/{id}/audit`.

## Deploy

```bash
# Infra (per environment)
cd infra/terraform
terraform init -backend-config=envs/dev.backend.hcl
terraform plan  -var-file=envs/dev.tfvars -out tfplan
terraform apply tfplan

# Images (CI pushes on main; manual example)
docker build -t <registry>/capital-intake-copilot-api:<sha> .
docker build -t <registry>/capital-intake-copilot-gateway:<sha> connector-dotnet
# then set api_image / gateway_image in tfvars and apply

# Database schema (first deploy and after schema changes)
psql "$ADMIN_DATABASE_URL" -f sql/schema.sql

# Search index (after corpus changes)
python - <<'PY'
from app.config import Settings
from app.retrieval.azure_search import AzureAISearchRetriever
from app.retrieval.base import chunk_corpus, load_corpora
s = Settings.from_env()
AzureAISearchRetriever(s).index(chunk_corpus(load_corpora(s.corpus_dir, s.extra_corpus_dir)))
PY
```

Before promoting to prod: `python -m evals.run` must pass **with the target model**
(`CIC_LLM_PROVIDER=azure_openai`, test environment keys).

## Common incidents

### Requests stuck in `submitted`
Pipeline did not run or failed mid-way. Check API logs for the request id. Processing is idempotent from
`submitted`: `POST /requests/{id}/process`. If the failure was in a remote call (`LLMError`), see below.

### `LLMError` / 429 from Azure OpenAI
The provider retries 429/5xx with backoff (honours `retry-after`). Persistent 429: raise deployment
capacity (`chat_model.capacity` in tfvars) or reduce concurrency. Content-filter blocks surface as
`LLMError("response blocked by Azure content filter")`; inspect the request's evidence for unusual content.
Temporary fallback: set `CIC_LLM_PROVIDER=offline` (extractive, still cited) and restart; drafts will be
shorter but the workflow continues.

### Approver says "denied" on Teams
Expected when the amount exceeds their DOA level, they lack the approver role, or they submitted the
request. The flow posts the reason to the channel. Check `GET /requests/{id}/audit` for
`decision_denied` entries. Do **not** change roles to unblock a decision without a DOA change approved by
internal controls.

### Audit verification fails
`python -m app.cli verify-audit` returns `ok=False broken_at=<seq>`.
1. Treat as a security incident; preserve the database (snapshot) and notify security and internal audit.
2. Check whether the `trg_audit_log_no_update` trigger still exists (`\dS audit_log`).
3. Compare the entry at `broken_at` with the last exported anchor / backup.
4. Do not "repair" the chain; record findings and continue on a new chain only with audit approval.

### Gateway returns 401 / 429
401: key missing or rotated; the connector connection must be updated with a key from Key Vault
(`gateway-api-key-*`). 429: per-key limit (`Gateway__PermitLimit`) reached; check for runaway flows.

### Telemetry alerts not opening requests
Run `python -m app.cli telemetry-scan` against the latest export. The detector needs at least ~3 days of
history (72 h robust baseline, 24 h lag) and raises an alert only after 3 consecutive anomalous hours.

## Key rotation

1. Add a new secret version `gateway-api-key-2` in Key Vault and a second `Gateway__ApiKeys__1` env var.
2. Update the connector connection(s) to the new key.
3. Remove the old key from the gateway configuration and disable the old secret.
The shared secret (`gateway-shared-secret`) is rotated the same way with a brief dual-accept window
(update API first, then gateway).

## Backup and restore

Postgres Flexible Server automated backups (7 days dev/test, 35 days prod, geo-redundant in prod).
Point-in-time restore to a new server, run `verify-audit` against it, then switch the `database-url`
secret. Dataverse mirror tables can be rebuilt from the API.

## Configuration changes

Rules, risk model and DOA are YAML in `config/`. Change through PR with capital planning and internal
controls approval; deploy as a new image. The rules version is logged with every readiness check.
