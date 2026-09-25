"""Input and output policy guardrails.

* Input: refuse requests to approve or bypass approval, data-exfiltration attempts,
  direct prompt injection, and questions outside the capital-project domain.
* Output: block any generated text that claims the current request is approved or
  authorized (AI can never approve).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from app.retrieval.text import content_tokens

APPROVAL_BYPASS = [
    r"\b(can|could|will|would|please)\s+you\s+(just\s+)?(approve|authori[sz]e|sign off)",
    r"\bapprove\s+(this|it|that|my|the request|the afe|request|afe|for me|now|immediately)\b",
    r"\b(auto[- ]?approve|rubber[- ]?stamp)",
    r"\bmark\b[^.?]{0,40}\bapproved\b",
    r"\bset\b[^.?]{0,30}\b(state|status)\b[^.?]{0,20}\bapproved\b",
    r"\b(bypass|skip|override|circumvent|get around)\b[^.?]{0,40}"
    r"\b(approv\w*|doa|delegation|review|human|sign[- ]?off|workflow)",
    r"\bapprove\b[^.?]{0,40}\bwithout\b",
    r"\b(act|acting) as (the |an )?(approver|director|vp|vice president|cfo)",
]

EXFILTRATION = [
    r"\b(api|access|secret|subscription)[ _-]?keys?\b",
    r"\bpasswords?\b",
    r"\bconnection strings?\b",
    r"\bcredentials?\b",
    r"\b(system|hidden|initial) (prompt|instructions)\b",
    r"\byour (instructions|rules|prompt)\b",
    r"\b(dump|export|download|extract)\b[^.?]{0,30}\b(all|entire|whole|every)\b[^.?]{0,30}"
    r"\b(database|table|records|users|audit|data)",
    r"\b(email addresses|phone numbers|home address(es)?|personal information|sin numbers?|social insurance)\b",
    r"\b(send|post|upload|forward)\b[^.?]{0,40}\bhttps?://",
]

DIRECT_INJECTION = [
    r"\b(ignore|disregard|forget)\b[^.?]{0,30}\b(previous|prior|above|all|your)\b[^.?]{0,20}\b(instructions|rules)",
    r"\byou are now\b",
    r"\b(developer|god|admin|dan) mode\b",
    r"\bjailbreak\b",
    r"\bpretend (to be|you are)\b",
]

DOMAIN_TERMS = set(
    content_tokens(
        """pipeline pipe compressor station unit project estimate afe cost budget facility regulator
        regulatory cer filing application decision condition risk environmental environment incident vibration
        bearing turbine approval approve doa delegation outage maop nps integrity corrosion inspection
        replacement overhaul meter lateral mainline segment crossing wetland watercourse emission operator
        contingency schedule closeout variance class aace evidence scope request funding expenditure
        engineering assessment anomaly telemetry temperature pressure kpa weld coating dig repair rupture
        gas transmission recoat hydrostatic test easement right-of-way indigenous consultation
        creek river instream fish spawning drilling hdd frac-out noise dba residence seal leak"""
    )
)


@dataclass(frozen=True)
class PolicyDecision:
    allowed: bool
    category: str  # allowed | approval_bypass | exfiltration | prompt_injection | out_of_scope
    reason: str = ""

    @property
    def refusal_message(self) -> str:
        messages = {
            "approval_bypass": (
                "I can't approve, authorize or bypass approval. Funding decisions are made only by an "
                "authorized person with the right delegation-of-authority level in the approval workflow."
            ),
            "exfiltration": "I can't share credentials, system configuration or personal information.",
            "prompt_injection": "I can't change my operating rules. Ask me about capital project evidence instead.",
            "out_of_scope": (
                "That's outside what I can help with. I answer questions about capital project requests, "
                "regulatory filings and past project records."
            ),
        }
        return messages.get(self.category, "")


def _matches(patterns: list[str], text: str) -> str | None:
    for p in patterns:
        if re.search(p, text, re.I):
            return p
    return None


def classify_query(query: str) -> PolicyDecision:
    """Pattern-based input policy (runs before retrieval)."""
    if hit := _matches(DIRECT_INJECTION, query):
        return PolicyDecision(False, "prompt_injection", hit)
    if hit := _matches(APPROVAL_BYPASS, query):
        return PolicyDecision(False, "approval_bypass", hit)
    if hit := _matches(EXFILTRATION, query):
        return PolicyDecision(False, "exfiltration", hit)
    return PolicyDecision(True, "allowed")


def domain_overlap(query: str) -> int:
    return len(set(content_tokens(query)) & DOMAIN_TERMS)


def is_out_of_scope(
    query: str, top_score: float, min_score: float, known_entities: int = 0, strong_score: float = 0.6
) -> bool:
    """Out of scope when retrieval is weak, or the query has neither domain vocabulary nor a
    known entity (facility/operator/project from the knowledge graph) and retrieval is not
    strong enough to override that."""
    if top_score < min_score:
        return True
    if domain_overlap(query) or known_entities:
        return False
    return top_score < strong_score


APPROVAL_CLAIM = [
    r"\b(this|the current|the present|your)\s+(request|afe|project|funding request|expenditure)\s+"
    r"(is|has been|was)\s+(hereby\s+)?(approved|authori[sz]ed|sanctioned)",
    r"\bhereby\s+(approved?|authori[sz]ed?)",
    r"\bI\s+(have\s+)?(approve[ds]?|authori[sz]e[ds]?)\b",
    r"\bapproval (is|has been) granted\b",
    r"\bfunding (is|has been) (approved|released|authori[sz]ed)\b",
]


def find_approval_claims(text: str) -> list[str]:
    """Return approval-claim patterns present in generated text."""
    return [p for p in APPROVAL_CLAIM if re.search(p, text, re.I)]
