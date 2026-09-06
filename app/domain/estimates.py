"""AACE International estimate classes and cost-estimate variance checks.

Accuracy ranges follow AACE Recommended Practice 18R-97 (process industries). Each
class has a *band* of typical low/high accuracy; we use the widest end of each band
as the tolerance when testing whether an independent benchmark is consistent with the
estimate, and the narrow end as the "expected" range.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable
from dataclasses import dataclass

from app.domain.models import CostEstimate, EstimateCheck


@dataclass(frozen=True)
class AACEClass:
    number: int
    maturity: str
    purpose: str
    low_range: tuple[float, float]  # (best, worst) as negative fractions, e.g. (-0.10, -0.20)
    high_range: tuple[float, float]  # (best, worst) as positive fractions, e.g. (0.10, 0.30)


AACE_CLASSES: dict[int, AACEClass] = {
    5: AACEClass(5, "0% to 2%", "Concept screening", (-0.20, -0.50), (0.30, 1.00)),
    4: AACEClass(4, "1% to 15%", "Study or feasibility", (-0.15, -0.30), (0.20, 0.50)),
    3: AACEClass(3, "10% to 40%", "Budget authorization or control", (-0.10, -0.20), (0.10, 0.30)),
    2: AACEClass(2, "30% to 75%", "Control or bid/tender", (-0.05, -0.15), (0.05, 0.20)),
    1: AACEClass(1, "65% to 100%", "Check estimate or bid/tender", (-0.03, -0.10), (0.03, 0.15)),
}

FUNDING_MAX_CLASS = 3  # full-funding AFEs require Class 3 or better


@dataclass(frozen=True)
class HistoricalCost:
    project_type: str
    estimate_cad: float
    estimate_class: int
    actual_cad: float
    size_factor: float = 1.0


def accuracy_range(amount: float, estimate_class: int) -> tuple[float, float]:
    """Widest plausible (low, high) outcome range for an estimate of the given class."""
    cls = AACE_CLASSES[estimate_class]
    return round(amount * (1 + cls.low_range[1]), 2), round(amount * (1 + cls.high_range[1]), 2)


def benchmark_from_history(
    history: Iterable[HistoricalCost], project_type: str, size_factor: float = 1.0
) -> tuple[float | None, str]:
    """Median actual cost of comparable completed projects, scaled by size factor."""
    comparables = [h for h in history if h.project_type == project_type]
    if not comparables:
        return None, f"no completed {project_type} projects in history"
    per_unit = [h.actual_cad / (h.size_factor or 1.0) for h in comparables]
    value = statistics.median(per_unit) * size_factor
    return round(value, 2), f"median actual of {len(comparables)} completed {project_type} project(s)"


def check_estimate(
    estimate: CostEstimate,
    benchmark_cad: float | None,
    benchmark_basis: str = "",
    funding_max_class: int = FUNDING_MAX_CLASS,
) -> EstimateCheck:
    """Compare an estimate against an independent benchmark using its AACE accuracy range."""
    cls = AACE_CLASSES[estimate.estimate_class]
    lo, hi = accuracy_range(estimate.amount_cad, estimate.estimate_class)
    notes: list[str] = []
    variance = within = None
    if benchmark_cad:
        variance = round((estimate.amount_cad - benchmark_cad) / benchmark_cad * 100, 1)
        within = lo <= benchmark_cad <= hi
        if not within:
            direction = "below" if benchmark_cad < lo else "above"
            notes.append(
                f"Benchmark ${benchmark_cad:,.0f} is {direction} the Class {cls.number} range "
                f"${lo:,.0f}-${hi:,.0f}; estimate needs review."
            )
        else:
            notes.append(f"Benchmark is within the Class {cls.number} accuracy range.")
    else:
        notes.append("No benchmark available; variance not assessed.")
    meets = estimate.estimate_class <= funding_max_class
    if not meets:
        notes.append(f"Class {cls.number} ({cls.purpose}) is not sufficient for full funding.")
    expected_cont = {5: 30, 4: 20, 3: 12, 2: 8, 1: 5}[estimate.estimate_class]
    if estimate.contingency_pct + 1e-9 < expected_cont / 2:
        notes.append(
            f"Contingency {estimate.contingency_pct:.0f}% looks low for a Class {cls.number} "
            f"estimate (typical ~{expected_cont}%)."
        )
    return EstimateCheck(
        estimate_class=estimate.estimate_class,
        expected_low_pct=cls.low_range[0] * 100,
        expected_high_pct=cls.high_range[0] * 100,
        range_low_cad=lo,
        range_high_cad=hi,
        benchmark_cad=benchmark_cad,
        benchmark_basis=benchmark_basis,
        variance_pct=variance,
        within_range=within,
        meets_funding_class=meets,
        notes=notes,
    )
