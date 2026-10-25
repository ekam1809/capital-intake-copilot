# ADR 0006: Hybrid lexical retrieval locally, Azure AI Search in cloud, KG enrichment in both

* Status: Accepted
* Date: 2026-11-09

## Context

Evidence questions mix exact identifiers ("Station 7 Unit 2", "Condition 3", "NPS 36") with concepts
("cost overrun", "noise exceedance"). Dense embeddings alone handle identifiers poorly; a local demo cannot
depend on an embedding API.

## Decision

* `LocalHybridRetriever`: TF-IDF cosine + BM25 (scikit-learn/numpy) on an absolute 0–1 scale so a fixed
  threshold can flag out-of-scope questions. Numbered identifiers produce compound tokens (`station7`).
* `AzureAISearchRetriever`: hybrid vector + keyword with semantic ranking, same interface.
* Entities (operators, facilities, locations, pipe specs, projects) are extracted with rules + a
  gazetteer (optional LLM pass constrained to spans present in the text), fuzzy-resolved, and stored in a
  networkx graph. Queries naming a facility by alias ("Grande Prairie Compressor Station") are expanded
  with canonical names and documents linked to that facility get a score boost.

## Consequences

* Retrieval hit rate@5 = 1.0 and MRR ≈ 0.91 on the 47-question set offline, including alias-only questions.
* The gazetteer must be maintained; unknown facilities still match through regex rules but without aliases.
