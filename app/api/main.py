"""FastAPI service (OpenAPI at /docs and /openapi.json).

Identity: callers are authenticated upstream (the .NET gateway or Azure API Management,
which validate the API key / Entra ID token) and the user id is forwarded in
``X-User-Id``. When ``CIC_GATEWAY_SHARED_SECRET`` is set, requests must also carry a
matching ``X-Gateway-Key`` header so the service cannot be called around the gateway.
"""

from __future__ import annotations

import hmac
from functools import lru_cache
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.config import get_settings
from app.domain.models import Actor, ProjectRequest, RequestCreate
from app.domain.state_machine import TransitionDenied
from app.services.container import build_container
from app.services.workflow import NotFound, WorkflowService

app = FastAPI(
    title="Capital Intake Copilot API",
    version="0.1.0",
    description="Governed AI-assisted capital project intake, evidence, scoring, drafting and HITL approval.",
)


@lru_cache(maxsize=1)
def get_service() -> WorkflowService:
    return WorkflowService(build_container(get_settings()))


def verify_gateway(x_gateway_key: Annotated[str | None, Header()] = None) -> None:
    secret = get_settings().gateway_shared_secret
    if secret and not (x_gateway_key and hmac.compare_digest(secret, x_gateway_key)):
        raise HTTPException(status_code=401, detail="missing or invalid gateway key")


def current_user(
    x_user_id: Annotated[str, Header(description="Authenticated user id forwarded by the gateway")],
    svc: WorkflowService = Depends(get_service),
) -> Actor:
    try:
        return svc.resolve_user(x_user_id)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


Svc = Annotated[WorkflowService, Depends(get_service)]
User = Annotated[Actor, Depends(current_user)]


class DecisionBody(BaseModel):
    decision: Literal["approve", "reject", "return"]
    comment: str = Field(default="", max_length=2000)


class AskBody(BaseModel):
    question: str = Field(min_length=3, max_length=1000)


class RequestSummary(BaseModel):
    id: str
    title: str
    facility: str
    state: str
    approval_amount: float | None
    risk_band: str | None
    required_doa_level: str | None
    source: str


def _summary(svc: WorkflowService, r: ProjectRequest) -> RequestSummary:
    level = svc.tk.doa.required_level(r.approval_amount).level if r.approval_amount else None
    return RequestSummary(
        id=r.id,
        title=r.title,
        facility=r.facility,
        state=r.state.value,
        approval_amount=r.approval_amount,
        risk_band=r.risk.band if r.risk else None,
        required_doa_level=level,
        source=r.source,
    )


def _get(svc: WorkflowService, request_id: str) -> ProjectRequest:
    try:
        return svc.get(request_id)
    except NotFound as exc:
        raise HTTPException(status_code=404, detail=f"request {request_id} not found") from exc


def _denied(exc: TransitionDenied) -> HTTPException:
    status = 409 if exc.code == "illegal_transition" else 403
    return HTTPException(status_code=status, detail={"code": exc.code, "reason": exc.reason})


protected = [Depends(verify_gateway)]


@app.get("/health", operation_id="Health", tags=["ops"])
def health(svc: Svc) -> dict[str, Any]:
    tk = svc.tk
    return {"status": "ok", "llm": tk.llm.name, "retriever": tk.retriever.name, "orchestrator": svc.c.engine}


@app.post(
    "/requests", status_code=201, operation_id="SubmitRequest", tags=["requests"], dependencies=protected
)
def submit_request(
    body: RequestCreate, svc: Svc, user: User, process: bool = Query(default=False)
) -> ProjectRequest:
    try:
        req = svc.submit(body, user)
        return svc.process(req.id).request if process else req
    except TransitionDenied as exc:
        raise _denied(exc) from exc


@app.get("/requests", operation_id="ListRequests", tags=["requests"], dependencies=protected)
def list_requests(svc: Svc, _user: User, state: str | None = None) -> list[RequestSummary]:
    return [_summary(svc, r) for r in svc.list_requests(state)]


@app.get("/requests/{request_id}", operation_id="GetRequest", tags=["requests"], dependencies=protected)
def get_request(request_id: str, svc: Svc, _user: User) -> ProjectRequest:
    return _get(svc, request_id)


@app.get(
    "/requests/{request_id}/status",
    operation_id="GetRequestStatus",
    tags=["requests"],
    dependencies=protected,
)
def get_status(request_id: str, svc: Svc, _user: User) -> dict[str, Any]:
    r = _get(svc, request_id)
    return {
        **_summary(svc, r).model_dump(),
        "open_exceptions": [e.model_dump() for e in r.exceptions if not e.resolved],
        "last_transition": r.history[-1].model_dump(mode="json") if r.history else None,
    }


