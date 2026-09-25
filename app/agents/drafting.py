"""Decision Summary and AFE templates.

Numbers (amounts, classes, scores, DOA level) are filled deterministically from the
domain layer; only narrative passages come from the LLM, and those carry citations.
"""

from __future__ import annotations

from collections.abc import Sequence

from app.agents.state import EvidenceSection
from app.domain.authority import DOALevel
from app.domain.models import AFE, Drafts, EstimateCheck, GeneratedText, ProjectRequest, RiskAssessment

AI_NOTICE = (
    "> Drafted by the intake assistant for human review. Narrative statements cite source passages "
    "in [brackets]. This document is not an approval; funding decisions are made only through the "
    "approval workflow by an authorized approver."
)


def _money(v: float | None) -> str:
    return "n/a" if v is None else f"${v:,.0f}"


def build_afe(
    request: ProjectRequest,
    risk: RiskAssessment,
    required: DOALevel,
    justification: GeneratedText,
) -> AFE:
    assert request.estimate is not None
    est = request.estimate
    afe = AFE(
        afe_number=f"AFE-{request.id.removeprefix('CPR-')}",
        request_id=request.id,
        title=request.title,
        facility=request.facility,
        operator=request.operator,
        project_type=request.project_type.value,
        base_estimate_cad=est.amount_cad,
        contingency_pct=est.contingency_pct,
        total_request_cad=est.total_with_contingency,
        estimate_class=est.estimate_class,
        required_doa_level=f"{required.level} ({required.title})",
        risk_band=risk.band,
        justification=justification,
    )
    afe.markdown = "\n".join(
        [
            f"# Authorization for Expenditure {afe.afe_number}",
            "",
            AI_NOTICE,
            "",
            "| Field | Value |",
            "|---|---|",
            f"| Project | {afe.title} |",
            f"| Facility | {afe.facility} |",
            f"| Operator | {afe.operator} |",
            f"| Project type | {afe.project_type.replace('_', ' ')} |",
            f"| Base estimate | {_money(afe.base_estimate_cad)} (AACE Class {afe.estimate_class}) |",
            f"| Contingency | {afe.contingency_pct:.1f}% |",
            f"| **Total requested** | **{_money(afe.total_request_cad)}** |",
            f"| Required approval level | {afe.required_doa_level} |",
            f"| Risk band | {afe.risk_band} ({risk.total:.1f}/100) |",
            "",
            "## Justification",
            "",
            justification.text or "_No supported justification could be generated; requester to complete._",
            "",
            "## Approval",
            "",
            "| Role | Name | Decision | Date |",
            "|---|---|---|---|",
            f"| Approver ({afe.required_doa_level}) | _pending_ | _pending_ | _pending_ |",
        ]
    )
    return afe


def build_decision_summary(
    request: ProjectRequest,
    sections: Sequence[EvidenceSection],
    risk: RiskAssessment,
    check: EstimateCheck,
    required: DOALevel,
) -> str:
    assert request.estimate is not None
    lines = [
        f"# Decision Summary: {request.title}",
        "",
        AI_NOTICE,
        "",
        f"**Request** {request.id} | **Facility** {request.facility} ({request.location}) | "
        f"**Operator** {request.operator}",
        "",
        f"**Ask:** {_money(request.estimate.total_with_contingency)} including "
        f"{request.estimate.contingency_pct:.0f}% contingency, AACE Class {request.estimate.estimate_class}. "
        f"**Required approver:** {required.level} ({required.title}).",
        "",
        "## Scope",
        "",
        request.description,
        "",
        "## Risk",
        "",
        f"Overall **{risk.total:.1f}/100 ({risk.band})**.",
        "",
        "| Factor | Score | Weight | Weighted | Drivers |",
        "|---|---|---|---|---|",
    ]
    for f in risk.factors:
        drivers = "; ".join(c.reason for c in f.contributions if c.reason != "Baseline") or "baseline only"
        lines.append(f"| {f.factor} | {f.score:.0f} | {f.weight:.2f} | {f.weighted:.1f} | {drivers} |")
    lines += [
        "",
        "## Cost estimate check",
        "",
        f"Class {check.estimate_class} accuracy range: {_money(check.range_low_cad)} to {_money(check.range_high_cad)}. "
        f"Benchmark: {_money(check.benchmark_cad)} ({check.benchmark_basis}). "
        f"Variance vs benchmark: {'n/a' if check.variance_pct is None else f'{check.variance_pct:+.1f}%'}.",
        "",
    ]
    lines += [f"- {n}" for n in check.notes]
    lines += ["", "## Evidence", ""]
    for s in sections:
        lines += [f"### {s.topic}", "", s.text.text or "_No supporting evidence found in the corpus._", ""]
    if request.exceptions:
        lines += ["## Readiness notes", ""]
        lines += [f"- {e.rule_id} ({e.severity}): {e.message}" for e in request.exceptions]
        lines.append("")
    lines += [
        "## Decision requested",
        "",
        f"Approve, reject or return this request. Only a human approver at {required.level} or above may approve.",
    ]
    return "\n".join(lines)


def assemble_drafts(
    request: ProjectRequest,
    sections: Sequence[EvidenceSection],
    risk: RiskAssessment,
    check: EstimateCheck,
    required: DOALevel,
    justification: GeneratedText,
) -> Drafts:
    combined = GeneratedText(
        text=" ".join(s.text.text for s in sections if s.text.text),
        citations=[c for s in sections for c in s.text.citations],
        grounded=all(s.text.grounded for s in sections),
        support=min((s.text.support for s in sections), default=1.0),
        provider=sections[0].text.provider if sections else "",
    )
    return Drafts(
        decision_summary_md=build_decision_summary(request, sections, risk, check, required),
        evidence_summary=combined,
        afe=build_afe(request, risk, required, justification),
    )
