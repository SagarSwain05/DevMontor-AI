# Evaluation report

Dataset: 15 cases. Model: `qwen3:4b`; embeddings: `nomic-embed-text`.

## Metrics

| Metric | Score |
|---|---:|
| cases | 15.000 |
| retrieval_recall_at_4 | 1.000 |
| mrr | 1.000 |
| source_citation_correctness | 1.000 |
| answer_relevance | 0.919 |
| refusal_accuracy | 1.000 |
| overall_pass_rate | 1.000 |
| mean_latency_ms | 21043.777 |

## Per-case outcomes

| ID | Category | Recall | Citation | Relevance | Refusal | Pass |
|---|---|---:|---|---:|---|---|
| e01 | semantic | 1 | True | 1.00 | None | True |
| e02 | exact_identifier | 1 | True | 1.00 | None | True |
| e03 | semantic | 1 | True | 0.85 | None | True |
| e04 | exact_identifier | 1 | True | 0.77 | None | True |
| e05 | metadata_filter | 1 | True | 1.00 | None | True |
| e06 | semantic | 1 | True | 0.85 | None | True |
| e07 | exact_identifier | 1 | True | 1.00 | None | True |
| e08 | multi_chunk | 1 | True | 0.76 | None | True |
| e09 | exact_identifier | 1 | True | 1.00 | None | True |
| e10 | metadata_filter | 1 | True | 0.79 | None | True |
| e11 | answerable | 1 | True | 0.91 | None | True |
| e12 | multi_chunk | 1 | True | 0.87 | None | True |
| e13 | exact_identifier | 1 | True | 1.00 | None | True |
| e14 | metadata_filter | 1 | True | 1.00 | None | True |
| e15 | unanswerable | 1 | True | 1.00 | True | True |
