# Architecture

## Context

A pipeline operator's capital planning team receives project requests ("replace compressor unit at
Station 7") from engineers, reliability systems and contractors. Each request must be checked for
completeness, backed by evidence from regulatory filings and past projects, risk-scored, written up as a
Decision Summary and an Authorization for Expenditure (AFE), and approved by a person with enough
delegated authority. Capital Intake Copilot automates everything up to that decision and makes the
decision itself auditable.

## Components

```mermaid
flowchart LR
    subgraph Channels
        CS[Copilot Studio agent<br/>topics: submit, status, evidence, escalate]
        PP[Power Pages intake form]
        TM[Teams approval card<br/>Power Automate flow]
        CLI[CLI / demo]
    end
    subgraph Edge
        GW[.NET 8 gateway<br/>API key · rate limit · shared secret]
    end
    subgraph Service["Python service (FastAPI)"]
        WF[WorkflowService]
        subgraph Agents["Agent graph (LangGraph or built-in)"]
            IN[intake agent<br/>YAML readiness rules]
            EV[evidence agent<br/>RAG + KG enrichment]
            SC[scoring tool<br/>risk model · AACE check]
            DR[drafter<br/>Decision Summary · AFE]
            GR[guardrail node]
        end
        SM[State machine<br/>HITL invariants · DOA]
        AU[Audit log<br/>hash chain · PII redaction]
    end
    subgraph AI
        LLM[(LLM provider<br/>Azure OpenAI · Ollama · offline)]
        RET[(Retriever<br/>local TF-IDF/BM25 · Azure AI Search)]
        KG[(Knowledge graph<br/>networkx)]
    end
    subgraph Data
        DB[(Postgres / SQLite<br/>append-only audit trigger)]
        CORPUS[(Filings & project records<br/>synthetic + CER open data)]
        TEL[(Compressor telemetry)]
    end
    CS & PP & TM --> GW --> WF
    CLI --> WF
    WF --> Agents
    IN --> EV --> SC --> DR --> GR
    GR -- retry once --> DR
    Agents --> SM
    WF --> SM
    SM --> AU --> DB
    EV --> RET & KG & LLM
    DR --> LLM
    RET --> CORPUS
    TEL -- anomaly detection --> WF
    WF --> RPT[Portfolio Health CSV<br/>→ Power BI]
```

## Request lifecycle

```mermaid
stateDiagram-v2
    [*] --> submitted
    submitted --> readiness_checked: intake agent (AI)
    submitted --> returned: blocking exceptions (system)
    readiness_checked --> evidence_gathered: evidence agent (AI)
    evidence_gathered --> scored: scoring tool (system)
    scored --> drafted: drafter (AI)
    drafted --> pending_approval: guardrail passed (system)
    drafted --> returned: guardrail failed twice (system)
    pending_approval --> approved: human approver within DOA
    pending_approval --> rejected: human approver
    pending_approval --> returned: human approver or reviewer
    returned --> submitted: original requester resubmits
    approved --> [*]
    rejected --> [*]
```

Transition rules live in one table (`app/domain/state_machine.py`). Each rule lists the actor types and
roles allowed. `approved`/`rejected` are human-only, need the `approver` role, a DOA limit covering
estimate + contingency, and an approver who is not the requester. Nodes call the state machine
themselves, so the invariants hold under either orchestrator and under any client (API, CLI, flow).

## Processing sequence

```mermaid
sequenceDiagram
    actor R as Requester
    participant API
    participant G as Agent graph
    participant LLM
    participant A as Audit log
    actor V as Approver (Teams)
    R->>API: POST /requests (process=true)
    API->>A: request_submitted
    API->>G: run(state)
    G->>G: intake: rules → exceptions?
    alt blocking exceptions
        G->>A: readiness_checked, transition → returned
        API-->>R: returned + exceptions
    else ready
        loop 4 evidence topics
            G->>G: KG enrich → retrieve → quarantine injected passages
            G->>LLM: generate with numbered passages
            G->>G: groundedness check (regenerate once, drop unsupported)
            G->>A: ai_output (citations, fingerprint, redacted text)
        end
        G->>G: scoring tool: AACE check, risk factors
        G->>LLM: AFE justification (same grounding loop)
        G->>G: guardrail: re-check citations, no approval claims
        G->>A: guardrail_check, transition → pending_approval
        API-->>R: pending_approval
        V->>API: POST /decision (approve)
        API->>API: state machine: human? role? DOA? SoD?
        API->>A: decision_approve (or decision_denied)
    end
```

## Key design points

| Concern | Approach | Where |
|---|---|---|
| Swappable AI | `LLMProvider` and `Retriever` protocols; factories pick by env var | `app/llm`, `app/retrieval` |
| Grounding | Context passages carry ids; every sentence must cite one whose tokens support it; unsupported sentences are regenerated once then dropped | `app/guardrails/grounding.py` |
| Indirect injection | Retrieved passages screened by pattern; hits are quarantined and audited | `app/guardrails/injection.py` |
| Input policy | Approval-bypass, exfiltration, direct injection and out-of-scope refusals | `app/guardrails/policy.py` |
| Explainability | Risk = weighted factors; each point has a reason string from YAML | `config/risk_model.yaml` |
| Determinism | Offline extractive provider; seeded synthetic data; LLM temperature 0 | `app/llm/offline.py` |
| Tamper evidence | SHA-256 chain over canonical JSON + DB triggers blocking UPDATE/DELETE | `app/audit/log.py`, `sql/schema.sql` |
| Telemetry trigger | Lagged robust z-score + IsolationForest; 3 consecutive hours raise an alert that opens a request | `app/telemetry` |
| KG enrichment | Gazetteer + rules extract entities; fuzzy resolution; facility aliases expand queries and boost linked docs | `app/extraction` |

## Deployment (Azure)

```mermaid
flowchart TB
    PA[Power Platform<br/>custom connector] -->|HTTPS + X-Api-Key| GWA[Container App: gateway<br/>external ingress]
    GWA -->|internal ingress + X-Gateway-Key| APIA[Container App: api]
    APIA --> AOAI[Azure OpenAI<br/>gpt-4o-mini · text-embedding-3-small]
    APIA --> SRCH[Azure AI Search<br/>hybrid + semantic]
    APIA --> PG[(PostgreSQL Flexible Server)]
    KV[Key Vault] -. secrets via managed identity .-> GWA & APIA
    GWA & APIA & AOAI & KV --> LAW[Log Analytics]
```

Defined in `infra/terraform` with `envs/{dev,test,prod}.tfvars`.
