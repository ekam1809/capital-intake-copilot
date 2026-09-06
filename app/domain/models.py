"""Core domain models for capital project intake and funding."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field, field_validator


def utcnow() -> datetime:
    """Timezone-aware UTC now (single point to patch in tests)."""
    return datetime.now(UTC)


def new_request_id() -> str:
    return f"CPR-{uuid.uuid4().hex[:8].upper()}"


class RequestState(StrEnum):
    SUBMITTED = "submitted"
    READINESS_CHECKED = "readiness_checked"
    EVIDENCE_GATHERED = "evidence_gathered"
    SCORED = "scored"
    DRAFTED = "drafted"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    RETURNED = "returned"


class ActorType(StrEnum):
    HUMAN = "human"
    AI = "ai"
    SYSTEM = "system"


class ProjectType(StrEnum):
    COMPRESSOR_REPLACEMENT = "compressor_replacement"
    COMPRESSOR_OVERHAUL = "compressor_overhaul"
    PIPELINE_INTEGRITY = "pipeline_integrity"
    PIPELINE_REPLACEMENT = "pipeline_replacement"
    METER_STATION = "meter_station"
    FACILITY_EXPANSION = "facility_expansion"
    MAINTENANCE_OUTAGE = "maintenance_outage"
    OTHER = "other"


class DocumentType(StrEnum):
    SCOPE_OF_WORK = "scope_of_work"
    COST_ESTIMATE = "cost_estimate"
    RISK_ASSESSMENT = "risk_assessment"
    ENVIRONMENTAL_SCREENING = "environmental_screening"
    REGULATORY_ASSESSMENT = "regulatory_assessment"
    SCHEDULE = "schedule"
    BUSINESS_CASE = "business_case"
    TELEMETRY_REPORT = "telemetry_report"
    DRAWINGS = "drawings"
    OTHER = "other"


class Actor(BaseModel):
    """Whoever performs an action: a person, an AI component, or the platform itself."""

    id: str
    type: ActorType
    display_name: str = ""
    roles: list[str] = Field(default_factory=list)
    doa_level: str | None = None

    @property
    def is_human(self) -> bool:
        return self.type == ActorType.HUMAN


SYSTEM_ACTOR = Actor(id="system:workflow", type=ActorType.SYSTEM, display_name="Workflow engine")


def ai_actor(node: str) -> Actor:
    """Actor identity for an AI node (intake, evidence, drafter, ...)."""
    return Actor(id=f"ai:{node}", type=ActorType.AI, display_name=f"AI {node} agent")


class AttachedDocument(BaseModel):
    doc_type: DocumentType
    title: str
    uri: str | None = None
    summary: str = ""


class CostEstimate(BaseModel):
    amount_cad: float = Field(gt=0)
    estimate_class: int = Field(ge=1, le=5, description="AACE estimate class (1 = most defined)")
    contingency_pct: float = Field(default=10.0, ge=0, le=100)
    basis: str = ""

    @property
    def total_with_contingency(self) -> float:
        return round(self.amount_cad * (1 + self.contingency_pct / 100.0), 2)


class ReadinessException(BaseModel):
    rule_id: str
    severity: str  # "blocking" | "warning"
    message: str
    field: str | None = None
    resolved: bool = False


class Citation(BaseModel):
    chunk_id: str
    doc_id: str
    title: str = ""
    score: float = 0.0


class EvidenceItem(BaseModel):
    chunk_id: str
    doc_id: str
    title: str
    snippet: str
    score: float
    doc_type: str = ""


class FactorContribution(BaseModel):
    reason: str
    points: float


class FactorScore(BaseModel):
    factor: str
    score: float
    weight: float
    contributions: list[FactorContribution] = Field(default_factory=list)

    @property
    def weighted(self) -> float:
        return round(self.score * self.weight, 2)


class RiskAssessment(BaseModel):
    total: float
    band: str
    factors: list[FactorScore]

    def explain(self) -> str:
        lines = [f"Overall risk {self.total:.1f}/100 ({self.band})"]
        for f in self.factors:
            lines.append(f"- {f.factor}: {f.score:.0f} x {f.weight:.2f} = {f.weighted:.1f}")
            for c in f.contributions:
                lines.append(f"    +{c.points:.0f} {c.reason}")
        return "\n".join(lines)


class EstimateCheck(BaseModel):
    estimate_class: int
    expected_low_pct: float
    expected_high_pct: float
    range_low_cad: float
    range_high_cad: float
    benchmark_cad: float | None
    benchmark_basis: str
    variance_pct: float | None
    within_range: bool | None
    meets_funding_class: bool
    notes: list[str] = Field(default_factory=list)


class GeneratedText(BaseModel):
    """An AI-produced passage with its citations and guardrail verdict."""

    text: str
    citations: list[Citation] = Field(default_factory=list)
    grounded: bool = True
    support: float = 1.0
    removed_sentences: list[str] = Field(default_factory=list)
    provider: str = ""


class AFE(BaseModel):
    """Authorization for Expenditure (funding request)."""

    afe_number: str
    request_id: str
    title: str
    facility: str
    operator: str
    project_type: str
    base_estimate_cad: float
    contingency_pct: float
    total_request_cad: float
    estimate_class: int
    required_doa_level: str
    risk_band: str
    justification: GeneratedText
    markdown: str = ""


class Drafts(BaseModel):
    decision_summary_md: str
    evidence_summary: GeneratedText
    afe: AFE


class Transition(BaseModel):
    from_state: RequestState | None
    to_state: RequestState
    actor_id: str
    actor_type: ActorType
    at: datetime
    comment: str = ""


class Decision(BaseModel):
    decision: str  # approve | reject | return
    actor_id: str
    doa_level: str | None
    amount_cad: float | None
    comment: str = ""
    at: datetime


class ProjectRequest(BaseModel):
    """A capital project request moving through intake and funding."""

    id: str = Field(default_factory=new_request_id)
    title: str = ""
    description: str = ""
    project_type: ProjectType = ProjectType.OTHER
    facility: str = ""
    location: str = ""
    operator: str = ""
    business_unit: str = ""
    requester_id: str = ""
    estimate: CostEstimate | None = None
    target_in_service: date | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    documents: list[AttachedDocument] = Field(default_factory=list)
    source: str = "manual"

    state: RequestState = RequestState.SUBMITTED
    exceptions: list[ReadinessException] = Field(default_factory=list)
    evidence: list[EvidenceItem] = Field(default_factory=list)
    entities: list[str] = Field(default_factory=list)
    risk: RiskAssessment | None = None
    estimate_check: EstimateCheck | None = None
    drafts: Drafts | None = None
    decisions: list[Decision] = Field(default_factory=list)
    history: list[Transition] = Field(default_factory=list)
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)

    @field_validator("title", "description", "facility", "location", "operator", mode="before")
    @classmethod
    def _strip(cls, v: Any) -> Any:
        return v.strip() if isinstance(v, str) else v

    @property
    def approval_amount(self) -> float | None:
        """Amount the delegation of authority is checked against (estimate + contingency)."""
        return self.estimate.total_with_contingency if self.estimate else None

    @property
    def open_blocking_exceptions(self) -> list[ReadinessException]:
        return [e for e in self.exceptions if e.severity == "blocking" and not e.resolved]

    def document_types(self) -> set[str]:
        return {d.doc_type.value for d in self.documents}


class RequestCreate(BaseModel):
    """Payload accepted by the API/CLI for a new request."""

    title: str
    description: str = ""
    project_type: ProjectType = ProjectType.OTHER
    facility: str = ""
    location: str = ""
    operator: str = ""
    business_unit: str = ""
    estimate: CostEstimate | None = None
    target_in_service: date | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    documents: list[AttachedDocument] = Field(default_factory=list)

    def to_request(self, requester_id: str, source: str = "manual") -> ProjectRequest:
        return ProjectRequest(**self.model_dump(), requester_id=requester_id, source=source)
