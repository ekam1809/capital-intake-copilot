"""Portfolio Health metrics and CSV exports (star schema for Power BI)."""

from __future__ import annotations

import csv
import statistics
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from app.domain.authority import DelegationOfAuthority
from app.domain.models import ActorType, ProjectRequest, RequestState

STAGE_ORDER = [s.value for s in RequestState]


@dataclass
class PortfolioMetrics:
    total_requests: int
    pipeline_by_stage: dict[str, dict[str, float]]
    cycle_time_hours: dict[str, float | None]
    exception_rate: float
    exceptions_by_rule: dict[str, int]
    approvals_by_doa_level: dict[str, dict[str, float]]
    spend_by_risk_band: dict[str, float]
    ai_guardrail_returns: int
    sources: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return self.__dict__.copy()


def _was_returned_by_system(r: ProjectRequest) -> bool:
    return any(t.to_state == RequestState.RETURNED and t.actor_type != ActorType.HUMAN for t in r.history)


def _decision_hours(r: ProjectRequest) -> float | None:
    final = next(
        (t for t in reversed(r.history) if t.to_state in (RequestState.APPROVED, RequestState.REJECTED)), None
    )
    if final is None:
        return None
    return round((final.at - r.created_at).total_seconds() / 3600, 1)


def compute_metrics(requests: Sequence[ProjectRequest], doa: DelegationOfAuthority) -> PortfolioMetrics:
    stage: dict[str, dict[str, float]] = {s: {"count": 0, "amount_cad": 0.0} for s in STAGE_ORDER}
    for r in requests:
        stage[r.state.value]["count"] += 1
        stage[r.state.value]["amount_cad"] += r.approval_amount or 0.0

    hours = [h for r in requests if (h := _decision_hours(r)) is not None]
    cycle = {
        "decided": float(len(hours)),
        "median": round(statistics.median(hours), 1) if hours else None,
        "mean": round(statistics.fmean(hours), 1) if hours else None,
        "p90": round(sorted(hours)[max(0, int(0.9 * len(hours)) - 1)], 1) if hours else None,
    }

    with_exceptions = [r for r in requests if _was_returned_by_system(r) or r.exceptions]
    rule_counts: Counter[str] = Counter(e.rule_id for r in requests for e in r.exceptions)

    approvals: dict[str, dict[str, float]] = defaultdict(lambda: {"count": 0, "amount_cad": 0.0})
    spend: dict[str, float] = defaultdict(float)
    for r in requests:
        for d in r.decisions:
            if d.decision == "approve":
                level = d.doa_level or "unknown"
                approvals[level]["count"] += 1
                approvals[level]["amount_cad"] += d.amount_cad or 0.0
        if r.state == RequestState.APPROVED and r.risk:
            spend[r.risk.band] += r.approval_amount or 0.0

    guardrail_returns = sum(
        1
        for r in requests
        for t in r.history
        if t.actor_id == "system:guardrail" and t.to_state == RequestState.RETURNED
    )
    return PortfolioMetrics(
        total_requests=len(requests),
        pipeline_by_stage=stage,
        cycle_time_hours=cycle,
        exception_rate=round(len(with_exceptions) / len(requests), 3) if requests else 0.0,
        exceptions_by_rule=dict(rule_counts.most_common()),
        approvals_by_doa_level={k: approvals[k] for k in sorted(approvals)},
        spend_by_risk_band={b: round(spend.get(b, 0.0), 2) for b in ("Low", "Medium", "High", "Critical")},
        ai_guardrail_returns=guardrail_returns,
        sources=dict(Counter(r.source for r in requests)),
    )


