"""Deterministic, extractive offline provider.

It honours the same contract as a real model (cited sentences, refusal token when no
evidence) by selecting the passage sentences most relevant to the question and
appending their chunk ids. It never invents text, so demos, tests and evals are
reproducible with no keys or network.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter

from app.llm.base import INSUFFICIENT_EVIDENCE, GenerationRequest, GenerationResult
from app.retrieval.text import content_tokens, split_sentences
from app.retrieval.thesaurus import expand


class OfflineProvider:
    name = "offline"
    model = "extractive-v1"

    def __init__(self, min_overlap: int = 1) -> None:
        self.min_overlap = min_overlap

    def generate(self, request: GenerationRequest) -> GenerationResult:
        # Entity extraction offline is handled by rules + gazetteer, so the model returns an empty list.
        text = json.dumps([]) if request.task == "extract_entities" else self._extract(request)
        return GenerationResult(
            text=text, provider=self.name, model=self.model, prompt_fingerprint=request.fingerprint()
        )

    def _extract(self, request: GenerationRequest) -> str:
        """Pick the passage sentences that best answer the question.

        Query terms are split into *entity* terms (numbered identifiers such as "station7",
        proper nouns) and *aspect* terms (what is being asked: "cost", "cause", ...). Entity
        terms mainly decide which passages are relevant; aspect terms decide which sentences.
        """
        question = f"{request.question} {request.instruction}"
        query_terms = Counter(content_tokens(question))
        if not query_terms or not request.context:
            return INSUFFICIENT_EVIDENCE
        entity_terms = _entity_terms(question)
        aspect_terms = [t for t in query_terms if t not in entity_terms]
        related_terms = expand(aspect_terms) - set(query_terms)
        causal = bool(_CAUSAL_Q.search(question))
        n_passages = len(request.context)
        units: list[tuple[int, int, str, str, set[str], set[str], set[str]]] = []
        for p_idx, passage in enumerate(request.context):
            heading, body = "", passage.text
            if ": " in passage.text[:80]:
                heading, body = passage.text.split(": ", 1)
            passage_tokens = set(content_tokens(f"{passage.title} {passage.text}"))
            heading_tokens = set(content_tokens(heading))
            for s_idx, sentence in enumerate(split_sentences(body)):
                units.append(
                    (
                        p_idx,
                        s_idx,
                        sentence,
                        passage.chunk_id,
                        set(content_tokens(sentence)),
                        passage_tokens,
                        heading_tokens,
                    )
                )
        if not units:
            return INSUFFICIENT_EVIDENCE
        # Inverse "sentence frequency" so rare query terms (e.g. "overrun") outweigh common ones.
        df: Counter[str] = Counter()
        for unit in units:
            df.update(unit[4])
        idf = {t: math.log(1 + len(units) / (1 + df[t])) for t in set(query_terms) | related_terms}

        candidates: list[tuple[float, int, int, str, str]] = []
        for p_idx, s_idx, sentence, cid, tokens, passage_tokens, heading_tokens in units:
            matched_aspect = [t for t in aspect_terms if t in tokens]
            matched_related = [t for t in related_terms if t in tokens]
            matched_entity = [t for t in entity_terms if t in tokens]
            if len(tokens) < 4 or (aspect_terms and not (matched_aspect or matched_related)):
                continue
            if not (matched_aspect or matched_related or matched_entity):
                continue
            # Entity terms only count at passage level (entity_fit); within a sentence they would
            # favour boilerplate like "The Station 7 Unit 1 project at Station 7 was completed".
            lexical = (
                sum(idf[t] for t in matched_aspect) + 0.6 * sum(idf[t] for t in matched_related)
            ) / len(tokens) ** 0.3
            # A section heading that names the asked aspect ("Cause", "Cost performance") is a strong cue.
            heading_hits = heading_tokens & (set(aspect_terms) | related_terms)
            lexical += min(1.2, 0.6 * len(heading_hits))
            if not aspect_terms:
                lexical = sum(idf[t] for t in matched_entity) / len(tokens) ** 0.3
            entity_fit = (
                sum(1 for t in entity_terms if t in passage_tokens) / len(entity_terms)
                if entity_terms
                else 0.5
            )
            score = lexical + 1.5 * entity_fit + 0.3 * (n_passages - p_idx) / n_passages
            if causal and _CAUSAL_A.search(sentence):
                score += 1.0
            candidates.append((score, p_idx, s_idx, sentence, cid))
        if not candidates:
            return INSUFFICIENT_EVIDENCE
        candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
        top = candidates[0][0]
        chosen: list[tuple[int, int, str, str]] = []
        seen: set[str] = set()
        for score, p_idx, s_idx, sentence, cid in candidates:
            if score < 0.6 * top:
                break
            key = sentence.lower()
            if key in seen:
                continue
            seen.add(key)
            chosen.append((p_idx, s_idx, sentence, cid))
            if len(chosen) >= request.max_sentences:
                break
        out = []
        for _, _, sentence, cid in chosen:
            s = sentence.rstrip()
            if s.endswith("."):
                s = s[:-1]
            out.append(f"{s} [{cid}].")
        return " ".join(out)


_CAUSAL_Q = re.compile(r"\b(why|cause[sd]?|reason|driven|root cause|what led)\b", re.I)
_CAUSAL_A = re.compile(
    r"\b(because|caused|due to|driven by|came from|found|revealed|resulted|after|cause was|savings came)\b",
    re.I,
)
_PROPER = re.compile(r"(?<!^)(?<![.?!]\s)\b([A-Z][a-z]+(?:\s[A-Z][a-z]+)*)")


def _entity_terms(question: str) -> set[str]:
    """Numbered identifiers plus capitalised (non sentence-initial) words in the question."""
    terms = {t for t in content_tokens(question) if any(ch.isdigit() for ch in t) and not t.isdigit()}
    for m in _PROPER.finditer(question):
        terms.update(content_tokens(m.group(1)))
    return terms - {"what", "when", "how", "which", "who"}
