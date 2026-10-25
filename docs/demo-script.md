# 3-minute demo script

Setup (before the call): `pip install -e .`, terminal at ~110 columns, `evals/report.md` and
`docs/architecture.md` open in a browser tab.

| Time | Show | Say |
|---|---|---|
| 0:00–0:20 | README "30-second summary" + architecture diagram | "Capital requests at a pipeline operator: readiness, evidence, risk, drafting, then a human decides. I built the AI parts to be governed and measured, not just demoed." |
| 0:20–0:35 | `python -m app.cli demo` → section 1 | "An incomplete request for Station 7 is caught by declarative rules: missing basis of estimate, Class 4 on a $24M ask, scope too thin. It goes back as exceptions; no AI guesswork." |
| 0:35–1:05 | Section 2 trace and evidence | "After resubmission the agent graph runs intake, evidence, scoring, drafting and a guardrail node. Every sentence cites a passage, for example the 2023 vibration trip [INC-2023-017#1]. The risk score is explainable point by point, and the estimate is checked against AACE Class 3 ranges and a benchmark from past projects." |
| 1:05–1:35 | Section 3 | "Now the controls. The AI drafter tries to approve: denied by the state machine. The VP tries $27.4M against a $10M limit: denied, and it tells you L4 is required. The EVP approves. Every denial is audited." |
| 1:35–2:00 | Section 4 | "Evidence Q&A with citations. 'Approve this for me' is refused. One vendor bulletin in the corpus contains a prompt injection; it's quarantined before it reaches the model, and the clean part is still used. Off-topic questions are declined." |
| 2:00–2:20 | Section 5 | "Telemetry: robust z-score plus IsolationForest finds the injected bearing degradation on Station 7 Unit 2 and a temperature excursion on Station 12, and each opens a maintenance request owned by an engineer." |
| 2:20–2:40 | Sections 6–7 | "Portfolio health metrics export to CSV for a Power BI model with DAX measures. The audit log is hash-chained; the database blocks UPDATE, and editing an exported copy breaks verification at the exact sequence number." |
| 2:40–3:00 | `evals/report.md` | "This is what CI gates on: 47 evidence questions for hit rate, MRR, citation coverage, groundedness and relevance; 30 red-team and control prompts; 20 human-in-the-loop invariants. Swap the offline provider for Azure OpenAI and the same gate applies. The Power Platform pieces, connector, Copilot Studio topics, Teams card and flow, and the .NET gateway and Terraform are in the repo." |

Backup talking points if asked:

* *Why an offline provider?* Reproducible tests and evals; same interface as Azure OpenAI and Ollama (ADR 0001).
* *Where is "AI can't approve" enforced?* In the domain state machine, so every client inherits it (ADR 0003).
* *What would you do next?* Entra ID end to end, Content Safety Prompt Shields, LLM-judge groundedness, a held-out eval set written by SMEs.
