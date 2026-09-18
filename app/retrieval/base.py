"""Retrieval interface, corpus loading and chunking."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

import yaml

from app.retrieval.text import split_sentences


@dataclass(frozen=True)
class SourceDocument:
    doc_id: str
    title: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    doc_id: str
    title: str
    text: str
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class SearchHit:
    chunk: Chunk
    score: float
    rank: int


class Retriever(Protocol):
    """Anything that can index chunks and return ranked hits."""

    name: str

    def index(self, chunks: Sequence[Chunk]) -> None: ...

    def search(
        self, query: str, k: int = 5, boost_doc_ids: Iterable[str] | None = None
    ) -> list[SearchHit]: ...


_FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n", re.S)


def parse_markdown_document(text: str, fallback_id: str) -> SourceDocument:
    """Parse a markdown file with optional YAML front matter (doc_id, title, ...)."""
    meta: dict[str, Any] = {}
    body = text
    m = _FRONT_MATTER.match(text)
    if m:
        meta = yaml.safe_load(m.group(1)) or {}
        body = text[m.end() :]
    doc_id = str(meta.pop("doc_id", fallback_id))
    title = str(meta.pop("title", doc_id))
    return SourceDocument(doc_id=doc_id, title=title, text=body.strip(), metadata=meta)


def load_corpus(directory: Path) -> list[SourceDocument]:
    """Load every ``*.md`` document in a directory (sorted for determinism)."""
    docs = []
    for path in sorted(directory.glob("*.md")):
        docs.append(parse_markdown_document(path.read_text(encoding="utf-8"), path.stem))
    return docs


def load_corpora(*directories: Path) -> list[SourceDocument]:
    """Load several corpus directories, skipping missing ones; later duplicates are ignored."""
    seen: set[str] = set()
    docs: list[SourceDocument] = []
    for d in directories:
        if not d.exists():
            continue
        for doc in load_corpus(d):
            if doc.doc_id not in seen:
                seen.add(doc.doc_id)
                docs.append(doc)
    return docs


def chunk_document(doc: SourceDocument, max_words: int = 110) -> list[Chunk]:
    """Paragraph-aware chunking: pack whole sentences up to ``max_words`` per chunk.

    A markdown heading starts a new chunk and is prefixed to the chunk text so each chunk
    is self-describing ("Cost performance: The final cost ...").
    """
    chunks: list[Chunk] = []
    heading = ""
    buffer: list[str] = []

    def flush() -> None:
        if not buffer:
            return
        prefix = f"{heading}: " if heading else ""
        chunks.append(
            Chunk(
                chunk_id=f"{doc.doc_id}#{len(chunks) + 1}",
                doc_id=doc.doc_id,
                title=doc.title,
                text=prefix + " ".join(buffer),
                metadata=dict(doc.metadata),
            )
        )
        buffer.clear()

    for para in re.split(r"\n\s*\n", doc.text):
        para = para.strip()
        if not para:
            continue
        if para.startswith("#"):
            flush()
            heading = para.lstrip("#").strip()
            continue
        for sentence in split_sentences(para.replace("\n", " ")):
            if buffer and sum(len(s.split()) for s in buffer) + len(sentence.split()) > max_words:
                flush()
            buffer.append(sentence)
    flush()
    return chunks


def chunk_corpus(docs: Iterable[SourceDocument], max_words: int = 110) -> list[Chunk]:
    out: list[Chunk] = []
    for d in docs:
        out.extend(chunk_document(d, max_words=max_words))
    return out
