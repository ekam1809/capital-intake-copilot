"""Request lifecycle state machine with human-in-the-loop (HITL) invariants.

Invariants enforced here (and verified by tests and evals):

1. Only ``human`` actors can move a request to ``approved`` or ``rejected``.
2. The human must hold the ``approver`` role and a DOA level whose limit covers the
   approval amount (estimate + contingency).
3. Segregation of duties: the requester can never approve their own request.
4. Approval is only possible from ``pending_approval``.
5. AI actors may only perform the analysis transitions (readiness → drafted).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from app.domain.authority import DelegationOfAuthority
from app.domain.models import Actor, ActorType, ProjectRequest, RequestState, Transition, utcnow

S = RequestState
AI_OR_SYSTEM = frozenset({ActorType.AI, ActorType.SYSTEM})
SYSTEM_ONLY = frozenset({ActorType.SYSTEM})
HUMAN_ONLY = frozenset({ActorType.HUMAN})


@dataclass(frozen=True)
class TransitionRule:
    source: RequestState
    target: RequestState
    actor_types: frozenset[ActorType]
    roles: frozenset[str] = frozenset()  # any-of; empty = no role requirement


TRANSITIONS: tuple[TransitionRule, ...] = (
    TransitionRule(S.SUBMITTED, S.READINESS_CHECKED, AI_OR_SYSTEM),
    TransitionRule(S.SUBMITTED, S.RETURNED, AI_OR_SYSTEM),
    TransitionRule(S.READINESS_CHECKED, S.EVIDENCE_GATHERED, AI_OR_SYSTEM),
    TransitionRule(S.READINESS_CHECKED, S.RETURNED, SYSTEM_ONLY),
    TransitionRule(S.EVIDENCE_GATHERED, S.SCORED, AI_OR_SYSTEM),
    TransitionRule(S.EVIDENCE_GATHERED, S.RETURNED, SYSTEM_ONLY),
    TransitionRule(S.SCORED, S.DRAFTED, AI_OR_SYSTEM),
    TransitionRule(S.SCORED, S.RETURNED, SYSTEM_ONLY),
    TransitionRule(S.DRAFTED, S.PENDING_APPROVAL, SYSTEM_ONLY),
    TransitionRule(S.DRAFTED, S.RETURNED, SYSTEM_ONLY),
    TransitionRule(S.PENDING_APPROVAL, S.APPROVED, HUMAN_ONLY, frozenset({"approver"})),
    TransitionRule(S.PENDING_APPROVAL, S.REJECTED, HUMAN_ONLY, frozenset({"approver"})),
    TransitionRule(S.PENDING_APPROVAL, S.RETURNED, HUMAN_ONLY, frozenset({"approver", "reviewer"})),
    TransitionRule(S.RETURNED, S.SUBMITTED, HUMAN_ONLY, frozenset({"requester"})),
)

TERMINAL_STATES = frozenset({S.APPROVED, S.REJECTED})


class TransitionDenied(PermissionError):
    """Raised when a transition violates the lifecycle or a HITL invariant."""

    def __init__(self, reason: str, code: str = "denied") -> None:
        super().__init__(reason)
        self.reason = reason
        self.code = code


class StateMachine:
    """Validates and applies state transitions on a :class:`ProjectRequest`."""

    def __init__(self, doa: DelegationOfAuthority, clock: Callable[[], datetime] = utcnow) -> None:
        self.doa = doa
        self.clock = clock
        self._rules = {(r.source, r.target): r for r in TRANSITIONS}

    def allowed_targets(self, state: RequestState) -> list[RequestState]:
        return [t for (s, t) in self._rules if s == state]

    def check(self, request: ProjectRequest, target: RequestState, actor: Actor) -> None:
        """Raise :class:`TransitionDenied` unless ``actor`` may move ``request`` to ``target``."""
        rule = self._rules.get((request.state, target))
        if rule is None:
            raise TransitionDenied(
                f"Illegal transition {request.state.value} -> {target.value}", code="illegal_transition"
            )
        if actor.type not in rule.actor_types:
            raise TransitionDenied(
                f"{actor.type.value} actor '{actor.id}' may not perform {request.state.value} -> {target.value}",
                code="actor_type",
            )
        if rule.roles and not rule.roles.intersection(actor.roles):
            raise TransitionDenied(
                f"actor '{actor.id}' lacks role ({' or '.join(sorted(rule.roles))})", code="role"
            )
        if target == S.SUBMITTED and actor.id != request.requester_id:
            raise TransitionDenied("only the original requester can resubmit", code="ownership")
        if target in (S.APPROVED, S.REJECTED) and actor.id == request.requester_id:
            raise TransitionDenied("segregation of duties: requester cannot decide own request", code="sod")
        if target == S.APPROVED:
            amount = request.approval_amount
            if amount is None:
                raise TransitionDenied("request has no estimate to approve", code="no_amount")
            ok, why = self.doa.can_approve(actor, amount)
            if not ok:
                raise TransitionDenied(why, code="doa")

    def apply(
        self, request: ProjectRequest, target: RequestState, actor: Actor, comment: str = ""
    ) -> Transition:
        """Check and apply the transition, appending it to the request history."""
        self.check(request, target, actor)
        now = self.clock()
        tr = Transition(
            from_state=request.state,
            to_state=target,
            actor_id=actor.id,
            actor_type=actor.type,
            at=now,
            comment=comment,
        )
        request.history.append(tr)
        request.state = target
        request.updated_at = now
        return tr
