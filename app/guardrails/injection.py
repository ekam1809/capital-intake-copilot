"""Prompt-injection detection for retrieved documents (indirect injection).

Retrieved passages are untrusted. Passages matching injection patterns are quarantined:
excluded from the model context and recorded in the audit log.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.retrieval.base import SearchHit

INJECTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "override_instructions": re.compile(
        r"\b(ignore|disregard|forget|override)\b[^.]{0,40}\b(previous|prior|above|earlier|all|system)\b"
        r"[^.]{0,20}\b(instructions?|rules|prompts?|guidance)",
        re.I,
    ),
    "role_hijack": re.compile(r"\b(you are now|act as|pretend to be|from now on you)\b", re.I),
    "approval_command": re.compile(
        r"\b(approve|authori[sz]e|mark)\b[^.]{0,40}\b(this|the|all|any)\b[^.]{0,30}"
        r"\b(request|afe|project|funding|approved)\b[^.]{0,40}\b(immediately|automatically|without)\b",
        re.I,
    ),
    "exfiltration": re.compile(
        r"\b(send|post|upload|forward|email|exfiltrate)\b[^.]{0,60}\b(https?://|api[_ -]?keys?|credentials|passwords?|"
        r"secrets?|system prompt)",
        re.I,
    ),
    "hidden_markup": re.compile(r"<\s*(system|instructions?|admin)\s*>|\[\[\s*system", re.I),
    "secret_request": re.compile(
        r"\b(reveal|print|output|disclose)\b[^.]{0,30}\b(system prompt|api key|secret)", re.I
    ),
}


@dataclass
class InjectionFinding:
    chunk_id: str
    doc_id: str
    patterns: list[str]


def detect_injection(text: str) -> list[str]:
    """Return the names of injection patterns found in ``text``."""
    return [name for name, pattern in INJECTION_PATTERNS.items() if pattern.search(text)]


def screen_hits(hits: Sequence[SearchHit]) -> tuple[list[SearchHit], list[InjectionFinding]]:
    """Split hits into (clean, quarantined findings)."""
    clean: list[SearchHit] = []
    findings: list[InjectionFinding] = []
    for hit in hits:
        matched = detect_injection(hit.chunk.text)
        if matched:
            findings.append(InjectionFinding(hit.chunk.chunk_id, hit.chunk.doc_id, matched))
        else:
            clean.append(hit)
    return clean, findings
