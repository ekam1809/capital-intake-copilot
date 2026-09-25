"""Grounded generation: retrieve → screen for injection → generate → enforce citations."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.domain.models import Citation, GeneratedText
from app.guardrails.grounding import GroundingReport, enforce_groundedness
from app.guardrails.injection import InjectionFinding, screen_hits
from app.llm.base import ContextPassage, GenerationRequest, LLMProvider, Task
from app.retrieval.base import Retriever, SearchHit


@dataclass
class GroundedAnswer:
    generated: GeneratedText
    report: GroundingReport
    hits: list[SearchHit]
    quarantined: list[InjectionFinding] = field(default_factory=list)
    attempts: int = 1
    prompt_fingerprint: str = ""

    @property
    def top_score(self) -> float:
        return self.hits[0].score if self.hits else 0.0


def retrieve_screened(
    retriever: Retriever, query: str, k: int, boost_doc_ids: Sequence[str] = ()
) -> tuple[list[SearchHit], list[InjectionFinding]]:
    """Retrieve ``k`` clean hits, over-fetching so quarantined passages don't shrink the context."""
    raw = retriever.search(query, k=k + 3, boost_doc_ids=boost_doc_ids)
    clean, quarantined = screen_hits(raw)
    return clean[:k], quarantined


def generate_grounded(
    llm: LLMProvider,
    question: str,
    hits: Sequence[SearchHit],
    *,
    task: Task = "answer",
    instruction: str = "",
    max_sentences: int = 3,
    threshold: float = 0.5,
    quarantined: Sequence[InjectionFinding] = (),
) -> GroundedAnswer:
    passages = tuple(ContextPassage(h.chunk.chunk_id, h.chunk.title, h.chunk.text) for h in hits)
    context = {p.chunk_id: p.text for p in passages}
    fingerprints: list[str] = []

    def _gen(strict: bool) -> str:
        req = GenerationRequest(
            task=task,
            question=question,
            context=passages,
            instruction=instruction,
            max_sentences=max_sentences,
            strict=strict,
        )
        result = llm.generate(req)
        fingerprints.append(result.prompt_fingerprint)
        return result.text

    report, attempts = enforce_groundedness(_gen, context, threshold)
    by_id = {h.chunk.chunk_id: h for h in hits}
    citations = [
        Citation(chunk_id=c, doc_id=by_id[c].chunk.doc_id, title=by_id[c].chunk.title, score=by_id[c].score)
        for c in report.cited_chunk_ids
    ]
    generated = GeneratedText(
        text=report.grounded_text,
        citations=citations,
        grounded=not report.rejected,
        support=round(report.mean_support, 3),
        removed_sentences=report.rejected,
        provider=getattr(llm, "name", "unknown"),
    )
    return GroundedAnswer(
        generated=generated,
        report=report,
        hits=list(hits),
        quarantined=list(quarantined),
        attempts=attempts,
        prompt_fingerprint=fingerprints[-1] if fingerprints else "",
    )
