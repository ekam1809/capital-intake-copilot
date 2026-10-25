# ADR 0002: Sentence-level citations with regenerate-then-drop

* Status: Accepted
* Date: 2026-11-09

## Context

Funding documents must not contain unsupported claims. Rejecting a whole answer on any defect wastes good
content; silently rewriting it hides the problem.

## Decision

* Every generated sentence must end with at least one `[DOC-ID#n]` citation to a passage that was in the
  context window.
* Support = share of the sentence's content tokens present in the cited passage(s); threshold 0.5
  (configurable).
* On any failure, regenerate once with a strict instruction; then keep only grounded sentences and record
  the removed ones (`removed_sentences`) in the audit log.
* The guardrail node re-checks final drafts against the context and also blocks any approval claim and
  any citation to a quarantined passage.

## Consequences

* Drafts can be shorter than the model intended; an empty section is shown explicitly
  ("No supporting evidence found") so reviewers see the gap.
* Lexical support is cheap and explainable but can be fooled by paraphrase with changed meaning; an
  NLI/LLM-judge check is on the roadmap.
