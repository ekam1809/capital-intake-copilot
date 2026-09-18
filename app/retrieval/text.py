"""Text utilities shared by retrieval, the offline LLM and guardrails."""

from __future__ import annotations

import re

STOPWORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "been",
        "but",
        "by",
        "can",
        "could",
        "did",
        "do",
        "does",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "our",
        "over",
        "per",
        "should",
        "so",
        "such",
        "than",
        "that",
        "the",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "to",
        "under",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "about",
        "after",
        "all",
        "also",
        "any",
        "before",
        "between",
        "both",
        "each",
        "few",
        "more",
        "most",
        "other",
        "same",
        "some",
        "very",
        "via",
        "upon",
        "within",
        "without",
        "just",
        "only",
        "own",
        "not",
        "no",
        "nor",
        "too",
        "s",
        "t",
        "me",
        "my",
        "he",
        "she",
        "his",
        "her",
        "us",
        "am",
        "being",
        "been",
        "having",
        "doing",
        "until",
        "against",
        "during",
        "above",
        "below",
        "up",
        "down",
        "out",
        "off",
        "again",
        "further",
        "once",
        "here",
        "further",
        "tell",
        "show",
        "give",
        "list",
        "please",
        "describe",
        "explain",
    ]
)

_TOKEN = re.compile(r"[a-z0-9]+(?:[.\-][a-z0-9]+)*")
_SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'(\[])")
CITATION_RE = re.compile(r"\[([A-Z][A-Z0-9]*-[A-Za-z0-9\-]+#\d+)\]")


def stem(token: str) -> str:
    """Very light suffix stripping (enough to match 'compressors'/'compressor')."""
    if token.isdigit() or len(token) <= 4:
        return token
    for suffix in ("ations", "ation", "ings", "ing", "ies", "ed", "es", "s"):
        if token.endswith(suffix) and len(token) - len(suffix) >= 4:
            return token[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return token


def tokenize(text: str) -> list[str]:
    return _TOKEN.findall(text.lower())


_NUMBERED = frozenset({"station", "unit", "segment", "condition", "class", "option", "nps", "level"})


def content_tokens(text: str) -> list[str]:
    """Lower-cased, stop-word-free, lightly stemmed tokens.

    Numbered identifiers also yield a compound token ("station 7" → "station7") so that
    "Station 7 Unit 1" does not match "Station 3 Unit 1" equally well.
    """
    raw = tokenize(text)
    out: list[str] = []
    for i, t in enumerate(raw):
        if t in STOPWORDS:
            continue
        if t in _NUMBERED and i + 1 < len(raw) and raw[i + 1].isdigit():
            out.append(f"{t}{raw[i + 1]}")
        if len(t) > 1:
            out.append(stem(t))
    return out


def split_sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    return [s.strip() for s in _SENT_SPLIT.split(text) if s.strip()]


def strip_citations(text: str) -> str:
    return CITATION_RE.sub("", text).strip()


def extract_citations(text: str) -> list[str]:
    return CITATION_RE.findall(text)
