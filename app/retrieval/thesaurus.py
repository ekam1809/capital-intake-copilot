"""Small domain thesaurus for query expansion (capital projects / pipeline operations).

Maps a stemmed query token to related stemmed tokens that documents tend to use. Used by
the offline answer selector (and available to retrievers) to bridge vocabulary gaps such
as "under budget" ↔ "savings" or "incident" ↔ "trip/alarm/leak".
"""

from __future__ import annotations

from collections.abc import Iterable

from app.retrieval.text import content_tokens

_GROUPS: list[tuple[str, str]] = [
    ("budget", "cost estimate savings overrun under over"),
    ("cheaper", "savings lower under prices"),
    ("expensive", "overrun over added additional"),
    ("caus", "driven because due found revealed came cause"),
    ("cause", "driven because due found revealed came caus"),
    ("incident", "trip tripped alarm alarmed leak release released event failed"),
    ("leak", "release gas seal detector"),
    ("recommend", "recommendation should recommends"),
    ("require", "requires must condition"),
    ("longer", "late downtime outage weeks delay"),
    ("delay", "late downtime outage weeks"),
    ("add", "add additional fourth new"),
    ("occurr", "event tripped alarmed failed released"),
]

THESAURUS: dict[str, set[str]] = {}
for head, related in _GROUPS:
    key = content_tokens(head)[0] if content_tokens(head) else head
    THESAURUS.setdefault(key, set()).update(content_tokens(related))


def expand(tokens: Iterable[str]) -> set[str]:
    """Related tokens for the given (stemmed) query tokens, excluding the tokens themselves."""
    toks = set(tokens)
    out: set[str] = set()
    for t in toks:
        out |= THESAURUS.get(t, set())
    return out - toks
