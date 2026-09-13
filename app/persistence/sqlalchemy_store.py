"""SQLAlchemy 2.0 store for SQLite and PostgreSQL.

The schema mirrors ``sql/schema.sql``. On PostgreSQL the append-only trigger is
created by that script (run by docker-compose / migrations); on SQLite the equivalent
triggers are created here so both backends behave the same.
"""

from __future__ import annotations

import json
import threading

from sqlalchemy import (
    Column,
    Float,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    event,
    insert,
    select,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.exc import DBAPIError

from app.audit.log import AuditEntry
from app.domain.models import ProjectRequest
from app.persistence.base import AuditTamperBlocked

metadata = MetaData()

project_requests = Table(
    "project_requests",
    metadata,
    Column("id", String(32), primary_key=True),
    Column("state", String(32), nullable=False, index=True),
    Column("title", Text, nullable=False),
    Column("facility", Text),
    Column("approval_amount", Float),
    Column("risk_band", String(16)),
    Column("source", String(32)),
    Column("created_at", String(40), nullable=False),
    Column("updated_at", String(40), nullable=False),
    Column("document", Text, nullable=False),
)

audit_log = Table(
    "audit_log",
    metadata,
    Column("seq", Integer, primary_key=True, autoincrement=False),
    Column("ts", String(40), nullable=False),
    Column("actor_id", String(128), nullable=False),
    Column("actor_type", String(16), nullable=False),
    Column("action", String(64), nullable=False),
    Column("entity_id", String(64), nullable=False, index=True),
    Column("payload", Text, nullable=False),
    Column("prev_hash", String(64), nullable=False),
    Column("hash", String(64), nullable=False, unique=True),
)

_SQLITE_TRIGGERS = (
    "CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log "
    "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;",
    "CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log "
    "BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;",
)


class SqlAlchemyStore:
    """Store backed by any SQLAlchemy-supported database (SQLite locally, Postgres in Azure)."""

    def __init__(self, url: str, engine: Engine | None = None) -> None:
        self.engine = engine or create_engine(url, pool_pre_ping=True, future=True)
        self._lock = threading.Lock()
        metadata.create_all(self.engine)
        if self.engine.dialect.name == "sqlite":
            with self.engine.begin() as conn:
                for ddl in _SQLITE_TRIGGERS:
                    conn.exec_driver_sql(ddl)

            @event.listens_for(self.engine, "connect")
            def _fk_on(dbapi_conn, _record):  # pragma: no cover - sqlite pragma
                dbapi_conn.execute("PRAGMA foreign_keys=ON")

    def save_request(self, request: ProjectRequest) -> None:
        values = {
            "id": request.id,
            "state": request.state.value,
            "title": request.title,
            "facility": request.facility,
            "approval_amount": request.approval_amount,
            "risk_band": request.risk.band if request.risk else None,
            "source": request.source,
            "created_at": request.created_at.isoformat(),
            "updated_at": request.updated_at.isoformat(),
            "document": request.model_dump_json(),
        }
        with self.engine.begin() as conn:
            exists = conn.execute(
                select(project_requests.c.id).where(project_requests.c.id == request.id)
            ).first()
            if exists:
                conn.execute(
                    project_requests.update().where(project_requests.c.id == request.id).values(**values)
                )
            else:
                conn.execute(insert(project_requests).values(**values))

    def get_request(self, request_id: str) -> ProjectRequest | None:
        with self.engine.connect() as conn:
            row = conn.execute(
                select(project_requests.c.document).where(project_requests.c.id == request_id)
            ).first()
        return ProjectRequest.model_validate_json(row[0]) if row else None

    def list_requests(self, state: str | None = None) -> list[ProjectRequest]:
        stmt = select(project_requests.c.document).order_by(project_requests.c.created_at)
        if state:
            stmt = stmt.where(project_requests.c.state == state)
        with self.engine.connect() as conn:
            rows = conn.execute(stmt).all()
        return [ProjectRequest.model_validate_json(r[0]) for r in rows]

    def audit_insert(self, entry: AuditEntry) -> None:
        data = entry.model_dump()
        data["payload"] = json.dumps(entry.payload, sort_keys=True, default=str)
        with self._lock, self.engine.begin() as conn:
            conn.execute(insert(audit_log).values(**data))

    @staticmethod
    def _to_entry(row: object) -> AuditEntry:
        data = dict(row._mapping)  # type: ignore[attr-defined]
        data["payload"] = json.loads(data["payload"])
        return AuditEntry(**data)

    def audit_last(self) -> AuditEntry | None:
        with self.engine.connect() as conn:
            row = conn.execute(select(audit_log).order_by(audit_log.c.seq.desc()).limit(1)).first()
        return self._to_entry(row) if row else None

    def audit_entries(self, entity_id: str | None = None) -> list[AuditEntry]:
        stmt = select(audit_log).order_by(audit_log.c.seq)
        if entity_id:
            stmt = stmt.where(audit_log.c.entity_id == entity_id)
        with self.engine.connect() as conn:
            return [self._to_entry(r) for r in conn.execute(stmt).all()]

    def execute_raw(self, sql: str, args: dict[str, object] | None = None) -> None:
        try:
            with self.engine.begin() as conn:
                conn.execute(text(sql), args or {})
        except DBAPIError as exc:
            if "append-only" in str(exc):
                raise AuditTamperBlocked(str(exc)) from exc
            raise
