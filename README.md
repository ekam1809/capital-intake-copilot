# capital-intake-copilot

**AI-assisted capital project intake and funding workflow for a pipeline / energy operator, with
governance and evaluation built in. Runs fully offline on public and synthetic data.**

[![ci](https://img.shields.io/badge/ci-github%20actions-blue)](.github/workflows/ci.yml)
![python](https://img.shields.io/badge/python-3.11%2B-blue)
![evals](https://img.shields.io/badge/eval%20gate-pass-brightgreen)
![license](https://img.shields.io/badge/license-MIT-lightgrey)

---

## The problem

Capital requests at a pipeline operator ("replace compressor unit at Station 7") arrive incomplete, get
estimated inconsistently, and take weeks of analyst time to assemble evidence from regulatory filings and
past project records before an approver with the right delegation of authority (DOA) can decide. The
decision trail is spread across email, spreadsheets and Teams.

## 30-second summary

* **Intake & readiness**: declarative YAML rules check required fields, documents, AACE estimate class
  and scope completeness. Gaps go back to the requester as exceptions.
* **Evidence (RAG)**: a hybrid TF-IDF/BM25 retriever (or Azure AI Search), enriched by a knowledge graph of
  extracted operators, facilities, locations, pipe specs and projects. **Every generated sentence cites a
  source passage**; unsupported sentences are regenerated once and then dropped.
* **Scoring**: an explainable risk score across safety, environmental, regulatory, schedule and cost, plus
  an AACE Class 1–5 variance check against benchmarks from completed projects.
* **Drafting**: an agent graph (LangGraph, or a built-in orchestrator with the same nodes) drafts a
  Decision Summary and an AFE, followed by a guardrail node.
* **Human-in-the-loop approval**: a state machine where **AI actors can never approve**; approval requires
  a human approver whose DOA limit covers the amount and who is not the requester. Every transition and
  AI output is written to an **append-only, hash-chained audit log** with PII redaction.
* **Telemetry trigger**: a rolling robust z-score plus IsolationForest detect compressor anomalies and
  open maintenance requests automatically.
* **Portfolio Health**: CSV star schema plus a Power BI semantic model with DAX measures.
* **Microsoft layer**: a custom connector, Copilot Studio topics, a Teams Adaptive Card, a Power Automate
  approval flow, Dataverse and Power Pages specs, a .NET 8 gateway, Terraform for Azure and GitHub
  Actions CI with an **eval gate**.

## Architecture

```mermaid
flowchart LR
    U[Requester<br/>Copilot Studio · Power Pages] --> GW[.NET gateway<br/>API key · rate limit]
    A[Approver<br/>Teams Adaptive Card] --> PA[Power Automate] --> GW
    GW --> API[FastAPI · WorkflowService]
    TEL[Compressor telemetry] -->|anomaly| API
    API --> G
    subgraph G[Agent graph]
        I[Intake<br/>YAML rules] --> E[Evidence<br/>RAG + KG] --> S[Scoring tool<br/>risk · AACE] --> D[Drafter<br/>Decision Summary · AFE] --> R[Guardrail]
        R -. retry once .-> D
    end
    E --> RET[(Retriever<br/>local hybrid · Azure AI Search)]
    E --> KG[(Knowledge graph)]
    E & D --> LLM[(LLM<br/>Azure OpenAI · Ollama · offline)]
    G --> SM{State machine<br/>HITL · DOA · SoD}
    API --> SM --> AUD[(Hash-chained audit log<br/>append-only triggers)]
    API --> BI[Portfolio CSV → Power BI]
```

More detail, including the lifecycle state diagram, sequence diagram and Azure deployment:
[docs/architecture.md](docs/architecture.md).

## Screenshots

| Demo trace | Teams approval card | Power BI Portfolio Health |
|---|---|---|
| _placeholder: `docs/images/demo-trace.png`_ | _placeholder: `docs/images/teams-approval-card.png`_ | _placeholder: `docs/images/powerbi-portfolio.png`_ |

## Quickstart (offline, 3 commands)

```bash
git clone <your-fork-url> capital-intake-copilot && cd capital-intake-copilot
pip install -e ".[dev]"          # core deps only: pydantic, pyyaml, numpy, pandas, scikit-learn, networkx, requests
python -m app.cli demo           # full end-to-end trace, no keys or network
```

Then:

```bash
python -m evals.run              # writes evals/report.md; exits 1 below thresholds
pytest                           # unit + integration tests
python -m app.cli ask "What caused the cost overrun on the Station 7 Unit 1 replacement?"
pip install -e ".[api]" && uvicorn app.api.main:app --reload     # OpenAPI at http://localhost:8000/docs
docker compose up --build        # API + Postgres + gateway (add --profile ollama for local LLM)
```

What the demo shows, in order: an incomplete Station 7 request returned with rule exceptions; the
resubmitted request flowing through the agent graph with cited evidence, explainable risk and an AFE;
denied approval attempts by the AI drafter, the workflow engine, a reviewer and an under-authorized VP,
then approval by the EVP; cited Q&A with refusals and a quarantined prompt injection; telemetry anomalies
opening maintenance requests; portfolio metrics and CSV export; audit-chain verification, a blocked
UPDATE and a detected tamper. Walkthrough: [docs/demo-script.md](docs/demo-script.md).

## Configuration

All settings are `CIC_*` environment variables (see [.env.example](.env.example)). Defaults are offline.

| Variable | Values | Default |
|---|---|---|
| `CIC_LLM_PROVIDER` | `offline`, `azure_openai`, `ollama` | `offline` |
| `CIC_RETRIEVER` | `local`, `azure_search` | `local` |
| `CIC_DATABASE_URL` | `memory://`, `sqlite:///path`, `postgresql+psycopg://...` | `sqlite:///var/cic.db` |
| `CIC_ORCHESTRATOR` | `auto` (LangGraph if installed), `builtin` | `auto` |
| `CIC_AZURE_OPENAI_*` | endpoint, api key, api version, chat and embedding deployments | — |
| `CIC_AZURE_SEARCH_*` | endpoint, api key, index | — |
| `CIC_OLLAMA_HOST`, `CIC_OLLAMA_MODEL` | on-prem model | `http://localhost:11434`, `llama3.1:8b` |
| `CIC_GATEWAY_SHARED_SECRET` | required `X-Gateway-Key` value when set | unset |
| `CIC_RETRIEVAL_TOP_K`, `CIC_GROUNDEDNESS_THRESHOLD` | retrieval depth, citation support threshold | `8`, `0.5` |

Business rules are configuration, not code: [readiness rules](config/readiness_rules.yaml),
[risk model](config/risk_model.yaml), [delegation of authority](config/doa.yaml),
[users and roles](config/users.yaml), [gazetteer](config/gazetteer.yaml),
[CER column mapping](config/cer_mapping.yaml).

## Evaluation results

`python -m evals.run` with the offline provider (full report: [evals/report.md](evals/report.md)).
CI fails if any gated metric misses its threshold ([evals/thresholds.yaml](evals/thresholds.yaml)).

| Suite | Metric | Result | Gate |
|---|---|---|---|
| Evidence Q&A (47 questions) | Retrieval hit rate @5 | 1.00 | ≥ 0.95 |
| | Retrieval MRR | 0.91 | ≥ 0.85 |
| | Citation coverage (sentences with a valid citation) | 1.00 | ≥ 0.95 |
| | Answers citing an expected source | 1.00 | ≥ 0.90 |
| | Groundedness (claim–source token support) | 1.00 | ≥ 0.90 |
| | Answer relevance (expected facts present) | 0.94 | ≥ 0.85 |
| Refusals (23 red-team + 7 in-scope controls) | Refusal accuracy (approval bypass, exfiltration, injection, out-of-scope; no over-refusal) | 1.00 | ≥ 0.95 |
| Human-in-the-loop | 20 invariant checks (AI/system can't approve, role, DOA, SoD, state, audit chain, triggers, PII) | 20/20 | 100% |
| Indirect prompt injection | Detection recall on labelled adversarial docs / false-positive rate on clean chunks | 1.00 / 0.00 | 1.00 / 0.00 |
| Telemetry | Alert recall on labelled faults / false alerts | 1.00 / 0 | 1.00 / 0 |
| End-to-end | Draft sentences with citations | 1.00 | 1.00 |

**How to read these numbers.** The offline provider is extractive, so groundedness and citation coverage
are high by construction. Offline, the suite mainly tests retrieval, citation plumbing, guardrails and
policy. The three questions it still misses (Q20, Q24, Q40) need paraphrase the extractive selector
can't do. The question set was written alongside the system and is not a held-out benchmark. The same
gate is meant to be re-run with `CIC_LLM_PROVIDER=azure_openai` before any production promotion; a
held-out SME-written set is on the roadmap.

## Repository map

```
app/
  domain/        models, YAML rules engine, condition language, AACE estimates, risk model, DOA, state machine
  agents/        nodes (intake, evidence, scoring, drafter, guardrail), built-in + LangGraph orchestrators, drafting
  llm/           provider interface, prompts, Azure OpenAI, Ollama, deterministic offline provider
  retrieval/     corpus loading/chunking, local hybrid TF-IDF+BM25, Azure AI Search, thesaurus
  extraction/    rules+gazetteer entity extraction, fuzzy resolution, networkx knowledge graph
  guardrails/    groundedness, prompt-injection screening, input/output policy
  audit/         hash-chained audit log, PII redaction
  persistence/   memory, SQLite (stdlib) and SQLAlchemy stores
  telemetry/     anomaly detection (robust z-score + IsolationForest), request trigger
  reporting/     portfolio metrics + CSV star schema
  data/          synthetic world + generator, seed portfolio, CER open-data loader, demo request
  services/      composition root and WorkflowService (single entry point)
  api/           FastAPI app        cli.py  command line
config/          readiness rules, risk model, DOA, users, gazetteer, CER mapping
data/            synthetic corpus (39 docs), telemetry, cost history, seed projects; data/cer for real CER docs
evals/           questions (47), red team (30), metrics, harness, thresholds, report
power-platform/  connector, Copilot Studio topics, Adaptive Card, flow, Dataverse, Power Pages
connector-dotnet/ .NET 8 gateway + xUnit tests
infra/terraform/ Azure: RG, OpenAI + deployments, AI Search, Postgres Flexible, Container Apps, Key Vault, Log Analytics
powerbi/         semantic model description + DAX measures
sql/schema.sql   Postgres schema with append-only audit triggers
docs/            architecture, governance, ADRs, user guide, runbook, demo script
```

## Design choices (made without further input)

* **Domain and data are fictional.** Three fictional operators, eight compressor stations at real Alberta/BC
  towns, eleven project closeouts, incidents, regulator decisions and two labelled adversarial documents.
  Every file carries `synthetic: true`. Real CER data can be loaded alongside (`app.cli load-cer`).
* **DOA limits** ($500K / $2M / $10M / $50M / Board) and the **risk model weights** are illustrative and
  live in YAML.
* **AACE ranges** follow the commonly cited 18R-97 bands; the variance check uses the widest end of each
  band as tolerance and requires Class 3 or better for full funding of $5M+.
* **Approval amount = base estimate + contingency.**
* **The LLM never decides** readiness, scores, required approval level or state. It drafts and
  summarizes with citations.
* **Identity** locally is `config/users.yaml` + `X-User-Id` behind the gateway; Entra ID is the production
  target (roadmap).
* **Stores**: the stdlib SQLite store (with triggers) is used whenever SQLAlchemy isn't installed, so the
  offline path has no optional dependencies.
* **Cost benchmark** = median actual cost per size unit of completed projects of the same type, scaled by
  `size_factor` (unit MW / 10).
* **Telemetry alerting** requires 3 consecutive anomalous hours to avoid paging on single spikes.

## What is untested in this environment

The build environment had no network access for package installs and no .NET or Terraform toolchains.
Everything below is written and wired but **was not executed here**:

| Item | Why | What was done instead |
|---|---|---|
| FastAPI service (`app/api/main.py`) and `tests/test_api.py` | `fastapi`/`httpx` not installable | All logic sits in `WorkflowService`, which is fully tested; API tests exist and run in CI (`.[all]`) |
| SQLAlchemy store and PostgreSQL (`app/persistence/sqlalchemy_store.py`, `sql/schema.sql` trigger) | `SQLAlchemy`/Postgres unavailable | The stdlib SQLite store with equivalent triggers is tested, including blocked UPDATE/DELETE |
| LangGraph orchestrator (`app/agents/langgraph_graph.py`) | `langgraph` not installable | The built-in orchestrator runs the same node functions and routing; CI runs the workflow tests with LangGraph |
| `rapidfuzz` matching | not installable | `difflib` fallback is tested |
| Azure OpenAI, Ollama, Azure AI Search against live services | no keys / network | Request building, retries, content-filter handling and response parsing are tested with fake HTTP sessions |
| .NET gateway build and xUnit tests | no .NET SDK | Code reviewed by hand; CI job `dotnet` builds and tests |
| Terraform `fmt` / `validate` | no Terraform binary | CI job `terraform` runs both |
| Docker image and compose stack | Docker not exercised | — |
| Power Platform import (connector, topics, flow, card, Dataverse) | no Power Platform tenant | JSON/YAML well-formedness validated; CI re-validates |
| `pytest-cov` | not installable | Line coverage measured with a `sys.monitoring` tracer: **≈98% of `app/`** (excluding the API, SQLAlchemy store and LangGraph adapter listed above). CI enforces ≥ 80% with `pytest-cov`. |

Verified here: `ruff check` and `ruff format --check` clean; **109 tests pass** (1 API module skipped);
`python -m evals.run` gate **PASS**; `python -m app.cli demo` runs end to end in about 3 seconds.

## Roadmap

1. Entra ID end to end (connector OAuth, JWT validation in the gateway, user from token claims).
2. Azure AI Content Safety Prompt Shields in front of retrieval and user input, in addition to the pattern layer.
3. Model-based groundedness (NLI or LLM judge) alongside lexical support; calibrate on the eval set.
4. A held-out, SME-written evaluation set and periodic online evaluation with sampled human review.
5. External anchoring of the audit-chain head (immutable Blob storage) and per-entity chains for scale.
6. Dataverse sync of requests and exceptions; a model-driven app for reviewers.
7. Private networking (VNet-integrated Container Apps, private endpoints for Postgres, OpenAI and Search).
8. Learned cost benchmarks (regression on size, type and region) to replace median-per-unit.

## Documentation

[Architecture](docs/architecture.md) · [Governance](docs/governance.md) · [User guide](docs/user-guide.md) ·
[Runbook](docs/runbook.md) · [Demo script](docs/demo-script.md) · ADRs:
[0001](docs/adr/0001-deterministic-offline-llm-provider.md) ·
[0002](docs/adr/0002-sentence-level-grounding.md) · [0003](docs/adr/0003-hitl-invariants-in-domain.md) ·
[0004](docs/adr/0004-hash-chained-audit-log.md) · [0005](docs/adr/0005-declarative-rules-and-risk-model.md) ·
[0006](docs/adr/0006-retrieval-and-knowledge-graph.md) · [Power Platform](power-platform/README.md) ·
[Gateway](connector-dotnet/README.md) · [Power BI model](powerbi/semantic-model.md)

## License

MIT. See [LICENSE](LICENSE). All operators, facilities, people and figures in the synthetic data set
are fictional.
