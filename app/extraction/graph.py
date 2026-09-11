"""Small knowledge graph (networkx) built from extracted entities.

Nodes: ``doc:<id>`` and ``<TYPE>:<canonical>`` entities. Edges:
``mentions`` (doc → entity), ``co_occurs`` (entity ↔ entity, weighted by shared docs),
``operated_by`` and ``located_in`` (from the gazetteer).

Used to enrich retrieval: entities in a query expand to their aliases and related
facilities, and documents linked to those entities get a score boost.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from itertools import combinations

import networkx as nx

from app.extraction.entities import Entity, EntityExtractor, Gazetteer
from app.extraction.resolution import resolve_names
from app.retrieval.base import SourceDocument


@dataclass
class Enrichment:
    entities: list[str] = field(default_factory=list)
    expansion_terms: list[str] = field(default_factory=list)
    boost_doc_ids: list[str] = field(default_factory=list)


class KnowledgeGraph:
    def __init__(self, extractor: EntityExtractor) -> None:
        self.extractor = extractor
        self.gazetteer: Gazetteer = extractor.gazetteer
        self.g = nx.Graph()
        self.resolution: dict[str, dict[str, str]] = {}

    def build(self, docs: Iterable[SourceDocument]) -> KnowledgeGraph:
        per_doc: dict[str, list[Entity]] = {}
        for d in docs:
            per_doc[d.doc_id] = self.extractor.extract(f"{d.title}. {d.text}")
        # Fuzzy-resolve canonicals per type (gazetteer canonicals preferred).
        for etype in ("OPERATOR", "FACILITY", "LOCATION", "PROJECT", "PIPE_SPEC"):
            names = {e.canonical for ents in per_doc.values() for e in ents if e.type == etype}
            preferred = set(self.gazetteer.aliases.get(etype, {}).values())
            self.resolution[etype] = resolve_names(names, preferred)
        for doc_id, ents in per_doc.items():
            dnode = f"doc:{doc_id}"
            self.g.add_node(dnode, kind="document")
            keys = set()
            for e in ents:
                key = self.node_key(e.type, e.canonical)
                keys.add(key)
                self.g.add_node(key, kind="entity", type=e.type, label=key.split(":", 1)[1])
                self.g.add_edge(dnode, key, rel="mentions")
            for a, b in combinations(sorted(keys), 2):
                w = self.g.get_edge_data(a, b, {}).get("weight", 0)
                self.g.add_edge(a, b, rel="co_occurs", weight=w + 1)
        for fac, op in self.gazetteer.facility_operator.items():
            self._relate(f"FACILITY:{fac}", f"OPERATOR:{op}", "operated_by")
        for fac, loc in self.gazetteer.facility_location.items():
            self._relate(f"FACILITY:{fac}", f"LOCATION:{loc}", "located_in")
        return self

    def _relate(self, a: str, b: str, rel: str) -> None:
        for n in (a, b):
            if n not in self.g:
                etype, label = n.split(":", 1)
                self.g.add_node(n, kind="entity", type=etype, label=label)
        self.g.add_edge(a, b, rel=rel)

    def node_key(self, etype: str, canonical: str) -> str:
        return f"{etype}:{self.resolution.get(etype, {}).get(canonical, canonical)}"

    def stats(self) -> dict[str, int]:
        kinds = nx.get_node_attributes(self.g, "kind")
        return {
            "nodes": self.g.number_of_nodes(),
            "edges": self.g.number_of_edges(),
            "documents": sum(1 for k in kinds.values() if k == "document"),
            "entities": sum(1 for k in kinds.values() if k == "entity"),
        }

    def documents_for(self, entity_key: str) -> list[str]:
        if entity_key not in self.g:
            return []
        return sorted(n.split(":", 1)[1] for n in self.g.neighbors(entity_key) if n.startswith("doc:"))

    def related_entities(
        self, entity_key: str, rels: tuple[str, ...] = ("operated_by", "located_in")
    ) -> list[str]:
        if entity_key not in self.g:
            return []
        return sorted(
            n
            for n in self.g.neighbors(entity_key)
            if not n.startswith("doc:") and self.g.edges[entity_key, n].get("rel") in rels
        )

    def enrich(self, text: str) -> Enrichment:
        """Entities in ``text`` → alias expansion terms and documents to boost."""
        out = Enrichment()
        for e in self.extractor.extract(text):
            if e.type not in ("FACILITY", "OPERATOR", "PROJECT", "LOCATION"):
                continue
            key = self.node_key(e.type, e.canonical)
            if key in out.entities:
                continue
            out.entities.append(key)
            label = key.split(":", 1)[1]
            for alias in self.gazetteer.aliases_for(e.type, label):
                if alias.lower() not in text.lower() and len(alias) > 3:
                    out.expansion_terms.append(alias)
            if e.type == "FACILITY":
                for doc in self.documents_for(key):
                    if doc not in out.boost_doc_ids:
                        out.boost_doc_ids.append(doc)
        return out
