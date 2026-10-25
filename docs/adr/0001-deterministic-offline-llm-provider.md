# ADR 0001: Deterministic offline LLM provider behind a task-level interface

* Status: Accepted
* Date: 2026-11-09

## Context

The project must run end to end (demo, tests, evaluations, CI) with no API keys or network access, and
later run against Azure OpenAI or an on-prem model without code changes. Mocking a chat API at the HTTP
level would make tests brittle and would not exercise citation and refusal behaviour.

## Decision

Callers describe *what* they need with a `GenerationRequest` (task, question, numbered context passages,
instruction, strict flag). Providers implement `generate()`:

* `AzureOpenAIProvider` and `OllamaProvider` render the request into chat messages using one prompt
  module (`app/llm/prompts.py`), temperature 0.
* `OfflineProvider` honours the same contract extractively: it selects the passage sentences that best
  match the question (aspect terms vs entity terms, a small domain thesaurus, section-heading cues),
  appends their chunk ids as citations, and returns `INSUFFICIENT_EVIDENCE` when nothing matches.

## Consequences

* The full workflow, guardrails and audit trail are tested deterministically.
* Offline groundedness is near 1.0 by construction, so offline evals mostly measure retrieval, citation
  plumbing and policy. The README and report say so; the eval gate must be re-run with
  `CIC_LLM_PROVIDER=azure_openai` before production.
* Prompt changes live in one file and are versioned with the code.
