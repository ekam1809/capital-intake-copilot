"""Composition root: build every dependency from settings."""

from __future__ import annotations

from dataclasses import dataclass

from app.agents.pipeline import Pipeline, build_pipeline
from app.agents.toolkit import Toolkit, load_cost_history
from app.audit.log import AuditLog
from app.config import Settings
from app.domain.authority import DelegationOfAuthority, UserDirectory
from app.domain.rules import RuleSet
from app.domain.scoring import RiskModel
from app.domain.state_machine import StateMachine
from app.extraction.entities import EntityExtractor, Gazetteer
from app.extraction.graph import KnowledgeGraph
from app.llm.factory import create_llm
from app.persistence.base import Store
from app.persistence.factory import create_store
from app.retrieval.base import load_corpora
from app.retrieval.factory import create_retriever


@dataclass
class Container:
    settings: Settings
    store: Store
    toolkit: Toolkit
    pipeline: Pipeline
    engine: str
    directory: UserDirectory


def build_container(
    settings: Settings, store: Store | None = None, use_knowledge_graph: bool = True
) -> Container:
    store = store or create_store(settings.database_url)
    cfg = settings.config_dir
    doa = DelegationOfAuthority.from_yaml(cfg / "doa.yaml")
    llm = create_llm(settings)
    kg = None
    if use_knowledge_graph:
        extractor = EntityExtractor(Gazetteer.from_yaml(cfg / "gazetteer.yaml"), llm)
        kg = KnowledgeGraph(extractor).build(load_corpora(settings.corpus_dir, settings.extra_corpus_dir))
    toolkit = Toolkit(
        settings=settings,
        rules=RuleSet.from_yaml(cfg / "readiness_rules.yaml"),
        risk_model=RiskModel.from_yaml(cfg / "risk_model.yaml"),
        doa=doa,
        state_machine=StateMachine(doa),
        retriever=create_retriever(settings),
        llm=llm,
        audit=AuditLog(store),
        knowledge_graph=kg,
        cost_history=load_cost_history(settings.synthetic_dir / "historical_costs.csv"),
    )
    pipeline, engine = build_pipeline(toolkit)
    return Container(
        settings=settings,
        store=store,
        toolkit=toolkit,
        pipeline=pipeline,
        engine=engine,
        directory=UserDirectory.from_yaml(cfg / "users.yaml"),
    )
