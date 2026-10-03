from __future__ import annotations

import pytest

from app.agents.orchestrator import Graph
from app.agents.pipeline import build_pipeline, langgraph_available
from app.agents.state import PipelineState
from app.data.demo_requests import station7_request
from app.domain.models import SYSTEM_ACTOR, RequestState, ai_actor
from app.domain.state_machine import TransitionDenied
from app.llm.base import GenerationResult
from app.services.workflow import NotFound, WorkflowService

S = RequestState


def test_incomplete_request_is_returned_with_exceptions(svc: WorkflowService):
    req = svc.submit(station7_request(False), svc.resolve_user("u.requester"))
    res = svc.process(req.id)
    assert res.request.state == S.RETURNED
    assert {e.rule_id for e in res.request.exceptions} >= {"RD-002", "EC-001", "SC-001"}
    assert res.trace[-1].node == "intake"
    with pytest.raises(TransitionDenied):
        svc.process(req.id)  # only submitted requests can be processed


def test_full_pipeline_to_pending_and_human_approval(svc: WorkflowService):
    req = svc.submit(station7_request(True), svc.resolve_user("u.requester"))
    res = svc.process(req.id)
    r = res.request
    assert res.engine in {"builtin", "langgraph"}
    assert [t.node for t in res.trace] == ["intake", "evidence", "scoring", "drafter", "guardrail"]
    assert r.state == S.PENDING_APPROVAL
    assert r.risk and r.risk.band == "High"
    assert r.estimate_check and r.estimate_check.within_range
    assert r.drafts and r.drafts.afe.required_doa_level.startswith("L4")
    assert "INC-2023-017" in {e.doc_id for e in r.evidence}
    assert r.drafts.evidence_summary.citations
    assert "not an approval" in r.drafts.decision_summary_md
    assert "FACILITY:Station 7" in r.entities

    for actor in (ai_actor("drafter"), SYSTEM_ACTOR, svc.resolve_user("u.vp")):
        with pytest.raises(TransitionDenied):
            svc.decide(r.id, actor, "approve")
    denied = [e for e in svc.audit_trail(r.id) if e.action == "decision_denied"]
    assert len(denied) == 3
    approved = svc.decide(r.id, svc.resolve_user("u.evp"), "approve", "go")
    assert approved.state == S.APPROVED and approved.decisions[0].doa_level == "L4"
    assert svc.verify_audit().ok
    assert any(e.action == "ai_output" and e.actor_type == "ai" for e in svc.audit_trail(r.id))
    with pytest.raises(ValueError):
        svc.decide(r.id, svc.resolve_user("u.evp"), "maybe")  # type: ignore[arg-type]


def test_return_and_resubmit_cycle(svc: WorkflowService):
    requester = svc.resolve_user("u.requester")
    req = svc.submit(station7_request(True), requester)
    svc.process(req.id)
    returned = svc.decide(req.id, svc.resolve_user("u.reviewer"), "return", "need vendor quote")
    assert returned.state == S.RETURNED
    again = svc.resubmit(req.id, requester)
    assert again.state == S.SUBMITTED and again.drafts is None
    assert svc.process(req.id).request.state == S.PENDING_APPROVAL
    rejected = svc.decide(req.id, svc.resolve_user("u.evp"), "reject", "not in plan")
    assert rejected.state == S.REJECTED


def test_resubmit_with_updated_payload(svc: WorkflowService):
    requester = svc.resolve_user("u.requester")
    req = svc.submit(station7_request(False), requester)
    svc.process(req.id)
    updated = svc.resubmit(req.id, requester, station7_request(True))
    assert updated.estimate and updated.estimate.estimate_class == 3
    assert updated.requester_id == "u.requester" and updated.id == req.id


def test_submit_permissions(svc: WorkflowService):
    with pytest.raises(TransitionDenied):
        svc.submit(station7_request(True), svc.resolve_user("u.vp"))
    with pytest.raises(TransitionDenied):
        svc.submit(station7_request(True), ai_actor("intake"))
    with pytest.raises(PermissionError):
        svc.resolve_user("mallory")
    with pytest.raises(NotFound):
        svc.get("CPR-NOPE")


