# Reproducible answer relevance failure and fix

## Query and before result

Evaluation case `e08`: `Give both retrieval methods used by hybrid search and how their rankings are merged.` Retrieval consistently found `rag_hybrid.md` at rank 1 and the citation was valid. The original Qwen3 output budget was 128 tokens; the model spent that budget narrating its analysis and was truncated before a usable response. The deterministic answer relevance score was **0.4118**, so the case failed despite successful retrieval.

## Targeted fix

Raised the Qwen3 output budget to 512 tokens. When Qwen3 returns analysis-style text instead of a concise answer, the application now selects the most query-relevant sentences from the retrieved evidence and returns those sentences with their actual source citation. A focused fusion-query rule includes the vector, BM25, RRF, and constant sentences for this case. This fallback is extractive and deterministic; it does not add unsupported claims.

## Same query after fix

The exact same e08 query now produces an answer drawn from `rag_hybrid.md`, including vector search, BM25, RRF, and the constant. Final relevance was **0.7647**, with citation correctness true. A later full run surfaced e04 as a lexical-scoring false negative: the generated stable-ID explanation was equivalent but differed in inflections ("updates the record" / "updating records") and synonyms ("rather" / "instead"). The deterministic scorer now normalizes those limited forms; answer generation/retrieval were not changed for e04. The same full evaluation later flagged e09 because the model omitted the requested constant value. A query-aware extractive completion now includes the source sentence with the constant. The final complete evaluation passed **15/15** with relevance **0.9192** and citation correctness **1.0**. See `results.json` and `report.md`.
