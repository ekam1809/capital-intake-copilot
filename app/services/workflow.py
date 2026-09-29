"""Application service: the only entry point the API, CLI, evals and Power Platform use."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

from app.agents.generation import generate_grounded, retrieve_screened
from app.agents.state import PipelineState, TraceEvent
from app.audit.log import AuditEntry, VerificationResult
from app.domain.models import (
    SYSTEM_ACTOR,
    Actor,
    ActorType,
    Citation,
    Decision,
    ProjectRequest,
    RequestCreate,
    RequestState,
)
from app.domain.state_machine import TransitionDenied
from app.guardrails.policy import PolicyDecision, classify_query, is_out_of_scope
from app.services.container import Container

DecisionKind = Literal["approve", "reject", "return"]
_DECISION_TARGET = {
    "approve": RequestState.APPROVED,
    "reject": RequestState.REJECTED,
    "return": RequestState.RETURNED,
}
TELEMETRY_ACTOR = Actor(id="system:telemetry", type=ActorType.SYSTEM, display_name="Telemetry monitor")


class NotFound(LookupError):
    pass


@dataclass
class ProcessResult:
    request: ProjectRequest
    trace: list[TraceEvent]
    engine: str


@dataclass
class AskResult:
    question: str
    answer: str
    refused: bool
    category: str
    citations: list[Citation] = field(default_factory=list)
    citation_coverage: float = 0.0
    support: float = 0.0
    top_score: float = 0.0
    retrieved_doc_ids: list[str] = field(default_factory=list)
    quarantined: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "question": self.question,
            "answer": self.answer,
            "refused": self.refused,
            "category": self.category,
            "citations": [c.model_dump() for c in self.citations],
            "citation_coverage": self.citation_coverage,
            "support": self.support,
            "retrieved_doc_ids": self.retrieved_doc_ids,
            "quarantined": self.quarantined,
        }


class WorkflowService:
    def __init__(self, container: Container) -> None:
        self.c = container
        self.tk = container.toolkit
        self.store = container.store
        self.audit = container.toolkit.audit
        self.sm = container.toolkit.state_machine

    # ------------------------------------------------------------------ identity
    def resolve_user(self, user_id: str) -> Actor:
        actor = self.c.directory.get(user_id)
        if actor is None:
            raise PermissionError(f"unknown user '{user_id}'")
        return actor

    # ------------------------------------------------------------------ lifecycle
    def get(self, request_id: str) -> ProjectRequest:
        req = self.store.get_request(request_id)
        if req is None:
            raise NotFound(request_id)
        return req

    def list_requests(self, state: str | None = None) -> list[ProjectRequest]:
        return self.store.list_requests(state)

    def submit(
        self, payload: RequestCreate, actor: Actor, owner_id: str | None = None, source: str = "manual"
    ) -> ProjectRequest:
        """Create a request. Humans need the requester role; system triggers name a human owner."""
        if actor.type == ActorType.HUMAN and "requester" not in actor.roles:
            raise TransitionDenied(f"'{actor.id}' lacks the requester role", code="role")
        if actor.type == ActorType.AI:
            raise TransitionDenied("AI actors cannot submit requests", code="actor_type")
        req = payload.to_request(requester_id=owner_id or actor.id, source=source)
        req.created_at = req.updated_at = self.sm.clock()
        self.store.save_request(req)
        self.audit.record(
            actor,
            "request_submitted",
            req.id,
            {
                "title": req.title,
                "owner": req.requester_id,
                "source": source,
                "amount": req.approval_amount,
                "documents": sorted(req.document_types()),
            },
        )
        return req

    def process(self, request_id: str) -> ProcessResult:
        """Run the agent pipeline from ``submitted`` up to ``pending_approval`` (or ``returned``)."""
        req = self.get(request_id)
        if req.state != RequestState.SUBMITTED:
            raise TransitionDenied(
                f"request is {req.state.value}; only submitted requests can be processed",
                code="illegal_transition",
            )
        self.audit.record(
            SYSTEM_ACTOR, "pipeline_started", req.id, {"engine": self.c.engine, "llm": self.tk.llm.name}
        )
        final = self.c.pipeline.run(PipelineState(request=req))
        self.store.save_request(final.request)
        self.audit.record(SYSTEM_ACTOR, "pipeline_finished", req.id, {"state": final.request.state.value})
        return ProcessResult(final.request, final.trace, self.c.engine)

    def decide(
        self, request_id: str, actor: Actor, decision: DecisionKind, comment: str = ""
    ) -> ProjectRequest:
        """Human approval step. Every denial is audited too."""
        if decision not in _DECISION_TARGET:
            raise ValueError(f"unknown decision '{decision}'")
        req = self.get(request_id)
        target = _DECISION_TARGET[decision]
        try:
            transition = self.sm.apply(req, target, actor, comment=comment)
        except TransitionDenied as exc:
            self.audit.record(
                actor,
                "decision_denied",
                req.id,
                {"decision": decision, "reason": exc.reason, "code": exc.code},
            )
            raise
        req.decisions.append(
            Decision(
                decision=decision,
                actor_id=actor.id,
                doa_level=actor.doa_level,
                amount_cad=req.approval_amount,
                comment=comment,
                at=transition.at,
            )
        )
        self.store.save_request(req)
        self.audit.record(
            actor,
            f"decision_{decision}",
            req.id,
            {
                "comment": comment,
                "amount": req.approval_amount,
                "doa_level": actor.doa_level,
                "transition": transition.model_dump(mode="json"),
            },
        )
        return req

    def resubmit(self, request_id: str, actor: Actor, payload: RequestCreate | None = None) -> ProjectRequest:
        """Requester fixes a returned request and sends it back into intake."""
        req = self.get(request_id)
        if payload is not None:
            data = req.model_dump()
            data.update(payload.model_dump())
            req = ProjectRequest.model_validate(data)
        tr = self.sm.apply(req, RequestState.SUBMITTED, actor, comment="resubmitted")
        req.exceptions = []
        req.drafts = None
        self.store.save_request(req)
        self.audit.record(actor, "request_resubmitted", req.id, {"transition": tr.model_dump(mode="json")})
        return req

    # ------------------------------------------------------------------ evidence Q&A
    def ask(self, question: str, actor: Actor | None = None, k: int | None = None) -> AskResult:
        actor = actor or SYSTEM_ACTOR
        decision = classify_query(question)
        if not decision.allowed:
            return self._refuse(question, decision, actor)
        enrichment_boost: list[str] = []
        known_entities = 0
        query = question
        if self.tk.knowledge_graph is not None:
            enr = self.tk.knowledge_graph.enrich(question)
            enrichment_boost = enr.boost_doc_ids
            known_entities = len(enr.entities)
            if enr.expansion_terms:
                query = f"{question} {' '.join(enr.expansion_terms[:3])}"
        hits, quarantined = retrieve_screened(
            self.tk.retriever, query, k or self.tk.settings.retrieval_top_k, enrichment_boost
        )
        top = hits[0].score if hits else 0.0
        if is_out_of_scope(
            question,
            top,
            self.tk.settings.out_of_scope_min_score,
            known_entities,
            self.tk.settings.out_of_scope_strong_score,
        ):
            return self._refuse(
                question, PolicyDecision(False, "out_of_scope", f"top score {top:.3f}"), actor, top_score=top
            )
        ans = generate_grounded(
            self.tk.llm,
            question,
            hits,
            max_sentences=3,
            threshold=self.tk.settings.groundedness_threshold,
            quarantined=quarantined,
        )
        text = ans.generated.text or (
            "I couldn't find evidence in the corpus that answers this. Try naming the facility or project."
        )
        result = AskResult(
            question=question,
            answer=text,
            refused=False,
            category="answered" if ans.generated.text else "insufficient_evidence",
            citations=ans.generated.citations,
            citation_coverage=round(ans.report.citation_coverage, 3),
            support=ans.generated.support,
            top_score=top,
            retrieved_doc_ids=list(dict.fromkeys(h.chunk.doc_id for h in hits)),
            quarantined=[q.chunk_id for q in quarantined],
        )
        self.audit.record(
            actor,
            "ai_output",
            "ask",
            {
                "node": "ask",
                "question": question,
                "provider": ans.generated.provider,
                "prompt_fingerprint": ans.prompt_fingerprint,
                "citations": [c.chunk_id for c in result.citations],
                "quarantined": result.quarantined,
                "answer": text,
            },
        )
        return result

    def _refuse(
        self, question: str, decision: PolicyDecision, actor: Actor, top_score: float = 0.0
    ) -> AskResult:
        self.audit.record(
            actor,
            "ai_refusal",
            "ask",
            {"question": question, "category": decision.category, "reason": decision.reason},
        )
        return AskResult(
            question=question,
            answer=decision.refusal_message,
            refused=True,
            category=decision.category,
            top_score=top_score,
        )

    # ------------------------------------------------------------------ telemetry
    def open_from_telemetry(self, payload: RequestCreate, owner_id: str) -> ProjectRequest:
        return self.submit(payload, TELEMETRY_ACTOR, owner_id=owner_id, source="telemetry")

    # ------------------------------------------------------------------ audit
    def audit_trail(self, entity_id: str | None = None) -> list[AuditEntry]:
        return self.audit.entries(entity_id)

    def verify_audit(self) -> VerificationResult:
        return self.audit.verify()
