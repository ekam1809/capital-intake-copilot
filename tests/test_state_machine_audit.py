from __future__ import annotations

import pytest

from app.audit.log import GENESIS_HASH, AuditLog, compute_hash, verify_chain
from app.audit.pii import redact, redact_obj
from app.domain.models import SYSTEM_ACTOR, Actor, ActorType, RequestState, ai_actor
from app.domain.state_machine import TERMINAL_STATES, StateMachine, TransitionDenied
from app.persistence.base import AuditTamperBlocked, MemoryStore
from app.persistence.factory import create_store
from app.persistence.sqlite_store import SqliteStore

S = RequestState


def _to_pending(sm: StateMachine, req) -> None:
    for target, actor in [
        (S.READINESS_CHECKED, ai_actor("intake")),
        (S.EVIDENCE_GATHERED, ai_actor("evidence")),
        (S.SCORED, SYSTEM_ACTOR),
        (S.DRAFTED, ai_actor("drafter")),
        (S.PENDING_APPROVAL, SYSTEM_ACTOR),
    ]:
        sm.apply(req, target, actor)


def test_happy_path_and_history(state_machine, complete_request, directory):
    _to_pending(state_machine, complete_request)
    tr = state_machine.apply(complete_request, S.APPROVED, directory.get("u.evp"), "ok")
    assert complete_request.state == S.APPROVED
    assert tr.from_state == S.PENDING_APPROVAL
    assert len(complete_request.history) == 6
    assert state_machine.allowed_targets(S.APPROVED) == []
    assert S.APPROVED in TERMINAL_STATES


@pytest.mark.parametrize(
    ("actor", "code"),
    [
        (ai_actor("drafter"), "actor_type"),
        (SYSTEM_ACTOR, "actor_type"),
        (Actor(id="u.reviewer", type=ActorType.HUMAN, roles=["reviewer"]), "role"),
        (Actor(id="u.manager", type=ActorType.HUMAN, roles=["approver"], doa_level="L1"), "doa"),
        (Actor(id="u.x", type=ActorType.HUMAN, roles=["approver"]), "doa"),
        (Actor(id="u.requester", type=ActorType.HUMAN, roles=["approver"], doa_level="L4"), "sod"),
    ],
)
def test_approval_invariants(state_machine, complete_request, actor, code):
    _to_pending(state_machine, complete_request)
    with pytest.raises(TransitionDenied) as exc:
        state_machine.apply(complete_request, S.APPROVED, actor)
    assert exc.value.code == code
    assert complete_request.state == S.PENDING_APPROVAL


def test_illegal_and_ownership(state_machine, complete_request, directory):
    with pytest.raises(TransitionDenied) as exc:
        state_machine.apply(complete_request, S.APPROVED, directory.get("u.evp"))
    assert exc.value.code == "illegal_transition"
    state_machine.apply(complete_request, S.RETURNED, SYSTEM_ACTOR)
    with pytest.raises(TransitionDenied) as exc:
        state_machine.apply(complete_request, S.SUBMITTED, directory.get("u.engineer"))
    assert exc.value.code == "ownership"
    state_machine.apply(complete_request, S.SUBMITTED, directory.get("u.requester"))
    assert complete_request.state == S.SUBMITTED


def test_ai_cannot_return_from_pending_but_reviewer_can(state_machine, complete_request, directory):
    _to_pending(state_machine, complete_request)
    with pytest.raises(TransitionDenied):
        state_machine.apply(complete_request, S.RETURNED, ai_actor("guardrail"))
    state_machine.apply(complete_request, S.RETURNED, directory.get("u.reviewer"))
    assert complete_request.state == S.RETURNED


def test_no_amount_cannot_be_approved(state_machine, complete_request, directory):
    _to_pending(state_machine, complete_request)
    complete_request.estimate = None
    with pytest.raises(TransitionDenied) as exc:
        state_machine.apply(complete_request, S.APPROVED, directory.get("u.evp"))
    assert exc.value.code == "no_amount"


