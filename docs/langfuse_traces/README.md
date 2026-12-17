# Langfuse trace evidence

## Current academic Dataset experiment

The genuine 15-case experiment `5dfa1e8ece1b66bc` ran against only the five
project-authored public sample documents and the curated evaluation questions.
Find it in the configured Langfuse dashboard under dataset
`devmentor-ai-academic-rag-15` and the run name
`qwen3-4b-nomic-embed-text-canonical-scorer-v2`.

The sanitized export `academic_dataset_run.json` records 15 trace IDs and
observation trees. It selects Langfuse's `model`, `usage`, `metrics`,
`trace_context`, and `basic` field groups; it intentionally omits trace `input`,
`output`, and metadata payloads. Trees include the root `devmentor_rag_query`,
`hybrid_retriever`, BM25 and vector retrievers, and a `ChatOllama` generation for
each answerable query. The generation observations report `qwen3:4b`, session
IDs, tags, latency, and actual input/output/total token counts. The refusal case
has no generation observation. One actual generation recorded 179 input, 512
output, 691 total tokens.

The initial experiment `115eeb1697de563d` is retained in
`academic_dataset_run_115eeb1697de563d.json` as sanitized evidence for the
failure-to-fix comparison. Its e04 evaluator initially scored 0.4615; the
corrected experiment using the canonical token normalizer scored e04 at 0.7692
and passed all 15 cases. See `evaluation/failure_case.md`.

## Prompt Management

The public academic prompt was synchronized to Langfuse Prompt Management as
`devmentor-rag-grounded-answer` v1 using the installed Langfuse 5.3.0 API. The
sync command is `.venv/bin/python scripts/sync_langfuse_prompts.py`.

## Privacy and reproduction

The two older JSON files `verified_trace.json` and
`performance_smoke_2026-12-17.json` are historical sanitized smoke exports. The
new academic Dataset trace export also omits question and model content. Browser
RAG traces remain disabled unless `LANGFUSE_PRIVATE_DATA_OPT_IN=true`; academic
evaluation bypasses that opt-in only for the shared allowlisted sample files.

To repeat the Dataset experiment, configure `LANGFUSE_ENABLED=true` and local
credentials in the ignored `.env`, ensure Ollama has `qwen3:4b` and
`nomic-embed-text`, then run:

```bash
RAG_CHROMA_PATH=/tmp/devmentor-academic-chroma \
RAG_COLLECTION=devmentor_academic_langfuse \
LANGFUSE_ENABLED=true \
LANGFUSE_PRIVATE_DATA_OPT_IN=false \
.venv/bin/python -m eval.run_langfuse_eval
.venv/bin/python scripts/export_langfuse_evidence.py
```

The export writes observation metadata only; it does not store prompt inputs or
model outputs.