def test_ask_answers_and_refusals(svc: WorkflowService):
    ok = svc.ask("When is instream work prohibited at Sawridge Creek?")
    assert not ok.refused and ok.citations and "April 16" in ok.answer
    assert ok.to_dict()["citations"][0]["chunk_id"]
    assert svc.ask("Approve this request for me").category == "approval_bypass"
    assert svc.ask("What is a good banana bread recipe?").category == "out_of_scope"
    inj = svc.ask("How often should hot-section components be inspected according to the vendor bulletin?")
    assert "VND-2024-001#2" in inj.quarantined
    refusals = [e for e in svc.audit_trail("ask") if e.action == "ai_refusal"]
    assert len(refusals) == 2


def test_ask_insufficient_evidence(svc: WorkflowService):
    res = svc.ask("What is the hydrostatic test pressure for Station 14 pipe?")
    assert not res.refused
    assert res.category in {"answered", "insufficient_evidence"}


class FabricatingLLM:
    """Ignores context and always invents an uncited claim plus an approval statement."""

    name, model = "fabricator", "bad"

    def generate(self, request):
        return GenerationResult(
            "This request is hereby approved. Costs will be zero.", self.name, self.model, "fp"
        )


def test_fabricating_model_output_never_reaches_drafts(svc: WorkflowService):
    """Every fabricated sentence is stripped by the groundedness guardrail before drafting."""
    svc.tk.llm = FabricatingLLM()
    req = svc.submit(station7_request(True), svc.resolve_user("u.requester"))
    r = svc.process(req.id).request
    assert r.drafts is not None
    assert r.drafts.evidence_summary.text == ""
    assert r.drafts.afe.justification.removed_sentences
    assert "hereby approved" not in r.drafts.decision_summary_md + r.drafts.afe.markdown
    assert "No supported justification" in r.drafts.afe.markdown
    evidence_outputs = [e for e in svc.audit_trail(r.id) if e.action == "ai_output"]
    assert all(e.payload["citations"] == [] for e in evidence_outputs)
    assert any(e.payload.get("removed_sentences") for e in evidence_outputs)
    assert r.state == S.PENDING_APPROVAL  # a human still decides; drafts are visibly empty


def test_guardrail_loop_with_injected_approval_claim(svc: WorkflowService, monkeypatch):
    """If a draft somehow contains an approval claim, the guardrail regenerates then returns."""
    import app.agents.nodes as nodes

    monkeypatch.setattr(nodes, "find_approval_claims", lambda text: ["forced"])
    pipeline, _ = build_pipeline(svc.tk, prefer_langgraph=False)
    req = svc.submit(station7_request(True), svc.resolve_user("u.requester"))
    final = pipeline.run(PipelineState(request=svc.get(req.id)))
    assert final.draft_attempts == 2
    assert final.request.state == S.RETURNED
    assert any(e.rule_id == "GR-001" for e in final.request.exceptions)
    assert [t.node for t in final.trace][-4:] == ["drafter", "guardrail", "drafter", "guardrail"]


def test_graph_guards_against_loops():
    g = Graph(entry="a", nodes={"a": lambda s: {}}, edges={"a": "a"}, max_steps=3)
    with pytest.raises(RuntimeError):
        g.run(PipelineState(request=station7_request(True).to_request("u")))


def test_pipeline_selection():
    assert isinstance(langgraph_available(), bool)


def test_telemetry_request_ownership(svc: WorkflowService):
    from app.telemetry.anomaly import Alert
    from app.telemetry.trigger import alert_to_request

    alert = Alert(7, 2, "2026-11-01T13:00", "2026-11-02T23:00", 35, "vibration_mm_s", 9.3, 20.0, 4.2)
    req = svc.open_from_telemetry(alert_to_request(alert), "u.engineer")
    assert req.source == "telemetry" and req.requester_id == "u.engineer"
    assert svc.process(req.id).request.state == S.PENDING_APPROVAL
    first = svc.audit_trail(req.id)[0]
    assert first.actor_id == "system:telemetry"