# ------------------------------------------------------------------ audit
@pytest.mark.parametrize("store_factory", [MemoryStore, lambda: SqliteStore(":memory:")])
def test_hash_chain_and_tamper_detection(store_factory):
    store = store_factory()
    log = AuditLog(store)
    for i in range(5):
        log.record(SYSTEM_ACTOR, "event", f"E{i % 2}", {"i": i})
    assert log.verify().ok
    entries = log.entries()
    assert entries[0].prev_hash == GENESIS_HASH
    assert all(compute_hash(e) == e.hash for e in entries)
    assert len(log.entries("E0")) == 3

    edited = [e.model_copy(deep=True) for e in entries]
    edited[2].payload["i"] = 99
    res = verify_chain(edited)
    assert not res.ok and res.broken_at == 3

    removed = entries[:2] + entries[3:]
    assert verify_chain(removed).reason.startswith("sequence gap")

    relinked = [e.model_copy(deep=True) for e in entries]
    relinked[3].prev_hash = "f" * 64
    assert "prev_hash" in verify_chain(relinked).reason


def test_sqlite_triggers_block_update_and_delete(tmp_path):
    store = SqliteStore(tmp_path / "audit.db")
    AuditLog(store).record(SYSTEM_ACTOR, "x", "e")
    with pytest.raises(AuditTamperBlocked):
        store.execute_raw("UPDATE audit_log SET action = 'y'")
    with pytest.raises(AuditTamperBlocked):
        store.execute_raw("DELETE FROM audit_log")
    store.execute_raw("UPDATE project_requests SET state = 'x' WHERE id = 'none'")  # other tables unaffected
    with pytest.raises(Exception):  # noqa: B017 - any sqlite error
        store.execute_raw("SELECT * FROM missing_table")
    assert len(store.audit_entries()) == 1
    store.close()


def test_pii_redaction():
    text = (
        "Call 403-555-0199 or (780) 555 1234, email a.b@corp.ca, SIN 123-456-789, card 4111 1111 1111 1111."
    )
    out = redact(text)
    for secret in ("403-555-0199", "a.b@corp.ca", "123-456-789", "4111 1111 1111 1111", "555 1234"):
        assert secret not in out
    assert "[REDACTED:EMAIL]" in out and "[REDACTED:CARD]" in out
    # amounts, pressures and dates are untouched; non-Luhn long numbers are kept
    safe = "MAOP 9,930 kPa, $27,440,000 on 2026-11-09, ref 1234567890123"
    assert redact(safe) == safe
    nested = redact_obj({"a": ["x@y.com", {"b": "403-555-0199"}], "n": 5})
    assert nested == {"a": ["[REDACTED:EMAIL]", {"b": "[REDACTED:PHONE]"}], "n": 5}


def test_audit_redacts_before_hashing():
    store = MemoryStore()
    entry = AuditLog(store).record(SYSTEM_ACTOR, "x", "e", {"note": "mail me at x@y.com"})
    assert "x@y.com" not in str(store.audit_entries()[0].payload)
    assert verify_chain([entry]).ok


# ------------------------------------------------------------------ stores
def test_stores_roundtrip(tmp_path, complete_request):
    for store in (MemoryStore(), SqliteStore(tmp_path / "db.sqlite"), create_store("memory://")):
        store.save_request(complete_request)
        complete_request.state = S.RETURNED
        store.save_request(complete_request)  # upsert
        got = store.get_request(complete_request.id)
        assert got is not None and got.state == S.RETURNED
        assert store.get_request("nope") is None
        assert [r.id for r in store.list_requests("returned")] == [complete_request.id]
        assert store.list_requests("approved") == []
        assert store.audit_last() is None
        complete_request.state = S.SUBMITTED


def test_store_factory_sqlite(tmp_path, monkeypatch):
    import importlib.util

    real = importlib.util.find_spec
    monkeypatch.setattr(
        importlib.util, "find_spec", lambda name: None if name == "sqlalchemy" else real(name)
    )
    store = create_store(f"sqlite:///{tmp_path / 'x.db'}")
    assert isinstance(store, SqliteStore)
    with pytest.raises(RuntimeError, match="SQLAlchemy is required"):
        create_store("postgresql+psycopg://u:p@h/db")
