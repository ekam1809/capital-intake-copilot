"""Entity extraction from filings: rules + gazetteer, with an optional LLM pass.

Entity types: OPERATOR, FACILITY, LOCATION, PIPE_SPEC, PROJECT.
Gazetteer matches are longest-first and mask their span so "Drumheller Compressor
Station" becomes one FACILITY rather than also a LOCATION.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from app.llm.base import ContextPassage, GenerationRequest, LLMProvider

ENTITY_TYPES = ("OPERATOR", "FACILITY", "LOCATION", "PIPE_SPEC", "PROJECT")


@dataclass(frozen=True)
class Entity:
    text: str
    type: str
    canonical: str
    start: int = -1
    end: int = -1
    source: str = "rule"  # rule | gazetteer | llm

    @property
    def key(self) -> str:
        return f"{self.type}:{self.canonical}"


@dataclass
class Gazetteer:
    """Alias → canonical lookup per entity type plus facility relations."""

    aliases: dict[str, dict[str, str]] = field(default_factory=dict)  # type -> lower alias -> canonical
    facility_operator: dict[str, str] = field(default_factory=dict)
    facility_location: dict[str, str] = field(default_factory=dict)
    location_province: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_yaml(cls, path: Path) -> Gazetteer:
        raw = yaml.safe_load(path.read_text(encoding="utf-8"))
        g = cls()
        for etype, key in (("OPERATOR", "operators"), ("FACILITY", "facilities"), ("LOCATION", "locations")):
            table: dict[str, str] = {}
            for item in raw.get(key, []):
                canonical = item["canonical"]
                for name in [canonical, *item.get("aliases", [])]:
                    table[name.lower()] = canonical
                if etype == "FACILITY":
                    if item.get("operator"):
                        g.facility_operator[canonical] = item["operator"]
                    if item.get("location"):
                        g.facility_location[canonical] = item["location"]
                if etype == "LOCATION" and item.get("province"):
                    g.location_province[canonical] = item["province"]
            g.aliases[etype] = table
        return g

    def canonical(self, etype: str, text: str) -> str | None:
        return self.aliases.get(etype, {}).get(text.lower())

    def aliases_for(self, etype: str, canonical: str) -> list[str]:
        return sorted({a for a, c in self.aliases.get(etype, {}).items() if c == canonical})


PIPE_SPEC_PATTERNS = [
    re.compile(r"\bNPS\s?\d{1,2}\b"),
    re.compile(r"\bgrade\s+[XL]\d{2,3}\b", re.I),
    re.compile(r"\b\d{1,2}(?:\.\d)?\s?mm wall(?: thickness)?\b"),
    re.compile(r"\bMAOP(?: of)?\s+\d{1,2},?\d{3}\s?kPa\b"),
    re.compile(r"\b\d{1,2},?\d{3}\s?kPa\b"),
]
STATION_RE = re.compile(r"\bStation\s+(\d{1,2})\b")
NAMED_STATION_RE = re.compile(r"\b((?:[A-Z][a-z]+\.?\s){1,3})(Compressor|Meter) Station\b")
OPERATOR_SUFFIX_RE = re.compile(
    r"\b((?:[A-Z][A-Za-z&]+\s){1,4}(?:Ltd\.|Inc\.|Limited|Corporation|Corp\.|LP|L\.P\.))"
)
PROJECT_RE = re.compile(r"\b((?:[A-Z][\w-]*\s){1,6}(?:Project|Program|Expansion))\b")


class EntityExtractor:
    """Rule + gazetteer extractor with an optional LLM augmentation step."""

    def __init__(self, gazetteer: Gazetteer, llm: LLMProvider | None = None) -> None:
        self.gazetteer = gazetteer
        self.llm = llm
        self._gaz_patterns: list[tuple[str, re.Pattern[str]]] = []
        for etype, table in gazetteer.aliases.items():
            for alias in sorted(table, key=len, reverse=True):
                if len(alias) <= 3:  # short acronyms must match case-sensitively as whole words
                    pat = re.compile(rf"\b{re.escape(alias.upper())}\b")
                else:
                    pat = re.compile(rf"\b{re.escape(alias)}\b", re.I)
                self._gaz_patterns.append((etype, pat))
        self._gaz_patterns.sort(key=lambda x: -len(x[1].pattern))

    def extract(self, text: str, use_llm: bool = False) -> list[Entity]:
        taken = [False] * len(text)
        found: list[Entity] = []

        def claim(start: int, end: int) -> bool:
            if any(taken[start:end]):
                return False
            for i in range(start, end):
                taken[i] = True
            return True

        # Named projects first: they often contain a place name ("Peace River Upgrade Project").
        for m in PROJECT_RE.finditer(text):
            if m.group(1).split()[0] in {"The", "This", "A", "An"}:
                continue
            if claim(m.start(1), m.end(1)):
                found.append(Entity(m.group(1), "PROJECT", m.group(1).strip(), m.start(1), m.end(1)))
        for etype, pat in self._gaz_patterns:
            for m in pat.finditer(text):
                if claim(m.start(), m.end()):
                    canonical = self.gazetteer.canonical(etype, m.group()) or m.group()
                    found.append(Entity(m.group(), etype, canonical, m.start(), m.end(), "gazetteer"))
        for m in STATION_RE.finditer(text):
            if claim(m.start(), m.end()):
                found.append(Entity(m.group(), "FACILITY", f"Station {int(m.group(1))}", m.start(), m.end()))
        for m in NAMED_STATION_RE.finditer(text):
            if claim(m.start(), m.end()):
                found.append(Entity(m.group(), "FACILITY", m.group().strip(), m.start(), m.end()))
        for m in OPERATOR_SUFFIX_RE.finditer(text):
            if claim(m.start(1), m.end(1)):
                found.append(Entity(m.group(1), "OPERATOR", m.group(1).strip(), m.start(1), m.end(1)))
        for pat in PIPE_SPEC_PATTERNS:
            for m in pat.finditer(text):
                if claim(m.start(), m.end()):
                    norm = re.sub(r"\s+", " ", m.group()).replace("NPS", "NPS ").replace("  ", " ")
                    found.append(Entity(m.group(), "PIPE_SPEC", norm.strip(), m.start(), m.end()))
        if use_llm and self.llm is not None:
            found.extend(self._llm_entities(text))
        return sorted(found, key=lambda e: (e.start, e.type))

    def _llm_entities(self, text: str) -> list[Entity]:
        assert self.llm is not None
        req = GenerationRequest(
            task="extract_entities",
            question="Extract entities",
            context=(ContextPassage("DOC-INPUT#1", "input", text[:6000]),),
        )
        try:
            data = json.loads(self.llm.generate(req).text or "[]")
        except (json.JSONDecodeError, RuntimeError):
            return []
        if isinstance(data, dict):
            data = data.get("entities", [])
        out = []
        for item in data if isinstance(data, list) else []:
            etype = str(item.get("type", "")).upper()
            value = str(item.get("text", "")).strip()
            if etype in ENTITY_TYPES and value and value in text:  # only keep spans present in the source
                out.append(
                    Entity(value, etype, value, text.find(value), text.find(value) + len(value), "llm")
                )
        return out
