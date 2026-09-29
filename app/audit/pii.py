"""PII redaction applied to everything written to the audit log and application logs."""

from __future__ import annotations

import re
from typing import Any

_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("EMAIL", re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")),
    ("PHONE", re.compile(r"(?<!\d)(?:\+?1[\s.-]?)?\(?\d{3}\)?[\s.-]\d{3}[\s.-]\d{4}(?!\d)")),
    ("SIN", re.compile(r"(?<!\d)\d{3}[- ]\d{3}[- ]\d{3}(?![\d-])")),
    ("CARD", re.compile(r"(?<!\d)(?:\d[ -]?){13,16}(?!\d)")),
]


def _luhn_ok(candidate: str) -> bool:
    digits = [int(c) for c in candidate if c.isdigit()]
    if not 13 <= len(digits) <= 16:
        return False
    total = 0
    for i, d in enumerate(reversed(digits)):
        if i % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact(text: str) -> str:
    """Replace emails, phone numbers, SIN-like numbers and Luhn-valid card numbers."""
    for label, pattern in _PATTERNS:
        if label == "CARD":
            text = pattern.sub(lambda m: "[REDACTED:CARD]" if _luhn_ok(m.group()) else m.group(), text)
        else:
            text = pattern.sub(f"[REDACTED:{label}]", text)
    return text


def redact_obj(value: Any) -> Any:
    """Recursively redact strings inside dicts/lists."""
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: redact_obj(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_obj(v) for v in value]
    return value
