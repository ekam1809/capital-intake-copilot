from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from app.domain.authority import DelegationOfAuthority, DOALevel
from app.domain.conditions import ConditionError, evaluate, resolve
from app.domain.estimates import (
    AACE_CLASSES,
    HistoricalCost,
    accuracy_range,
    benchmark_from_history,
    check_estimate,
)
from app.domain.models import (
    Actor,
    ActorType,
    AttachedDocument,
    CostEstimate,
    DocumentType,
    ProjectRequest,
    ai_actor,
)
from app.domain.rules import Rule, RuleSet
from app.domain.scoring import RiskModel


# ------------------------------------------------------------------ conditions
@pytest.mark.parametrize(
    ("cond", "expected"),
    [
        ({"path": "a.b", "op": "eq", "value": 3}, True),
        ({"path": "a.b", "op": "gt", "value": 2}, True),
        ({"path": "a.b", "op": "lte", "value": 2}, False),
        ({"path": "a.missing", "op": "absent"}, True),
        ({"path": "a.missing", "op": "gt", "value": 1}, False),
        ({"path": "tags", "op": "contains", "value": "x"}, True),
        ({"path": "kind", "op": "in", "value": ["k1", "k2"]}, True),
        ({"path": "kind", "op": "not_in", "value": ["k2"]}, True),
        ({"all": [{"path": "a.b", "op": "gt", "value": 1}, {"path": "flag"}]}, True),
        ({"any": [{"path": "flag", "op": "falsy"}, {"path": "a.b", "op": "eq", "value": 3}]}, True),
        ({"not": {"path": "flag"}}, False),
        (None, True),
        ({"path": "a.b", "op": "gte", "value": "2"}, True),
        ({"path": "flag", "op": "ne", "value": False}, True),
    ],
)
def test_condition_language(cond, expected):
    ctx = {"a": {"b": 3}, "flag": True, "tags": ["x"], "kind": "k1"}
    assert evaluate(cond, ctx) is expected


def test_condition_errors_and_object_resolution():
    with pytest.raises(ConditionError):
        evaluate({"op": "eq"}, {})
    with pytest.raises(ConditionError):
        evaluate({"path": "a", "op": "bogus"}, {"a": 1})
    est = CostEstimate(amount_cad=100, estimate_class=3)
    assert resolve({"e": est}, "e.amount_cad") == 100
    assert resolve({"e": None}, "e.amount_cad") is None


# ------------------------------------------------------------------ readiness rules
def test_complete_request_passes_readiness(rules, complete_request):
    result = rules.evaluate(complete_request)
    assert result.passed, result.exceptions
    assert not result.blocking
    assert "RD-004" in result.evaluated  # conditional rule fired because filing required


def test_incomplete_request_flags_expected_rules(rules):
    req = ProjectRequest(
        title="x",
        facility="Station 7",
        operator="PGT",
        estimate=CostEstimate(amount_cad=6e6, estimate_class=4, contingency_pct=45),
        description="Replace a compressor unit at Station 7.",
        attributes={"water_crossings": 2},
    )
    ids = {e.rule_id for e in rules.evaluate(req).exceptions}
    assert {"RD-001", "RD-002", "RD-003", "RD-005", "EC-001", "EC-003", "SC-001", "SC-002"} <= ids
    assert "RD-004" not in ids  # no filing attribute → rule not applicable


def test_missing_estimate_and_warning_only(rules, complete_request):
    complete_request.target_in_service = None
    result = rules.evaluate(complete_request)
    assert result.passed
    assert [e.rule_id for e in result.exceptions] == ["RF-005"]
    no_est = ProjectRequest(title="x")
    assert "RF-004" in {e.rule_id for e in rules.evaluate(no_est).exceptions}


def test_ruleset_validation(tmp_path: Path):
    with pytest.raises(ValueError, match="Unknown check"):
        RuleSet([Rule(id="X", check="nope", message="m")])
    with pytest.raises(ValueError, match="Duplicate"):
        RuleSet([Rule(id="X", check="field_present", message="m", params={"path": "a"})] * 2)
    yml = tmp_path / "r.yaml"
    yml.write_text("rules:\n  - {id: A, check: assert, message: m, condition: {path: title, op: present}}\n")
    rs = RuleSet.from_yaml(yml)
    assert not rs.evaluate(ProjectRequest()).passed
    assert rs.evaluate(ProjectRequest(title="t")).passed


def test_number_range_missing_value(rules):
    req = ProjectRequest(title="t")
    rule = Rule(
        id="N", check="number_range", message="m", params={"path": "estimate.contingency_pct", "max": 5}
    )
    assert not RuleSet([rule]).evaluate(req).passed


# ------------------------------------------------------------------ estimates
def test_aace_ranges():
    assert set(AACE_CLASSES) == {1, 2, 3, 4, 5}
    assert accuracy_range(100.0, 3) == (80.0, 130.0)
    assert accuracy_range(100.0, 5) == (50.0, 200.0)


