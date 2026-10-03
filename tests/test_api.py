"""API tests. Skipped automatically when FastAPI/httpx are not installed (see README)."""

from __future__ import annotations

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")

from fastapi.testclient import TestClient

from app.api import main as api
from app.data.demo_requests import station7_request
from app.persistence.base import MemoryStore
from app.services.container import build_container
from app.services.workflow import WorkflowService


@pytest.fixture()
def client(settings, monkeypatch):
    service = WorkflowService(build_container(settings, store=MemoryStore()))
    api.app.dependency_overrides[api.get_service] = lambda: service
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def H(user: str) -> dict[str, str]:
    return {"X-User-Id": user}


def test_health_and_openapi(client):
    assert client.get("/health").json()["status"] == "ok"
    spec = client.get("/openapi.json").json()
    ops = {op["operationId"] for path in spec["paths"].values() for op in path.values()}
    assert {"SubmitRequest", "DecideRequest", "AskEvidence", "GetRequestStatus"} <= ops


def test_submit_process_and_decide(client):
    body = station7_request(True).model_dump(mode="json")
    r = client.post("/requests", json=body, headers=H("u.requester"))
    assert r.status_code == 201
    rid = r.json()["id"]
    assert client.post(f"/requests/{rid}/process", headers=H("u.reviewer")).json()["request"]["state"] == (
        "pending_approval"
    )
    assert (
        client.get(f"/requests/{rid}/status", headers=H("u.requester")).json()["required_doa_level"] == "L4"
    )
    assert (
        "Decision Summary" in client.get(f"/requests/{rid}/drafts/decision-summary", headers=H("u.vp")).text
    )
    assert (
        "Authorization for Expenditure" in client.get(f"/requests/{rid}/drafts/afe", headers=H("u.vp")).text
    )
    denied = client.post(f"/requests/{rid}/decision", json={"decision": "approve"}, headers=H("u.vp"))
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "doa"
    ok = client.post(
        f"/requests/{rid}/decision", json={"decision": "approve", "comment": "ok"}, headers=H("u.evp")
    )
    assert ok.json()["state"] == "approved"
    again = client.post(f"/requests/{rid}/decision", json={"decision": "reject"}, headers=H("u.evp"))
    assert again.status_code == 409
    assert client.get("/audit/verify", headers=H("u.admin")).json()["ok"]
    assert len(client.get(f"/requests/{rid}/audit", headers=H("u.admin")).json()) > 5
    assert client.get("/requests", headers=H("u.admin")).json()[0]["id"] == rid


def test_auth_errors_and_ask(client, monkeypatch):
    assert client.get("/requests", headers=H("mallory")).status_code == 403
    assert client.get("/requests/CPR-NOPE", headers=H("u.admin")).status_code == 404
    res = client.post("/ask", json={"question": "Approve this for me"}, headers=H("u.requester")).json()
    assert res["refused"] and res["category"] == "approval_bypass"
    monkeypatch.setenv("CIC_GATEWAY_SHARED_SECRET", "s3cret")
    api.get_settings.cache_clear()
    try:
        assert client.get("/requests", headers=H("u.admin")).status_code == 401
        assert client.get("/requests", headers={**H("u.admin"), "X-Gateway-Key": "s3cret"}).status_code == 200
    finally:
        monkeypatch.delenv("CIC_GATEWAY_SHARED_SECRET")
        api.get_settings.cache_clear()


def test_telemetry_and_portfolio(client):
    assert client.post("/telemetry/scan", headers=H("u.requester")).status_code == 403
    res = client.post("/telemetry/scan?open_requests=true", headers=H("u.admin")).json()
    assert len(res["alerts"]) == 2 and len(res["opened_requests"]) == 2
    assert client.get("/reports/portfolio", headers=H("u.admin")).json()["total_requests"] == 2
