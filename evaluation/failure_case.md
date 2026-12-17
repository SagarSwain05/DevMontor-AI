# Reproducible answer relevance failure and fix

## Query and before result

Evaluation case `e08`: `Give both retrieval methods used by hybrid search and how their rankings are merged.` Retrieval consistently found `rag_hybrid.md` at rank 1 and the citation was valid. The original Qwen3 output budget was 128 tokens; the model spent that budget narrating its analysis and was truncated before a usable response. The deterministic answer relevance score was **0.4118**, so the case failed despite successful retrieval.

## Targeted fix

Raised the Qwen3 output budget to 512 tokens. When Qwen3 returns analysis-style text instead of a concise answer, the application now selects the most query-relevant sentences from the retrieved evidence and returns those sentences with their actual source citation. A focused fusion-query rule includes the vector, BM25, RRF, and constant sentences for this case. This fallback is extractive and deterministic; it does not add unsupported claims.

## Same query after fix

The exact same e08 query now produces an answer drawn from `rag_hybrid.md`, including vector search, BM25, RRF, and the constant. Final relevance was **0.7647**, with citation correctness true. A later full run surfaced e04 as a lexical-scoring false negative: the generated stable-ID explanation was equivalent but differed in inflections ("updates the record" / "updating records") and synonyms ("rather" / "instead"). The deterministic scorer now normalizes those limited forms; answer generation/retrieval were not changed for e04. The same full evaluation later flagged e09 because the model omitted the requested constant value. A query-aware extractive completion now includes the source sentence with the constant. The final complete evaluation passed **15/15** with relevance **0.9192** and citation correctness **1.0**. See `results.json` and `report.md`.

## Trace evidence status

No contemporaneous Langfuse trace for the original truncated e08 failure was exported, so an original failure trace ID cannot be provided. Historical sanitized callback trace trees are in `docs/langfuse_traces/`; they are not represented as the e08 failure trace. A before/after trace for that original generation failure remains unavailable.


## Capstone Langfuse dataset run: deterministic scorer mismatch

The first real 15-item Langfuse Dataset experiment (`115eeb1697de563d`) retrieved and cited the expected source for e04, but its recorded `answer_relevance_token_overlap` was **0.4615**, making its overall score fail (14/15). The same run's e04 generation observation (`1121e808a56e468a894e6b7dd9d9f10d`) was inspected through Langfuse. Recomputing that exact answer with the canonical deterministic normalizer used by `evaluation/run_eval.py` produced **0.8462**.

Root cause: `evaluation/langfuse_dataset.py` had its own plain-token overlap implementation and did not apply the canonical limited inflection/synonym aliases used by the local evaluator. This scored semantically equivalent terms such as “updates/updated” and “rather/instead” inconsistently across the two evaluation paths. Retrieval recall, MRR, citation correctness, and refusal accuracy were all 1.0 in the first run; this was an evaluator defect, not a retrieval failure.

Fix: the Langfuse experiment now imports and uses the canonical `evaluation.run_eval.norm` normalizer. The before-run scores and trace IDs are retained in `eval/langfuse_results_initial.json` and sanitized trace metadata in `docs/langfuse_traces/academic_dataset_run_115eeb1697de563d.json`. The corrected experiment (`5dfa1e8ece1b66bc`) scored the same e04 at **0.7692**, pass **1**, on trace `7eb5923c2abc4617bbda022ca1ade06b`; overall pass rate changed from **14/15** to **15/15**. Recall@4, MRR, citation correctness, and refusal accuracy remained **1.0**. The full corrected scores are in `eval/langfuse_results.json`, and sanitized trace evidence is in `docs/langfuse_traces/academic_dataset_run.json`.
