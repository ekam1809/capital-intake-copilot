"""Azure AI Search retriever (hybrid: vector + keyword, optional semantic ranker).

Uses the REST API directly (``requests``) so no Azure SDK is required. Embeddings come
from the Azure OpenAI embeddings deployment. Not exercised offline; see README
"What is untested in this environment".
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

import requests

from app.config import Settings
from app.retrieval.base import Chunk, SearchHit

API_VERSION = "2024-07-01"

INDEX_SCHEMA: dict[str, Any] = {
    "fields": [
        {"name": "chunk_id", "type": "Edm.String", "key": True, "filterable": True},
        {"name": "doc_id", "type": "Edm.String", "filterable": True, "facetable": True},
        {"name": "title", "type": "Edm.String", "searchable": True},
        {"name": "text", "type": "Edm.String", "searchable": True, "analyzer": "en.microsoft"},
        {"name": "doc_type", "type": "Edm.String", "filterable": True, "facetable": True},
        {"name": "facility", "type": "Edm.String", "filterable": True},
        {
            "name": "embedding",
            "type": "Collection(Edm.Single)",
            "searchable": True,
            "dimensions": 1536,
            "vectorSearchProfile": "default-profile",
        },
    ],
    "vectorSearch": {
        "algorithms": [{"name": "hnsw", "kind": "hnsw"}],
        "profiles": [{"name": "default-profile", "algorithm": "hnsw"}],
    },
    "semantic": {
        "configurations": [
            {
                "name": "default",
                "prioritizedFields": {
                    "titleField": {"fieldName": "title"},
                    "prioritizedContentFields": [{"fieldName": "text"}],
                },
            }
        ]
    },
}


class AzureAISearchRetriever:
    """Hybrid retriever over an Azure AI Search index."""

    name = "azure-ai-search"

    def __init__(
        self, settings: Settings, session: requests.Session | None = None, timeout: float = 20.0
    ) -> None:
        if not (settings.azure_search_endpoint and settings.azure_search_api_key):
            raise ValueError("CIC_AZURE_SEARCH_ENDPOINT and CIC_AZURE_SEARCH_API_KEY are required")
        self.settings = settings
        self.base = settings.azure_search_endpoint.rstrip("/")
        self.index_name = settings.azure_search_index
        self.http = session or requests.Session()
        self.http.headers.update(
            {"api-key": settings.azure_search_api_key, "Content-Type": "application/json"}
        )
        self.timeout = timeout

    def embed(self, texts: list[str]) -> list[list[float]]:
        s = self.settings
        if not (s.azure_openai_endpoint and s.azure_openai_api_key):
            raise ValueError("Azure OpenAI settings are required for embeddings")
        url = (
            f"{s.azure_openai_endpoint.rstrip('/')}/openai/deployments/{s.azure_openai_embedding_deployment}"
            f"/embeddings?api-version={s.azure_openai_api_version}"
        )
        resp = requests.post(
            url, headers={"api-key": s.azure_openai_api_key}, json={"input": texts}, timeout=30
        )
        resp.raise_for_status()
        return [d["embedding"] for d in resp.json()["data"]]

    def ensure_index(self) -> None:
        url = f"{self.base}/indexes/{self.index_name}?api-version={API_VERSION}"
        body = {"name": self.index_name, **INDEX_SCHEMA}
        self.http.put(url, json=body, timeout=self.timeout).raise_for_status()

    def index(self, chunks: Sequence[Chunk], batch_size: int = 50) -> None:
        self.ensure_index()
        url = f"{self.base}/indexes/{self.index_name}/docs/index?api-version={API_VERSION}"
        for start in range(0, len(chunks), batch_size):
            batch = list(chunks[start : start + batch_size])
            vectors = self.embed([c.text for c in batch])
            docs = [
                {
                    "@search.action": "mergeOrUpload",
                    "chunk_id": c.chunk_id.replace("#", "__"),
                    "doc_id": c.doc_id,
                    "title": c.title,
                    "text": c.text,
                    "doc_type": str(c.metadata.get("doc_type", "")),
                    "facility": str(c.metadata.get("facility", "")),
                    "embedding": v,
                }
                for c, v in zip(batch, vectors, strict=True)
            ]
            self.http.post(url, json={"value": docs}, timeout=self.timeout).raise_for_status()

    def search(self, query: str, k: int = 5, boost_doc_ids: Iterable[str] | None = None) -> list[SearchHit]:
        url = f"{self.base}/indexes/{self.index_name}/docs/search?api-version={API_VERSION}"
        vector = self.embed([query])[0]
        body: dict[str, Any] = {
            "search": query,
            "top": k,
            "queryType": "semantic",
            "semanticConfiguration": "default",
            "vectorQueries": [{"kind": "vector", "vector": vector, "fields": "embedding", "k": k * 2}],
            "select": "chunk_id,doc_id,title,text,doc_type,facility",
        }
        boosts = list(boost_doc_ids or [])
        if boosts:
            # Scoring profiles would be the production approach; a filter-free OR boost keeps it simple.
            body["search"] = f"{query} " + " ".join(f'"{b}"' for b in boosts[:5])
        resp = self.http.post(url, json=body, timeout=self.timeout)
        resp.raise_for_status()
        hits = []
        for rank, item in enumerate(resp.json().get("value", []), start=1):
            chunk = Chunk(
                chunk_id=item["chunk_id"].replace("__", "#"),
                doc_id=item["doc_id"],
                title=item.get("title", ""),
                text=item.get("text", ""),
                metadata={"doc_type": item.get("doc_type"), "facility": item.get("facility")},
            )
            score = float(item.get("@search.rerankerScore") or item.get("@search.score") or 0.0)
            hits.append(SearchHit(chunk=chunk, score=score, rank=rank))
        return hits
