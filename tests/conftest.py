from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.config import CONFIG_DIR, Settings
from app.data.demo_requests import station7_request
from app.domain.authority import DelegationOfAuthority, UserDirectory
from app.domain.models import ProjectRequest, RequestCreate
from app.domain.rules import RuleSet
from app.domain.scoring import RiskModel
from app.domain.state_machine import StateMachine
from app.persistence.base import MemoryStore
from app.services.container import build_container
from app.services.workflow import WorkflowService


@pytest.fixture(autouse=True)
def _offline_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for var in ("CIC_LLM_PROVIDER", "CIC_RETRIEVER", "CIC_DATABASE_URL", "CIC_GATEWAY_SHARED_SECRET"):
        monkeypatch.delenv(var, raising=False)
    # CI sets CIC_ORCHESTRATOR=auto for one run to exercise LangGraph; default to the built-in graph.
    monkeypatch.setenv("CIC_ORCHESTRATOR", os.environ.get("CIC_ORCHESTRATOR", "builtin"))


@pytest.fixture()
def settings(tmp_path: Path) -> Settings:
    return Settings(database_url="memory://", export_dir=tmp_path / "exports")


@pytest.fixture()
def svc(settings: Settings) -> WorkflowService:
    return WorkflowService(build_container(settings, store=MemoryStore()))


@pytest.fixture(scope="session")
def doa() -> DelegationOfAuthority:
    return DelegationOfAuthority.from_yaml(CONFIG_DIR / "doa.yaml")


@pytest.fixture(scope="session")
def directory() -> UserDirectory:
    return UserDirectory.from_yaml(CONFIG_DIR / "users.yaml")


@pytest.fixture(scope="session")
def rules() -> RuleSet:
    return RuleSet.from_yaml(CONFIG_DIR / "readiness_rules.yaml")


@pytest.fixture(scope="session")
def risk_model() -> RiskModel:
    return RiskModel.from_yaml(CONFIG_DIR / "risk_model.yaml")


@pytest.fixture()
def state_machine(doa: DelegationOfAuthority) -> StateMachine:
    return StateMachine(doa)


@pytest.fixture()
def complete_payload() -> RequestCreate:
    return station7_request(complete=True)


@pytest.fixture()
def complete_request(complete_payload: RequestCreate) -> ProjectRequest:
    return complete_payload.to_request("u.requester")
