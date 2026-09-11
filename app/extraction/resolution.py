"""Duplicate resolution with fuzzy matching.

Uses ``rapidfuzz`` when installed and falls back to :mod:`difflib` otherwise. Names are
normalized (case, punctuation, legal suffixes) before comparison, and gazetteer
canonicals always win as the cluster representative.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from difflib import SequenceMatcher

try:  # pragma: no cover - optional dependency
    from rapidfuzz import fuzz as _rf_fuzz

    def _ratio(a: str, b: str) -> float:
        return _rf_fuzz.token_sort_ratio(a, b) / 100.0

    FUZZY_BACKEND = "rapidfuzz"
except ImportError:  # pragma: no cover - exercised implicitly when rapidfuzz is absent

    def _ratio(a: str, b: str) -> float:
        a_sorted = " ".join(sorted(a.split()))
        b_sorted = " ".join(sorted(b.split()))
        return SequenceMatcher(None, a_sorted, b_sorted).ratio()

    FUZZY_BACKEND = "difflib"

_LEGAL = re.compile(r"\b(ltd|inc|limited|corp|corporation|lp|l p|co|company)\b")


def normalize_name(name: str) -> str:
    s = name.lower().replace("&", " and ")
    s = re.sub(r"[^\w\s]", " ", s)
    s = _LEGAL.sub(" ", s)
    s = re.sub(r"\bsaint\b", "st", s)
    s = re.sub(r"\bpipeline\b", "pipelines", s)
    return re.sub(r"\s+", " ", s).strip()


def similarity(a: str, b: str) -> float:
    na, nb = normalize_name(a), normalize_name(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return _ratio(na, nb)


def resolve_names(
    names: Iterable[str], preferred: Iterable[str] = (), threshold: float = 0.88
) -> dict[str, str]:
    """Map each name to a cluster representative.

    ``preferred`` names (e.g. gazetteer canonicals) become representatives when matched.
    Greedy single-link clustering is fine at this scale (hundreds of names).
    """
    preferred_list = list(dict.fromkeys(preferred))
    reps: list[str] = list(preferred_list)
    mapping: dict[str, str] = {}
    for name in sorted(set(names), key=lambda n: (-len(n), n)):
        best, best_score = None, 0.0
        for rep in reps:
            score = similarity(name, rep)
            if score > best_score:
                best, best_score = rep, score
        if best is not None and best_score >= threshold:
            mapping[name] = best
        else:
            reps.append(name)
            mapping[name] = name
    return mapping
