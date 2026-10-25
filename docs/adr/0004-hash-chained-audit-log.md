# ADR 0004: Hash-chained audit log plus database-level append-only enforcement

* Status: Accepted
* Date: 2026-11-09

## Context

Auditors need to trust that approvals and AI outputs were not altered after the fact. Application-level
"we never update" is not evidence.

## Decision

* Each entry stores `seq`, `prev_hash` and `hash = sha256(canonical_json(entry))`; payloads are
  PII-redacted *before* hashing so the stored record is the hashed record.
* Database triggers block UPDATE/DELETE (and TRUNCATE on Postgres) on `audit_log`; the app role has only
  SELECT/INSERT.
* `verify_chain` reports the first broken sequence number; exposed via API and CLI.

## Consequences

* Tampering requires both bypassing the trigger (DBA rights) and recomputing every later hash; anchoring the
  head hash externally (roadmap) closes the remaining gap.
* Appends are serialized through a lock (single writer per process); at higher volume, move to a sequence
  plus `SELECT ... FOR UPDATE` on the head row, or per-entity chains.
