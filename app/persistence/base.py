"""Storage interface shared by the in-memory, SQLite (stdlib) and SQLAlchemy stores."""

from __future__ import annotations

from typing import Protocol

from app.audit.log import AuditEntry
from app.domain.models import ProjectRequest


class AuditTamperBlocked(RuntimeError):
    """Raised when an UPDATE/DELETE on the audit table is blocked by the database."""


class Store(Protocol):
    def save_request(self, request: ProjectRequest) -> None: ...
    def get_request(self, request_id: str) -> ProjectRequest | None: ...
    def list_requests(self, state: str | None = None) -> list[ProjectRequest]: ...
    def audit_insert(self, entry: AuditEntry) -> None: ...
    def audit_last(self) -> AuditEntry | None: ...
    def audit_entries(self, entity_id: str | None = None) -> list[AuditEntry]: ...


class MemoryStore:
    """Process-local store used by tests and evals."""

    def __init__(self) -> None:
        self._requests: dict[str, str] = {}
        self._audit: list[AuditEntry] = []

    def save_request(self, request: ProjectRequest) -> None:
        self._requests[request.id] = request.model_dump_json()

    def get_request(self, request_id: str) -> ProjectRequest | None:
        raw = self._requests.get(request_id)
        return ProjectRequest.model_validate_json(raw) if raw else None

    def list_requests(self, state: str | None = None) -> list[ProjectRequest]:
        items = [ProjectRequest.model_validate_json(v) for v in self._requests.values()]
        items = [r for r in items if state is None or r.state.value == state]
        return sorted(items, key=lambda r: r.created_at)

    def audit_insert(self, entry: AuditEntry) -> None:
        self._audit.append(entry.model_copy(deep=True))

    def audit_last(self) -> AuditEntry | None:
        return self._audit[-1].model_copy(deep=True) if self._audit else None

    def audit_entries(self, entity_id: str | None = None) -> list[AuditEntry]:
        return [e.model_copy(deep=True) for e in self._audit if entity_id is None or e.entity_id == entity_id]
