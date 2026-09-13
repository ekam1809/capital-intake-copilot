"""SQLite store using only the standard library.

Used for local/offline runs (and as the fallback when SQLAlchemy is not installed).
The audit table is protected with BEFORE UPDATE/DELETE triggers, mirroring the
Postgres trigger in ``sql/schema.sql``.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from app.audit.log import AuditEntry
from app.domain.models import ProjectRequest
from app.persistence.base import AuditTamperBlocked

SCHEMA = """
CREATE TABLE IF NOT EXISTS project_requests (
    id TEXT PRIMARY KEY,
    state TEXT NOT NULL,
    title TEXT NOT NULL,
    facility TEXT,
    approval_amount REAL,
    risk_band TEXT,
    source TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    document TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_requests_state ON project_requests(state);

CREATE TABLE IF NOT EXISTS audit_log (
    seq INTEGER PRIMARY KEY,
    ts TEXT NOT NULL,
    actor_id TEXT NOT NULL,
    actor_type TEXT NOT NULL,
    action TEXT NOT NULL,
    entity_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL UNIQUE
);
CREATE INDEX IF NOT EXISTS ix_audit_entity ON audit_log(entity_id);

CREATE TRIGGER IF NOT EXISTS audit_log_no_update BEFORE UPDATE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
CREATE TRIGGER IF NOT EXISTS audit_log_no_delete BEFORE DELETE ON audit_log
BEGIN SELECT RAISE(ABORT, 'audit_log is append-only'); END;
"""


class SqliteStore:
    """Thread-safe single-connection SQLite store."""

    def __init__(self, path: str | Path = ":memory:") -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.executescript(SCHEMA)

    def close(self) -> None:
        self._conn.close()

    # -- requests ----------------------------------------------------------------
    def save_request(self, request: ProjectRequest) -> None:
        row = (
            request.id,
            request.state.value,
            request.title,
            request.facility,
            request.approval_amount,
            request.risk.band if request.risk else None,
            request.source,
            request.created_at.isoformat(),
            request.updated_at.isoformat(),
            request.model_dump_json(),
        )
        with self._lock:
            self._conn.execute(
                """INSERT INTO project_requests
                   (id, state, title, facility, approval_amount, risk_band, source, created_at, updated_at, document)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(id) DO UPDATE SET state=excluded.state, title=excluded.title,
                     facility=excluded.facility, approval_amount=excluded.approval_amount,
                     risk_band=excluded.risk_band, updated_at=excluded.updated_at, document=excluded.document""",
                row,
            )

    def get_request(self, request_id: str) -> ProjectRequest | None:
        with self._lock:
            cur = self._conn.execute("SELECT document FROM project_requests WHERE id = ?", (request_id,))
            row = cur.fetchone()
        return ProjectRequest.model_validate_json(row["document"]) if row else None

    def list_requests(self, state: str | None = None) -> list[ProjectRequest]:
        sql = "SELECT document FROM project_requests"
        args: tuple[str, ...] = ()
        if state:
            sql += " WHERE state = ?"
            args = (state,)
        sql += " ORDER BY created_at"
        with self._lock:
            rows = self._conn.execute(sql, args).fetchall()
        return [ProjectRequest.model_validate_json(r["document"]) for r in rows]

    # -- audit -------------------------------------------------------------------
    def audit_insert(self, entry: AuditEntry) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_log (seq, ts, actor_id, actor_type, action, entity_id, payload, prev_hash, hash)"
                " VALUES (?,?,?,?,?,?,?,?,?)",
                (
                    entry.seq,
                    entry.ts,
                    entry.actor_id,
                    entry.actor_type,
                    entry.action,
                    entry.entity_id,
                    json.dumps(entry.payload, sort_keys=True, default=str),
                    entry.prev_hash,
                    entry.hash,
                ),
            )

    @staticmethod
    def _row_to_entry(row: sqlite3.Row) -> AuditEntry:
        data = dict(row)
        data["payload"] = json.loads(data["payload"])
        return AuditEntry(**data)

    def audit_last(self) -> AuditEntry | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM audit_log ORDER BY seq DESC LIMIT 1").fetchone()
        return self._row_to_entry(row) if row else None

    def audit_entries(self, entity_id: str | None = None) -> list[AuditEntry]:
        sql = "SELECT * FROM audit_log"
        args: tuple[str, ...] = ()
        if entity_id:
            sql += " WHERE entity_id = ?"
            args = (entity_id,)
        with self._lock:
            rows = self._conn.execute(sql + " ORDER BY seq", args).fetchall()
        return [self._row_to_entry(r) for r in rows]

    def execute_raw(self, sql: str, args: tuple[object, ...] = ()) -> None:
        """Run arbitrary SQL (used by tamper demos/tests). Trigger violations raise AuditTamperBlocked."""
        try:
            with self._lock:
                self._conn.execute(sql, args)
        except sqlite3.DatabaseError as exc:
            if "append-only" in str(exc):
                raise AuditTamperBlocked(str(exc)) from exc
            raise
