"""Shared pipeline state passed between agent nodes (LangGraph-compatible)."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.domain.models import GeneratedText, ProjectRequest


class TraceEvent(BaseModel):
    node: str
    actor: str
    summary: str
    details: dict[str, Any] = Field(default_factory=dict)


class EvidenceSection(BaseModel):
    topic: str
    question: str
    text: GeneratedText


class PipelineState(BaseModel):
    """State for one run of the intake → approval-ready pipeline."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request: ProjectRequest
    trace: list[TraceEvent] = Field(default_factory=list)
    readiness_passed: bool | None = None
    evidence_sections: list[EvidenceSection] = Field(default_factory=list)
    quarantined_chunks: list[str] = Field(default_factory=list)
    context_texts: dict[str, str] = Field(default_factory=dict)
    kg_entities: list[str] = Field(default_factory=list)
    draft_attempts: int = 0
    guardrail_passed: bool | None = None
    guardrail_issues: list[str] = Field(default_factory=list)
    halted: bool = False
    halt_reason: str = ""
