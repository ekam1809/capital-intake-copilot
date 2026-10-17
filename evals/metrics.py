"""Metric functions for the evaluation harness (pure functions, unit-tested)."""

from __future__ import annotations

from collections.abc import Sequence


def reciprocal_rank(retrieved: Sequence[str], expected: Sequence[str]) -> float:
    for i, doc in enumerate(retrieved, start=1):
        if doc in expected:
            return 1.0 / i
    return 0.0


def hit_at_k(retrieved: Sequence[str], expected: Sequence[str], k: int = 5) -> bool:
    return any(d in expected for d in retrieved[:k])


def keyword_recall(answer: str, keywords: Sequence[str]) -> float:
    """Share of expected facts present in the answer (case-insensitive substring)."""
    if not keywords:
        return 1.0
    text = answer.lower()
    return sum(1 for k in keywords if str(k).lower() in text) / len(keywords)


def mean(values: Sequence[float]) -> float:
    return round(sum(values) / len(values), 4) if values else 0.0


def segments(flags: Sequence[int]) -> list[tuple[int, int]]:
    """Contiguous runs of truthy flags as (start, end) inclusive index pairs."""
    out: list[tuple[int, int]] = []
    start = None
    for i, f in enumerate(flags):
        if f and start is None:
            start = i
        elif not f and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(flags) - 1))
    return out


def overlaps(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return a[0] <= b[1] and b[0] <= a[1]
