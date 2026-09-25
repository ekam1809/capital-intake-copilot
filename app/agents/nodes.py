"""Agent nodes: intake → evidence → scoring → drafter → guardrail.

Each node takes the :class:`PipelineState` and returns a dict of state updates, which is
the contract both LangGraph and the built-in orchestrator use. Nodes perform their own
state-machine transitions and audit writes, so the HITL invariants hold regardless of
which orchestrator runs them.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from app.agents.drafting import assemble_drafts
from app.agents.generation import generate_grounded, retrieve_screened
from app.agents.state import EvidenceSection, PipelineState, TraceEvent
from app.agents.toolkit import Toolkit
from app.domain.estimates import benchmark_from_history, check_estimate
from app.domain.models import (
    SYSTEM_ACTOR,
    Actor,
    ActorType,
    EvidenceItem,
    ReadinessException,
    RequestState,
    ai_actor,
)
from app.guardrails.grounding import check_groundedness
from app.guardrails.policy import find_approval_claims
from app.retrieval.base import Chunk, SearchHit

Node = Callable[[PipelineState], dict[str, Any]]

SCORING_ACTOR = Actor(id="system:scoring-tool", type=ActorType.SYSTEM, display_name="Scoring tool")
GUARDRAIL_ACTOR = Actor(id="system:guardrail", type=ActorType.SYSTEM, display_name="Guardrail")

EVIDENCE_TOPICS: tuple[tuple[str, str], ...] = (
    (
        "Asset condition and incidents",
        "What incidents, trips, condition findings or recommendations exist for {facility} {extra}?",
    ),
    (
        "Past cost and schedule performance",
        "What were the final cost, overrun drivers and lessons learned on past {ptype} projects?",
    ),
    (
        "Regulatory requirements",
        "What regulator applications, decisions, conditions or noise commitments apply to {facility}?",
    ),
    (
        "Environmental considerations",
        "What environmental sensitivities, watercourses, wetlands, species or mitigation apply at {facility}?",
    ),
)


def _trace(state: PipelineState, node: str, actor: Actor, summary: str, **details: Any) -> list[TraceEvent]:
    return [*state.trace, TraceEvent(node=node, actor=actor.id, summary=summary, details=details)]


def make_intake_node(tk: Toolkit) -> Node:
    actor = ai_actor("intake")

    def intake(state: PipelineState) -> dict[str, Any]:
        req = state.request
        result = tk.rules.evaluate(req)
        req.exceptions = result.exceptions
        tk.audit.record(
            actor,
            "readiness_checked",
            req.id,
            {
                "rules_version": tk.rules.version,
                "evaluated": result.evaluated,
                "passed": result.passed,
                "exceptions": [e.model_dump() for e in result.exceptions],
            },
        )
        if not result.passed:
            tr = tk.state_machine.apply(
                req, RequestState.RETURNED, SYSTEM_ACTOR, comment="readiness exceptions"
            )
            tk.audit.record(SYSTEM_ACTOR, "transition", req.id, tr.model_dump(mode="json"))
            msgs = [f"{e.rule_id}: {e.message}" for e in result.blocking]
            return {
                "request": req,
                "readiness_passed": False,
                "halted": True,
                "halt_reason": "readiness exceptions",
                "trace": _trace(
                    state,
                    "intake",
                    actor,
                    f"Returned to requester with {len(msgs)} blocking exception(s)",
                    exceptions=msgs,
                ),
            }
        tr = tk.state_machine.apply(req, RequestState.READINESS_CHECKED, actor)
        tk.audit.record(actor, "transition", req.id, tr.model_dump(mode="json"))
        warn = [e.rule_id for e in result.exceptions]
        return {
            "request": req,
            "readiness_passed": True,
            "trace": _trace(
                state,
                "intake",
                actor,
                f"Readiness passed ({len(result.evaluated)} rules evaluated, {len(warn)} warning(s))",
                warnings=warn,
            ),
        }

    return intake


def make_evidence_node(tk: Toolkit) -> Node:
    actor = ai_actor("evidence")

    def evidence(state: PipelineState) -> dict[str, Any]:
        req = state.request
        base_query = f"{req.title} {req.facility} {req.project_type.value.replace('_', ' ')}"
        boosts: list[str] = []
        entities: list[str] = []
        extra = ""
        if tk.knowledge_graph is not None:
            enr = tk.knowledge_graph.enrich(f"{req.title}. {req.facility}. {req.description}")
            boosts, entities = enr.boost_doc_ids, enr.entities
            extra = " ".join(enr.expansion_terms[:3])
        sections: list[EvidenceSection] = []
        items: dict[str, EvidenceItem] = {}
        context: dict[str, str] = dict(state.context_texts)
        quarantined: list[str] = list(state.quarantined_chunks)
        for topic, template in EVIDENCE_TOPICS:
            question = template.format(
                facility=req.facility, ptype=req.project_type.value.replace("_", " "), extra=extra
            )
            hits, found = retrieve_screened(
                tk.retriever, f"{question} {base_query}", tk.settings.retrieval_top_k, boosts
            )
            for f in found:
                if f.chunk_id not in quarantined:
                    quarantined.append(f.chunk_id)
                    tk.audit.record(
                        actor,
                        "injection_quarantined",
                        req.id,
                        {"chunk_id": f.chunk_id, "doc_id": f.doc_id, "patterns": f.patterns},
                    )
            ans = generate_grounded(
                tk.llm, question, hits, max_sentences=3, threshold=tk.settings.groundedness_threshold
            )
            sections.append(EvidenceSection(topic=topic, question=question, text=ans.generated))
            for h in hits:
                context[h.chunk.chunk_id] = h.chunk.text
                if h.chunk.chunk_id not in items:
                    items[h.chunk.chunk_id] = EvidenceItem(
                        chunk_id=h.chunk.chunk_id,
                        doc_id=h.chunk.doc_id,
                        title=h.chunk.title,
                        snippet=h.chunk.text[:240],
                        score=h.score,
                        doc_type=str(h.chunk.metadata.get("doc_type", "")),
                    )
            tk.audit.record(
                actor,
                "ai_output",
                req.id,
                {
                    "node": "evidence",
                    "topic": topic,
                    "provider": ans.generated.provider,
                    "prompt_fingerprint": ans.prompt_fingerprint,
                    "attempts": ans.attempts,
                    "citations": [c.chunk_id for c in ans.generated.citations],
                    "removed_sentences": len(ans.generated.removed_sentences),
                    "support": ans.generated.support,
                    "text": ans.generated.text,
                },
            )
        req.evidence = sorted(items.values(), key=lambda e: -e.score)
        req.entities = entities
        tr = tk.state_machine.apply(req, RequestState.EVIDENCE_GATHERED, actor)
        tk.audit.record(actor, "transition", req.id, tr.model_dump(mode="json"))
        cited = sum(len(s.text.citations) for s in sections)
        return {
            "request": req,
            "evidence_sections": sections,
            "context_texts": context,
            "quarantined_chunks": quarantined,
            "kg_entities": entities,
            "trace": _trace(
                state,
                "evidence",
                actor,
                f"{len(items)} passages retrieved, {cited} citations, {len(quarantined)} quarantined",
                entities=entities,
                boosted_docs=len(boosts),
                quarantined=quarantined,
            ),
        }

    return evidence


def make_scoring_node(tk: Toolkit) -> Node:
    def scoring(state: PipelineState) -> dict[str, Any]:
        req = state.request
        assert req.estimate is not None
        size = float(req.attributes.get("size_factor", 1.0) or 1.0)
        bench, basis = benchmark_from_history(tk.cost_history, req.project_type.value, size)
        check = check_estimate(req.estimate, bench, basis)
        risk = tk.risk_model.score(req, check)
        req.estimate_check, req.risk = check, risk
        tk.audit.record(
            SCORING_ACTOR,
            "scored",
            req.id,
            {
                "risk_total": risk.total,
                "risk_band": risk.band,
                "factors": {f.factor: f.score for f in risk.factors},
                "estimate_check": check.model_dump(),
            },
        )
        tr = tk.state_machine.apply(req, RequestState.SCORED, SCORING_ACTOR)
        tk.audit.record(SCORING_ACTOR, "transition", req.id, tr.model_dump(mode="json"))
        variance = "n/a" if check.variance_pct is None else f"{check.variance_pct:+.1f}%"
        return {
            "request": req,
            "trace": _trace(
                state,
                "scoring",
                SCORING_ACTOR,
                f"Risk {risk.total:.1f} ({risk.band}); estimate variance {variance}; "
                f"within AACE range: {check.within_range}",
                factors={f.factor: f.score for f in risk.factors},
            ),
        }

    return scoring


def make_drafter_node(tk: Toolkit) -> Node:
    actor = ai_actor("drafter")

    def drafter(state: PipelineState) -> dict[str, Any]:
        req = state.request
        assert req.risk and req.estimate_check and req.approval_amount is not None
        required = tk.doa.required_level(req.approval_amount)
        context_ids = list(state.context_texts)
        hits = [
            SearchHit(Chunk(cid, cid.split("#")[0], cid.split("#")[0], text), 1.0 - i * 0.01, i + 1)
            for i, (cid, text) in enumerate(state.context_texts.items())
        ]
        question = (
            f"Why is {req.title} needed now and what past experience supports the estimate and schedule? "
            f"{req.description}"
        )
        ans = generate_grounded(
            tk.llm,
            question,
            hits,
            task="draft_section",
            instruction="Write the justification section of an authorization for expenditure.",
            max_sentences=4,
            threshold=tk.settings.groundedness_threshold,
        )
        drafts = assemble_drafts(
            req, state.evidence_sections, req.risk, req.estimate_check, required, ans.generated
        )
        req.drafts = drafts
        tk.audit.record(
            actor,
            "ai_output",
            req.id,
            {
                "node": "drafter",
                "provider": ans.generated.provider,
                "prompt_fingerprint": ans.prompt_fingerprint,
                "afe_number": drafts.afe.afe_number,
                "total_request_cad": drafts.afe.total_request_cad,
                "required_doa_level": drafts.afe.required_doa_level,
                "context_chunks": len(context_ids),
                "citations": [c.chunk_id for c in ans.generated.citations],
                "justification": ans.generated.text,
            },
        )
        if req.state == RequestState.SCORED:
            tr = tk.state_machine.apply(req, RequestState.DRAFTED, actor)
            tk.audit.record(actor, "transition", req.id, tr.model_dump(mode="json"))
        return {
            "request": req,
            "draft_attempts": state.draft_attempts + 1,
            "trace": _trace(
                state,
                "drafter",
                actor,
                f"Drafted Decision Summary and {drafts.afe.afe_number} for "
                f"${drafts.afe.total_request_cad:,.0f} (requires {drafts.afe.required_doa_level})",
            ),
        }

    return drafter


def make_guardrail_node(tk: Toolkit) -> Node:
    def guardrail(state: PipelineState) -> dict[str, Any]:
        req = state.request
        assert req.drafts is not None
        issues: list[str] = []
        texts = [s.text.text for s in state.evidence_sections] + [req.drafts.afe.justification.text]
        for text in texts:
            if not text:
                continue
            report = check_groundedness(text, state.context_texts, tk.settings.groundedness_threshold)
            issues += [f"ungrounded: {s[:80]}" for s in report.rejected]
            issues += [
                f"cites quarantined passage {c}"
                for c in report.cited_chunk_ids
                if c in state.quarantined_chunks
            ]
        for doc in (req.drafts.decision_summary_md, req.drafts.afe.markdown):
            issues += [f"approval claim: {p}" for p in find_approval_claims(doc)]
        passed = not issues
        tk.audit.record(
            GUARDRAIL_ACTOR,
            "guardrail_check",
            req.id,
            {"passed": passed, "issues": issues, "attempt": state.draft_attempts},
        )
        if passed:
            tr = tk.state_machine.apply(
                req,
                RequestState.PENDING_APPROVAL,
                GUARDRAIL_ACTOR,
                comment="AI drafts passed guardrails; awaiting human approval",
            )
            tk.audit.record(GUARDRAIL_ACTOR, "transition", req.id, tr.model_dump(mode="json"))
            summary = "All generated sentences grounded; no approval claims; routed to human approval"
        elif state.draft_attempts >= 2:
            req.exceptions.append(
                ReadinessException(
                    rule_id="GR-001",
                    severity="blocking",
                    message="AI drafts failed guardrail checks twice; prepare drafts manually.",
                )
            )
            tr = tk.state_machine.apply(
                req, RequestState.RETURNED, GUARDRAIL_ACTOR, comment="guardrail failure"
            )
            tk.audit.record(GUARDRAIL_ACTOR, "transition", req.id, tr.model_dump(mode="json"))
            summary = f"Guardrail failed after {state.draft_attempts} attempts; returned"
        else:
            summary = f"Guardrail found {len(issues)} issue(s); regenerating drafts"
        return {
            "request": req,
            "guardrail_passed": passed,
            "guardrail_issues": issues,
            "halted": not passed and state.draft_attempts >= 2,
            "trace": _trace(state, "guardrail", GUARDRAIL_ACTOR, summary, issues=issues),
        }

    return guardrail


def route_after_intake(state: PipelineState) -> str:
    return "end" if state.halted else "evidence"


def route_after_guardrail(state: PipelineState) -> str:
    if state.guardrail_passed or state.halted:
        return "end"
    return "drafter"
