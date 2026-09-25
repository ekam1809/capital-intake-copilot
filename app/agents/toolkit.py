"""Dependencies shared by agent nodes (built once per process)."""

from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

from app.audit.log import AuditLog
from app.config import Settings
from app.domain.authority import DelegationOfAuthority
from app.domain.estimates import HistoricalCost
from app.domain.rules import RuleSet
from app.domain.scoring import RiskModel
from app.domain.state_machine import StateMachine
from app.extraction.graph import KnowledgeGraph
from app.llm.base import LLMProvider
from app.retrieval.base import Retriever


@dataclass
class Toolkit:
    settings: Settings
    rules: RuleSet
    risk_model: RiskModel
    doa: DelegationOfAuthority
    state_machine: StateMachine
    retriever: Retriever
    llm: LLMProvider
    audit: AuditLog
    knowledge_graph: KnowledgeGraph | None
    cost_history: list[HistoricalCost]


def load_cost_history(path: Path) -> list[HistoricalCost]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as fh:
        return [
            HistoricalCost(
                project_type=row["project_type"],
                estimate_cad=float(row["estimate_cad"]),
                estimate_class=int(row["estimate_class"]),
                actual_cad=float(row["actual_cad"]),
                size_factor=float(row.get("size_factor") or 1.0),
            )
            for row in csv.DictReader(fh)
        ]
