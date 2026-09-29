"""Append-only, hash-chained (tamper-evident) audit log.

Each entry stores ``prev_hash`` and ``hash = sha256(canonical_json(entry_without_hash))``.
Altering, deleting or reordering any stored entry breaks the chain from that point on,
which :func:`verify_chain` detects. The database layer additionally blocks UPDATE and
DELETE on the audit table with triggers (see ``sql/schema.sql``).
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from pydantic import BaseModel, Field

from app.audit.pii import redact_obj
from app.domain.models import Actor, utcnow

GENESIS_HASH = "0" * 64


class AuditEntry(BaseModel):
    seq: int
    ts: str
    actor_id: str
    actor_type: str
    action: str
    entity_id: str
    payload: dict[str, Any] = Field(default_factory=dict)
    prev_hash: str
    hash: str = ""

    def body(self) -> dict[str, Any]:
        return self.model_dump(exclude={"hash"})


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)


def compute_hash(entry: AuditEntry) -> str:
    return hashlib.sha256(canonical_json(entry.body()).encode("utf-8")).hexdigest()


class AuditBackend(Protocol):
    """Storage operations the audit log needs (implemented by every store)."""

    def audit_insert(self, entry: AuditEntry) -> None: ...
    def audit_last(self) -> AuditEntry | None: ...
    def audit_entries(self, entity_id: str | None = None) -> list[AuditEntry]: ...


@dataclass
class VerificationResult:
    ok: bool
    checked: int
    broken_at: int | None = None
    reason: str = ""


def verify_chain(entries: Iterable[AuditEntry]) -> VerificationResult:
    """Recompute every hash and link; report the first broken sequence number."""
    prev = GENESIS_HASH
    expected_seq = 1
    count = 0
    for e in entries:
        count += 1
        if e.seq != expected_seq:
            return VerificationResult(
                False, count, e.seq, f"sequence gap: expected {expected_seq}, got {e.seq}"
            )
        if e.prev_hash != prev:
            return VerificationResult(False, count, e.seq, "prev_hash does not match previous entry")
        if compute_hash(e) != e.hash:
            return VerificationResult(False, count, e.seq, "entry content does not match its hash")
        prev = e.hash
        expected_seq += 1
    return VerificationResult(True, count)


class AuditLog:
    """Writes redacted, hash-chained entries through an :class:`AuditBackend`."""

    def __init__(self, backend: AuditBackend, clock: Callable[[], datetime] = utcnow) -> None:
        self.backend = backend
        self.clock = clock
        self._lock = threading.Lock()

    def record(
        self, actor: Actor, action: str, entity_id: str, payload: dict[str, Any] | None = None
    ) -> AuditEntry:
        """Append one entry. Payload strings are PII-redacted before hashing and storage."""
        with self._lock:
            last = self.backend.audit_last()
            entry = AuditEntry(
                seq=(last.seq + 1) if last else 1,
                ts=self.clock().isoformat(),
                actor_id=actor.id,
                actor_type=actor.type.value,
                action=action,
                entity_id=entity_id,
                payload=redact_obj(payload or {}),
                prev_hash=last.hash if last else GENESIS_HASH,
            )
            entry.hash = compute_hash(entry)
            self.backend.audit_insert(entry)
            return entry

    def entries(self, entity_id: str | None = None) -> list[AuditEntry]:
        return self.backend.audit_entries(entity_id)

    def verify(self) -> VerificationResult:
        return verify_chain(self.backend.audit_entries(None))
