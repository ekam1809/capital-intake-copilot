"""Build the configured retriever and index the corpus."""

from __future__ import annotations

from app.config import Settings
from app.retrieval.base import Retriever, chunk_corpus, load_corpora
from app.retrieval.local import LocalHybridRetriever


def create_retriever(settings: Settings, index_local_corpus: bool = True) -> Retriever:
    if settings.retriever == "azure_search":
        from app.retrieval.azure_search import AzureAISearchRetriever

        return AzureAISearchRetriever(settings)
    retriever = LocalHybridRetriever()
    if index_local_corpus:
        retriever.index(chunk_corpus(load_corpora(settings.corpus_dir, settings.extra_corpus_dir)))
    return retriever