def _write(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def export_csv(
    requests: Sequence[ProjectRequest], metrics: PortfolioMetrics, out_dir: Path, doa: DelegationOfAuthority
) -> list[Path]:
    """Write fact/dimension tables plus metric summaries. Returns written paths."""
    out_dir.mkdir(parents=True, exist_ok=True)
    paths: list[Path] = []

    req_rows = []
    for r in requests:
        req_rows.append(
            {
                "request_id": r.id,
                "title": r.title,
                "facility": r.facility,
                "operator": r.operator,
                "project_type": r.project_type.value,
                "state": r.state.value,
                "source": r.source,
                "requester_id": r.requester_id,
                "base_estimate_cad": r.estimate.amount_cad if r.estimate else None,
                "estimate_class": r.estimate.estimate_class if r.estimate else None,
                "approval_amount_cad": r.approval_amount,
                "required_doa_level": doa.required_level(r.approval_amount).level
                if r.approval_amount
                else None,
                "risk_score": r.risk.total if r.risk else None,
                "risk_band": r.risk.band if r.risk else None,
                "estimate_variance_pct": r.estimate_check.variance_pct if r.estimate_check else None,
                "estimate_within_range": r.estimate_check.within_range if r.estimate_check else None,
                "created_at": r.created_at.isoformat(),
                "updated_at": r.updated_at.isoformat(),
                "decision_hours": _decision_hours(r),
            }
        )
    p = out_dir / "fact_requests.csv"
    _write(p, req_rows, list(req_rows[0]) if req_rows else ["request_id"])
    paths.append(p)

    tr_rows = [
        {
            "request_id": r.id,
            "seq": i + 1,
            "from_state": t.from_state.value if t.from_state else "",
            "to_state": t.to_state.value,
            "actor_id": t.actor_id,
            "actor_type": t.actor_type.value,
            "at": t.at.isoformat(),
        }
        for r in requests
        for i, t in enumerate(r.history)
    ]
    p = out_dir / "fact_transitions.csv"
    _write(p, tr_rows, ["request_id", "seq", "from_state", "to_state", "actor_id", "actor_type", "at"])
    paths.append(p)

    dec_rows = [
        {
            "request_id": r.id,
            "decision": d.decision,
            "actor_id": d.actor_id,
            "doa_level": d.doa_level,
            "amount_cad": d.amount_cad,
            "at": d.at.isoformat(),
        }
        for r in requests
        for d in r.decisions
    ]
    p = out_dir / "fact_decisions.csv"
    _write(p, dec_rows, ["request_id", "decision", "actor_id", "doa_level", "amount_cad", "at"])
    paths.append(p)

    exc_rows = [
        {"request_id": r.id, "rule_id": e.rule_id, "severity": e.severity, "message": e.message}
        for r in requests
        for e in r.exceptions
    ]
    p = out_dir / "fact_exceptions.csv"
    _write(p, exc_rows, ["request_id", "rule_id", "severity", "message"])
    paths.append(p)

    lvl_rows = [{"level": lv.level, "title": lv.title, "limit_cad": lv.limit_cad} for lv in doa.levels]
    p = out_dir / "dim_doa_level.csv"
    _write(p, lvl_rows, ["level", "title", "limit_cad"])
    paths.append(p)

    stage_rows = [
        {"stage": s, "stage_order": i, **v} for i, (s, v) in enumerate(metrics.pipeline_by_stage.items())
    ]
    p = out_dir / "metric_pipeline_by_stage.csv"
    _write(p, stage_rows, ["stage", "stage_order", "count", "amount_cad"])
    paths.append(p)

    band_rows = [{"risk_band": b, "approved_amount_cad": v} for b, v in metrics.spend_by_risk_band.items()]
    p = out_dir / "metric_spend_by_risk_band.csv"
    _write(p, band_rows, ["risk_band", "approved_amount_cad"])
    paths.append(p)

    doa_rows = [{"doa_level": k, **v} for k, v in metrics.approvals_by_doa_level.items()]
    p = out_dir / "metric_approvals_by_doa.csv"
    _write(p, doa_rows, ["doa_level", "count", "amount_cad"])
    paths.append(p)

    summary = [
        {"metric": "total_requests", "value": metrics.total_requests},
        {"metric": "exception_rate", "value": metrics.exception_rate},
        {"metric": "cycle_time_median_hours", "value": metrics.cycle_time_hours["median"]},
        {"metric": "cycle_time_p90_hours", "value": metrics.cycle_time_hours["p90"]},
        {"metric": "ai_guardrail_returns", "value": metrics.ai_guardrail_returns},
    ]
    p = out_dir / "metric_summary.csv"
    _write(p, summary, ["metric", "value"])
    paths.append(p)
    return paths


def render_text(metrics: PortfolioMetrics) -> str:
    lines = [f"Portfolio Health ({metrics.total_requests} requests)", ""]
    lines.append("Pipeline by stage:")
    for s, v in metrics.pipeline_by_stage.items():
        if v["count"]:
            lines.append(f"  {s:<18} {int(v['count']):>3}  ${v['amount_cad']:>14,.0f}")
    c = metrics.cycle_time_hours
    lines.append(f"Cycle time to decision (h): median {c['median']}, mean {c['mean']}, p90 {c['p90']}")
    lines.append(
        f"Exception rate: {metrics.exception_rate:.0%}  top rules: "
        + ", ".join(f"{k}x{v}" for k, v in list(metrics.exceptions_by_rule.items())[:4])
    )
    lines.append(
        "Approvals by DOA level: "
        + ", ".join(
            f"{k}: {int(v['count'])} (${v['amount_cad']:,.0f})"
            for k, v in metrics.approvals_by_doa_level.items()
        )
    )
    lines.append(
        "Approved spend by risk band: "
        + ", ".join(f"{k} ${v:,.0f}" for k, v in metrics.spend_by_risk_band.items())
    )
    return "\n".join(lines)
