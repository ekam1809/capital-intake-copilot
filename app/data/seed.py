"""Seed a portfolio of historical requests by driving them through the real workflow.

A simulated clock spaces events out over months so cycle-time metrics are meaningful.
Every action still goes through the state machine, guardrails and audit log.
"""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.domain.models import RequestCreate, RequestState
from app.domain.state_machine import TransitionDenied
from app.services.workflow import WorkflowService

APPROVER_BY_LEVEL = {"L1": "u.manager", "L2": "u.director", "L3": "u.vp", "L4": "u.evp"}


class SimClock:
    """Monotonic simulated clock."""

    def __init__(self, start: datetime) -> None:
        self.now = start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs: float) -> None:
        self.now += timedelta(**kwargs)


def seed_portfolio(
    svc: WorkflowService, projects_path: Path, start: datetime = datetime(2026, 3, 2, 15, 0, tzinfo=UTC)
) -> dict[str, int]:
    """Load seed projects and play each one through to its scripted outcome."""
    projects = json.loads(projects_path.read_text(encoding="utf-8"))
    clock = SimClock(start)
    original = (svc.sm.clock, svc.audit.clock)
    svc.sm.clock = clock
    svc.audit.clock = clock
    outcomes: dict[str, int] = {}
    try:
        for p in sorted(projects, key=lambda x: x["_day_offset"]):
            clock.now = start + timedelta(days=p["_day_offset"])
            payload = RequestCreate.model_validate({k: v for k, v in p.items() if not k.startswith("_")})
            req = svc.submit(payload, svc.resolve_user(p["_requester"]))
            clock.advance(hours=2)
            req = svc.process(req.id).request
            outcome = p["_outcome"]
            if req.state == RequestState.PENDING_APPROVAL and outcome in ("approved", "rejected", "returned"):
                clock.advance(days=3 + p["_day_offset"] % 7, hours=5)
                level = svc.tk.doa.required_level(req.approval_amount or 0).level
                approver = svc.resolve_user(APPROVER_BY_LEVEL.get(level, "u.evp"))
                decision = {"approved": "approve", "rejected": "reject", "returned": "return"}[outcome]
                comment = {
                    "approve": "Approved per DOA.",
                    "reject": "Not aligned with capital plan.",
                    "return": "Please add a firm vendor quote.",
                }[decision]
                with contextlib.suppress(TransitionDenied):
                    req = svc.decide(req.id, approver, decision, comment)  # type: ignore[arg-type]
            outcomes[req.state.value] = outcomes.get(req.state.value, 0) + 1
    finally:
        svc.sm.clock, svc.audit.clock = original
    return outcomes
