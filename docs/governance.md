# Governance

How the system stays safe, accountable and auditable. Written as the operating model a Power Platform
Centre of Excellence (CoE) and an internal-audit reviewer would expect.

## 1. Responsible AI principles applied

| Principle | Control in this system | Evidence |
|---|---|---|
| Human accountability | AI and system actors cannot approve or reject; approvals need a human approver with DOA authority | `state_machine.py`; HITL suite in `evals/report.md` |
| Transparency | Every generated sentence carries a citation; drafts are labelled as AI-drafted and "not an approval" | Decision Summary / AFE templates |
| Reliability | Groundedness check with regeneration and sentence dropping; deterministic offline provider for regression | `guardrails/grounding.py`; eval gate in CI |
| Safety & security | Prompt-injection screening of retrieved passages; input policy for bypass/exfiltration; gateway auth | `guardrails/`; `connector-dotnet/` |
| Privacy | PII redaction before anything is written to the audit log; synthetic data by default | `audit/pii.py` |
| Fairness / consistency | Readiness and risk scoring are declarative rules, applied identically to every request; the LLM never scores | `config/*.yaml` |
| Measurability | 47-question evidence set, 30 refusal prompts, 20 HITL invariants, telemetry and injection suites | `evals/` |

The model drafts and summarizes. Deterministic code decides readiness, risk, required approval level and
state. People decide funding.

## 2. Access control

| Role | Who | Can | Cannot |
|---|---|---|---|
| requester | engineers, project managers | submit, resubmit own returned requests, ask evidence questions | approve, process others' requests |
| reviewer | capital planning analysts | run the pipeline, return requests, telemetry scan | approve or reject |
| approver (L1–L4) | managers → EVP/CFO | approve/reject within DOA limit, return | approve own requests, exceed limit |
| admin | platform team | audit verification, configuration | approve (no DOA level) |
| ai:* / system:* | pipeline nodes, telemetry monitor | analysis transitions, open telemetry requests (owned by a human engineer) | approve, reject, submit as AI |

Locally the directory is `config/users.yaml`. In Azure, roles map to Entra ID security groups
(`sg-cic-requesters`, `sg-cic-reviewers`, `sg-cic-approvers-L1..L4`), surfaced to Dataverse through teams
and to the API through the gateway. The API trusts `X-User-Id` only when the call carries the gateway
shared secret.

## 3. Delegation of authority (DOA)

Limits (illustrative, `config/doa.yaml`) apply to **base estimate + contingency**:

| Level | Title | Limit (CAD) |
|---|---|---|
| L1 | Area Manager | 500,000 |
| L2 | Director | 2,000,000 |
| L3 | Vice President | 10,000,000 |
| L4 | Executive VP / CFO | 50,000,000 |
| L5 | Board of Directors | unlimited |

* The AFE states the minimum level required; any higher level may also approve.
* Segregation of duties: the requester can never decide their own request.
* Every denied attempt (wrong actor, role, limit, state) is itself audited as `decision_denied`.
* A Power BI governance tile, *Approvals Above Own Limit (should be 0)*, provides continuous control
  monitoring.

## 4. Auditability

* **What is logged:** submissions, every transition (actor, from, to, time), readiness results with rule
  set version, every AI output (node, provider, model, prompt fingerprint, citations, removed sentences,
  redacted text), quarantined passages, guardrail checks, refusals, decisions and denials.
* **Prompt fingerprints** (hash of task, question, instruction and context ids) are logged instead of full
  prompts, so an output can be reproduced from the corpus version without storing duplicated content.
* **Tamper evidence:** each entry stores `prev_hash` and `hash = sha256(canonical entry)`. `GET
  /audit/verify` or `python -m app.cli verify-audit` recomputes the chain; any edit, deletion or
  reordering breaks it at a reported sequence number.
* **Append-only storage:** database triggers reject UPDATE, DELETE and TRUNCATE on `audit_log` (Postgres)
  and UPDATE/DELETE (SQLite). The app role is granted only SELECT/INSERT.
* **Retention:** audit rows are kept for the life of the asset plus 7 years (align with records policy);
  Log Analytics retains platform logs 30–90 days per environment.
* **Periodic anchoring (roadmap):** publish the latest hash daily to immutable Blob storage so even a DBA
  with trigger-drop rights cannot rewrite history unnoticed.

## 5. Data handling

| Data | Classification | Handling |
|---|---|---|
| Synthetic corpus, telemetry, projects | Public / synthetic | Labelled `synthetic: true`; safe for demos |
| CER open data | Public | Loaded unchanged with source attribution (`synthetic: false`) |
| Real project requests and estimates | Confidential | Stays in the tenant: Azure OpenAI (no training on customer data), Postgres, Key Vault-managed secrets |
| Personal data (names, emails, phones) | Personal | Redacted from audit payloads; user ids rather than names in logs |
| Model prompts/outputs | Confidential | Azure OpenAI abuse monitoring settings reviewed with Microsoft; on-prem Ollama mode keeps all inference inside the network |

Data residency: resources default to Canada Central / Canada East (`infra/terraform/variables.tf`).

## 6. Environment strategy and CoE alignment

| Environment | Purpose | Power Platform | Azure | Data |
|---|---|---|---|---|
| dev | build, unit tests, maker work | Developer environment, unmanaged solution | `envs/dev.tfvars`, scale-to-zero | synthetic only |
| test | UAT, eval gate against real model | Sandbox, managed solution | `envs/test.tfvars` | synthetic + masked samples |
| prod | business use | Production, managed solution, DLP enforced | `envs/prod.tfvars`, HA Postgres, min replicas ≥ 1 | real |

* **ALM:** connector, flow, topics and tables ship in one solution; environment variables hold the
  gateway host, service user id and Teams ids; connection references are rebound per environment.
  Promotion via Power Platform Pipelines or `pac solution` in GitHub Actions.
* **DLP:** the custom connector is classified *Business* together with Teams, Dataverse and Approvals; HTTP
  and consumer connectors are *Blocked* in the production environment.
* **Change control:** rule, risk-model and DOA YAML changes require a PR approved by capital planning and
  internal controls; `rules_version` is logged with each readiness check.
* **Model changes:** switching model or deployment version requires the eval gate to pass against the same
  question set in test before the prod deployment is updated.
* **CoE Starter Kit:** inventory of the connector, flow and agent; maker compliance and orphaned-resource
  processes apply.

## 7. Known limitations and residual risk

* Pattern-based injection and policy detection can be evaded by novel phrasing; it is one layer alongside
  Azure AI Content Safety / Prompt Shields (roadmap) and the fact that the model has no tools that can
  change state.
* Lexical support scoring can pass a sentence that reuses source words with changed meaning; a
  model-based entailment check is on the roadmap and is the main reason the eval gate must be re-run
  with the production model.
* The local user directory and API keys are for development; production identity should be Entra ID
  tokens end to end.