def test_benchmark_and_check():
    history = [
        HistoricalCost("compressor_overhaul", 2e6, 2, 2.2e6, 1.0),
        HistoricalCost("compressor_overhaul", 3e6, 2, 3.0e6, 1.5),
        HistoricalCost("meter_station", 1e6, 3, 1e6),
    ]
    bench, basis = benchmark_from_history(history, "compressor_overhaul", size_factor=1.0)
    assert bench == pytest.approx(2.1e6)
    assert "2 completed" in basis
    assert benchmark_from_history(history, "pipeline_integrity") == (
        None,
        "no completed pipeline_integrity projects in history",
    )

    ok = check_estimate(CostEstimate(amount_cad=2.0e6, estimate_class=3, contingency_pct=12), bench, basis)
    assert ok.within_range and ok.meets_funding_class and ok.variance_pct == pytest.approx(-4.8)

    bad = check_estimate(CostEstimate(amount_cad=1.0e6, estimate_class=4, contingency_pct=2), bench, basis)
    assert bad.within_range is False
    assert not bad.meets_funding_class
    assert any("above" in n for n in bad.notes)
    assert any("Contingency" in n for n in bad.notes)

    none = check_estimate(CostEstimate(amount_cad=1e6, estimate_class=3), None)
    assert none.variance_pct is None and none.within_range is None


def test_estimate_total_with_contingency():
    assert CostEstimate(amount_cad=1000, estimate_class=3, contingency_pct=10).total_with_contingency == 1100


# ------------------------------------------------------------------ scoring
def test_risk_model_explainable(risk_model, complete_request):
    check = check_estimate(complete_request.estimate, 25.65e6, "bench")
    risk = risk_model.score(complete_request, check, today=date(2026, 11, 9))
    assert risk.band == "High"
    by = {f.factor: f for f in risk.factors}
    assert by["safety"].score == 100  # capped
    assert any("high consequence" in c.reason for c in by["safety"].contributions)
    assert round(sum(f.score * f.weight for f in risk.factors), 1) == risk.total
    assert "Overall risk" in risk.explain()


def test_risk_model_schedule_and_cost_drivers(risk_model):
    req = ProjectRequest(
        title="t",
        estimate=CostEstimate(amount_cad=2e6, estimate_class=4, contingency_pct=2),
        target_in_service=date(2027, 1, 1),
    )
    check = check_estimate(req.estimate, 1e6, "b")
    risk = risk_model.score(req, check, today=date(2026, 11, 9))
    reasons = {c.reason for f in risk.factors for c in f.contributions}
    assert "Less than 6 months to target in-service" in reasons
    assert "Benchmark falls outside the estimate's AACE accuracy range" in reasons
    assert "Contingency under 5%" in reasons


def test_risk_model_validation():
    base = {
        "weights": {"a": 0.5, "b": 0.4},
        "bands": [{"name": "Low", "max": 100}],
        "factors": {"a": {}, "b": {}},
    }
    with pytest.raises(ValueError, match=r"sum to 1\.0"):
        RiskModel(base)
    base["weights"] = {"a": 0.5, "b": 0.5}
    base["factors"] = {"a": {}}
    with pytest.raises(ValueError, match="missing"):
        RiskModel(base)
    model = RiskModel(
        {"weights": {"a": 1.0}, "bands": [{"name": "Low", "max": 10}], "factors": {"a": {"base": 50}}}
    )
    assert model.band_for(99) == "Low"


# ------------------------------------------------------------------ authority
def test_doa_levels(doa):
    assert doa.required_level(400_000).level == "L1"
    assert doa.required_level(27_440_000).level == "L4"
    assert doa.required_level(90_000_000).level == "L5"
    vp = Actor(id="vp", type=ActorType.HUMAN, roles=["approver"], doa_level="L3")
    ok, why = doa.can_approve(vp, 9e6)
    assert ok and "L3" in why
    ok, why = doa.can_approve(vp, 27e6)
    assert not ok and "requires L4" in why
    assert not doa.can_approve(ai_actor("drafter"), 1)[0]
    assert not doa.can_approve(Actor(id="x", type=ActorType.HUMAN), 1)[0]
    assert DOALevel("L5", "Board", None).covers(1e12)


def test_directory(directory):
    assert directory.get("u.evp").doa_level == "L4"
    assert directory.get("nobody") is None
    assert len(directory.all()) >= 6


def test_doa_fallback_when_no_level_covers():
    doa = DelegationOfAuthority([DOALevel("L1", "Mgr", 10.0)])
    assert doa.required_level(100).level == "L1"


def test_request_helpers(complete_request):
    assert complete_request.approval_amount == pytest.approx(27_440_000)
    assert "scope_of_work" in complete_request.document_types()
    complete_request.documents.append(AttachedDocument(doc_type=DocumentType.OTHER, title="x"))
    assert "other" in complete_request.document_types()
    assert ProjectRequest(title="  padded  ").title == "padded"
    assert ProjectRequest().approval_amount is None
