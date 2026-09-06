"""Explainable, declarative risk scoring.

Each factor (safety, environmental, regulatory, schedule, cost) starts at a base value
and accumulates points from YAML contributions whose ``when`` condition matches. The
overall score is the weighted sum of factor scores (each capped at 100) and maps to a
risk band. Every point is traceable to a reason string.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from typing import Any

import yaml

from app.domain.conditions import evaluate
from app.domain.models import (
    EstimateCheck,
    FactorContribution,
    FactorScore,
    ProjectRequest,
    RiskAssessment,
)
from app.domain.rules import build_context


class RiskModel:
    """Weighted, rule-based risk model loaded from YAML."""

    def __init__(self, config: dict[str, Any]) -> None:
        self.weights: dict[str, float] = {k: float(v) for k, v in config["weights"].items()}
        total = sum(self.weights.values())
        if abs(total - 1.0) > 1e-6:
            raise ValueError(f"Risk weights must sum to 1.0 (got {total})")
        self.bands: list[dict[str, Any]] = sorted(config["bands"], key=lambda b: b["max"])
        self.factors: dict[str, dict[str, Any]] = config["factors"]
        missing = set(self.weights) - set(self.factors)
        if missing:
            raise ValueError(f"Factors missing definitions: {missing}")

    @classmethod
    def from_yaml(cls, path: Path) -> RiskModel:
        return cls(yaml.safe_load(path.read_text(encoding="utf-8")))

    def band_for(self, score: float) -> str:
        for band in self.bands:
            if score <= band["max"]:
                return str(band["name"])
        return str(self.bands[-1]["name"])

    @staticmethod
    def derive(
        request: ProjectRequest, estimate_check: EstimateCheck | None, today: date | None = None
    ) -> dict[str, Any]:
        """Derived features available to conditions under ``derived.*``."""
        today = today or date.today()
        derived: dict[str, Any] = {
            "estimate_out_of_range": bool(estimate_check and estimate_check.within_range is False),
            "variance_abs_pct": abs(estimate_check.variance_pct)
            if estimate_check and estimate_check.variance_pct is not None
            else None,
            "below_funding_class": bool(estimate_check and not estimate_check.meets_funding_class),
            "months_to_in_service": None,
        }
        if request.target_in_service:
            delta = request.target_in_service - today
            derived["months_to_in_service"] = round(delta.days / 30.4, 1)
        return derived

    def score(
        self,
        request: ProjectRequest,
        estimate_check: EstimateCheck | None = None,
        today: date | None = None,
    ) -> RiskAssessment:
        ctx = build_context(request)
        ctx["derived"] = self.derive(request, estimate_check, today)
        factor_scores: list[FactorScore] = []
        for name, weight in self.weights.items():
            spec = self.factors[name]
            points = float(spec.get("base", 0))
            contributions = [FactorContribution(reason="Baseline", points=points)] if points else []
            for item in spec.get("contributions", []):
                if evaluate(item.get("when"), ctx):
                    contributions.append(
                        FactorContribution(reason=item["reason"], points=float(item["points"]))
                    )
                    points += float(item["points"])
            factor_scores.append(
                FactorScore(factor=name, score=min(points, 100.0), weight=weight, contributions=contributions)
            )
        total = round(sum(f.score * f.weight for f in factor_scores), 1)
        return RiskAssessment(total=total, band=self.band_for(total), factors=factor_scores)
