# ADR 0005: Declarative YAML for readiness rules, risk model and DOA

* Status: Accepted
* Date: 2026-11-09

## Context

Readiness criteria, risk weights and approval limits change through business governance, not software
releases, and must be reviewable by non-developers and auditors.

## Decision

* `config/readiness_rules.yaml`: typed checks (`field_present`, `document_present`, `estimate_class_max`,
  `scope_keywords`, ...) with `when` conditions and blocking/warning severity.
* `config/risk_model.yaml`: per-factor base + contributions with reasons, weights summing to 1.0, bands.
* `config/doa.yaml`: levels and limits.
* One small condition language (`path/op/value`, `all/any/not`) shared by rules and scoring.

## Consequences

* Each exception and each risk point traces to a rule id or reason string shown to users.
* The LLM never decides readiness, scores or limits; outputs are reproducible.
* Config changes need PR review and are versioned (`rules_version` is written to the audit log).