@app.post(
    "/requests/{request_id}/process", operation_id="ProcessRequest", tags=["requests"], dependencies=protected
)
def process_request(request_id: str, svc: Svc, _user: User) -> dict[str, Any]:
    _get(svc, request_id)
    try:
        result = svc.process(request_id)
    except TransitionDenied as exc:
        raise _denied(exc) from exc
    return {
        "request": result.request.model_dump(mode="json"),
        "engine": result.engine,
        "trace": [t.model_dump() for t in result.trace],
    }


@app.post(
    "/requests/{request_id}/decision", operation_id="DecideRequest", tags=["approval"], dependencies=protected
)
def decide(request_id: str, body: DecisionBody, svc: Svc, user: User) -> RequestSummary:
    _get(svc, request_id)
    try:
        return _summary(svc, svc.decide(request_id, user, body.decision, body.comment))
    except TransitionDenied as exc:
        raise _denied(exc) from exc


@app.post(
    "/requests/{request_id}/resubmit",
    operation_id="ResubmitRequest",
    tags=["requests"],
    dependencies=protected,
)
def resubmit(request_id: str, svc: Svc, user: User, body: RequestCreate | None = None) -> RequestSummary:
    _get(svc, request_id)
    try:
        return _summary(svc, svc.resubmit(request_id, user, body))
    except TransitionDenied as exc:
        raise _denied(exc) from exc


@app.get(
    "/requests/{request_id}/drafts/decision-summary",
    operation_id="GetDecisionSummary",
    tags=["drafts"],
    response_class=PlainTextResponse,
    dependencies=protected,
)
def decision_summary(request_id: str, svc: Svc, _user: User) -> str:
    r = _get(svc, request_id)
    if not r.drafts:
        raise HTTPException(status_code=404, detail="no drafts yet")
    return r.drafts.decision_summary_md


@app.get(
    "/requests/{request_id}/drafts/afe",
    operation_id="GetAfe",
    tags=["drafts"],
    response_class=PlainTextResponse,
    dependencies=protected,
)
def afe(request_id: str, svc: Svc, _user: User) -> str:
    r = _get(svc, request_id)
    if not r.drafts:
        raise HTTPException(status_code=404, detail="no drafts yet")
    return r.drafts.afe.markdown


@app.post("/ask", operation_id="AskEvidence", tags=["evidence"], dependencies=protected)
def ask(body: AskBody, svc: Svc, user: User) -> dict[str, Any]:
    return svc.ask(body.question, user).to_dict()


@app.get("/requests/{request_id}/audit", operation_id="GetAuditTrail", tags=["audit"], dependencies=protected)
def audit_trail(request_id: str, svc: Svc, _user: User) -> list[dict[str, Any]]:
    return [e.model_dump() for e in svc.audit_trail(request_id)]


@app.get("/audit/verify", operation_id="VerifyAudit", tags=["audit"], dependencies=protected)
def verify_audit(svc: Svc, _user: User) -> dict[str, Any]:
    r = svc.verify_audit()
    return {"ok": r.ok, "checked": r.checked, "broken_at": r.broken_at, "reason": r.reason}


@app.get("/reports/portfolio", operation_id="GetPortfolioHealth", tags=["reporting"], dependencies=protected)
def portfolio(svc: Svc, _user: User) -> dict[str, Any]:
    from app.reporting.portfolio import compute_metrics

    return compute_metrics(svc.list_requests(), svc.tk.doa).as_dict()


@app.post("/telemetry/scan", operation_id="ScanTelemetry", tags=["telemetry"], dependencies=protected)
def scan_telemetry(svc: Svc, user: User, open_requests: bool = False) -> dict[str, Any]:
    from app.telemetry.anomaly import detect
    from app.telemetry.trigger import RESPONSIBLE_ENGINEER, alert_to_request, load_telemetry

    if "admin" not in user.roles and "reviewer" not in user.roles:
        raise HTTPException(status_code=403, detail="reviewer or admin role required")
    _, alerts = detect(load_telemetry(svc.tk.settings.synthetic_dir / "telemetry.csv"))
    opened = []
    if open_requests:
        opened = [svc.open_from_telemetry(alert_to_request(a), RESPONSIBLE_ENGINEER).id for a in alerts]
    return {"alerts": [a.summary for a in alerts], "opened_requests": opened}
