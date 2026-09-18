"""Local hybrid retriever: TF-IDF cosine + Okapi BM25 (scikit-learn + numpy).

Scores are on an absolute 0..1-ish scale so a fixed threshold can flag out-of-scope
questions: ``score = w * cosine + (1 - w) * bm25 / (bm25 + saturation)``.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

import numpy as np
from sklearn.feature_extraction.text import CountVectorizer, TfidfVectorizer

from app.retrieval.base import Chunk, SearchHit
from app.retrieval.text import content_tokens


class LocalHybridRetriever:
    """In-process retriever suitable for demos, tests and on-prem deployments."""

    name = "local-hybrid"

    def __init__(
        self,
        mode: str = "hybrid",
        tfidf_weight: float = 0.5,
        k1: float = 1.5,
        b: float = 0.75,
        bm25_saturation: float = 6.0,
        boost: float = 0.15,
    ) -> None:
        if mode not in {"hybrid", "tfidf", "bm25"}:
            raise ValueError(f"unknown mode {mode}")
        self.mode = mode
        self.tfidf_weight = tfidf_weight
        self.k1, self.b = k1, b
        self.bm25_saturation = bm25_saturation
        self.boost = boost
        self.chunks: list[Chunk] = []

    def index(self, chunks: Sequence[Chunk]) -> None:
        if not chunks:
            raise ValueError("cannot index an empty corpus")
        self.chunks = list(chunks)
        texts = [f"{c.title}. {c.text}" for c in self.chunks]
        self._tfidf = TfidfVectorizer(analyzer=content_tokens, sublinear_tf=True, ngram_range=(1, 1))
        self._tfidf_matrix = self._tfidf.fit_transform(texts)
        self._counts = CountVectorizer(analyzer=content_tokens)
        tf = self._counts.fit_transform(texts).tocsc().astype(np.float64)
        n_docs = tf.shape[0]
        df = np.diff(tf.indptr)
        self._idf = np.log(1 + (n_docs - df + 0.5) / (df + 0.5))
        doc_len = np.asarray(tf.sum(axis=1)).ravel()
        self._norm = self.k1 * (1 - self.b + self.b * doc_len / max(doc_len.mean(), 1e-9))
        self._tf = tf.tocsr()

    def _bm25(self, query: str) -> np.ndarray:
        vocab = self._counts.vocabulary_
        scores = np.zeros(len(self.chunks))
        for term in set(content_tokens(query)):
            j = vocab.get(term)
            if j is None:
                continue
            col = self._tf[:, j].toarray().ravel()
            scores += self._idf[j] * col * (self.k1 + 1) / (col + self._norm)
        return scores

    def _cosine(self, query: str) -> np.ndarray:
        q = self._tfidf.transform([query])
        return (self._tfidf_matrix @ q.T).toarray().ravel()

    def scores(self, query: str) -> np.ndarray:
        if not self.chunks:
            raise RuntimeError("retriever has no index; call index() first")
        if self.mode == "tfidf":
            return self._cosine(query)
        bm = self._bm25(query)
        bm_sat = bm / (bm + self.bm25_saturation)
        if self.mode == "bm25":
            return bm_sat
        return self.tfidf_weight * self._cosine(query) + (1 - self.tfidf_weight) * bm_sat

    def search(self, query: str, k: int = 5, boost_doc_ids: Iterable[str] | None = None) -> list[SearchHit]:
        scores = self.scores(query)
        boosts = set(boost_doc_ids or [])
        if boosts:
            mult = np.array([1 + self.boost if c.doc_id in boosts else 1.0 for c in self.chunks])
            scores = scores * mult
        order = np.argsort(-scores, kind="stable")[:k]
        return [
            SearchHit(chunk=self.chunks[i], score=round(float(scores[i]), 4), rank=r + 1)
            for r, i in enumerate(order)
            if scores[i] > 0
        ]
