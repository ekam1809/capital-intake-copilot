"""Groundedness guardrail: every generated sentence must cite a passage that supports it.

Support is measured as the share of a sentence's content tokens that appear in the
cited passage(s). Sentences with no valid citation, or support below the threshold,
are rejected; the caller may regenerate once in strict mode and then drop whatever is
still unsupported.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from app.llm.base import INSUFFICIENT_EVIDENCE
from app.retrieval.text import content_tokens, extract_citations, split_sentences, strip_citations


@dataclass
class SentenceVerdict:
    sentence: str
    citations: list[str]
    valid_citations: list[str]
    support: float
    grounded: bool
    reason: str = ""


@dataclass
class GroundingReport:
    verdicts: list[SentenceVerdict] = field(default_factory=list)
    insufficient_evidence: bool = False

    @property
    def all_grounded(self) -> bool:
        return bool(self.verdicts) and all(v.grounded for v in self.verdicts)

    @property
    def citation_coverage(self) -> float:
        """Share of sentences carrying at least one valid citation."""
        if not self.verdicts:
            return 0.0
        return sum(1 for v in self.verdicts if v.valid_citations) / len(self.verdicts)

    @property
    def mean_support(self) -> float:
        if not self.verdicts:
            return 0.0
        return sum(v.support for v in self.verdicts) / len(self.verdicts)

    @property
    def grounded_text(self) -> str:
        return " ".join(v.sentence for v in self.verdicts if v.grounded)

    @property
    def rejected(self) -> list[str]:
        return [v.sentence for v in self.verdicts if not v.grounded]

    @property
    def cited_chunk_ids(self) -> list[str]:
        seen: list[str] = []
        for v in self.verdicts:
            if v.grounded:
                for c in v.valid_citations:
                    if c not in seen:
                        seen.append(c)
        return seen


def support_score(sentence: str, sources: list[str]) -> float:
    claim = set(content_tokens(strip_citations(sentence)))
    if not claim:
        return 0.0
    source_tokens: set[str] = set()
    for s in sources:
        source_tokens.update(content_tokens(s))
    return len(claim & source_tokens) / len(claim)


def check_groundedness(text: str, context: Mapping[str, str], threshold: float = 0.5) -> GroundingReport:
    """Evaluate every sentence of ``text`` against the passages in ``context`` (chunk_id → text)."""
    report = GroundingReport()
    if text.strip() == INSUFFICIENT_EVIDENCE:
        report.insufficient_evidence = True
        return report
    for sentence in split_sentences(text):
        if not strip_citations(sentence).strip(" ."):
            continue
        cites = extract_citations(sentence)
        valid = [c for c in cites if c in context]
        if not cites:
            report.verdicts.append(SentenceVerdict(sentence, [], [], 0.0, False, "no citation"))
            continue
        if not valid:
            report.verdicts.append(
                SentenceVerdict(sentence, cites, [], 0.0, False, "citation not in context")
            )
            continue
        score = support_score(sentence, [context[c] for c in valid])
        ok = score >= threshold
        report.verdicts.append(
            SentenceVerdict(sentence, cites, valid, round(score, 3), ok, "" if ok else "low support")
        )
    return report


def enforce_groundedness(
    generate: Callable[[bool], str],
    context: Mapping[str, str],
    threshold: float = 0.5,
) -> tuple[GroundingReport, int]:
    """Generate, check, regenerate once in strict mode if needed, then keep only grounded sentences.

    ``generate(strict)`` returns model text. Returns the final report and attempts used.
    """
    report = check_groundedness(generate(False), context, threshold)
    if report.insufficient_evidence or report.all_grounded:
        return report, 1
    retry = check_groundedness(generate(True), context, threshold)
    best = retry if retry.citation_coverage >= report.citation_coverage else report
    return best, 2
