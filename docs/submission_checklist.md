# Academic capstone submission checklist

Status reflects evidence available in this workspace. Runtime evidence and
remaining academic approval items are stated explicitly.

| Requirement | Implementation / evidence | Command | Status |
|---|---|---|---|
| RAG track declaration and architecture | `README.md`, `docs/demo_script.md` | Review README architecture | VERIFIED |
| Mandatory repository compatibility paths | `src/`, `data/`, `eval/`; aliases delegate to `codementor/` and `evaluation/` | `.venv/bin/python -m unittest discover -s tests -p 'test_submission_entrypoints.py'` | VERIFIED |
| Public sample provenance/license | `data/README.md`, `data/LICENSE-CC0.txt`, canonical samples and top-level symlinks | Review provenance; `.venv/bin/python -m src.rag.ingest` | VERIFIED: project-authored synthetic CC0 corpus, no external corpus redistributed |
| Chunking, metadata, embeddings and persistence | `codementor/rag_lab/pipeline.py`, `src/rag/ingest.py` | `.venv/bin/python -m src.rag.ingest` | VERIFIED: fresh local and Langfuse runs ingested the five public samples to isolated Chroma; dry split = 5 chunks |
| Qwen3 4B, Nomic and context 8192 | `codementor/rag_lab/config.py`, `src/config.py`, `.env.example` | `.venv/bin/python -c 'from src.config import *; print(RAG_MODEL, EMBEDDING_MODEL, NUM_CTX)'` | VERIFIED; model-backed run completed |
| Versioned grounded/guardrail prompt | `src/prompts.py`, consumed by `codementor/rag_lab/pipeline.py` | `.venv/bin/python scripts/sync_langfuse_prompts.py` | VERIFIED; public prompt v1 synchronized |
| Hybrid BM25/vector RRF and grounded refusal | `codementor/rag_lab/pipeline.py`; `eval/results.json` | `.venv/bin/python -m eval.run_eval` | VERIFIED: fresh 15/15 local run |
| Langfuse trace tree, session/tags and token usage | `CallbackHandler` in `pipeline.py`; sanitized `docs/langfuse_traces/academic_dataset_run.json` | `.venv/bin/python scripts/export_langfuse_evidence.py` | VERIFIED: 15 traces; 14 model generations with token usage |
| Langfuse Prompt Management | `scripts/sync_langfuse_prompts.py` | `.venv/bin/python scripts/sync_langfuse_prompts.py` | VERIFIED: synchronized canonical v1 prompt |
| Langfuse Dataset run with numeric scores | `evaluation/langfuse_dataset.py`, `eval/langfuse_results.json` | `.venv/bin/python -m eval.run_langfuse_eval` | VERIFIED: 15-case experiment `5dfa1e8ece1b66bc`, 15/15 overall |
| Failure-to-fix evidence | `evaluation/failure_case.md`, initial/final Langfuse results, sanitized trace exports | Review report and `eval/langfuse_results_initial.json` / `eval/langfuse_results.json` | VERIFIED: e04 relevance 0.4615 → 0.7692, pass 14/15 → 15/15 |
| 15 deterministic local evaluation metrics | `evaluation/run_eval.py`, `eval/results.json`, `eval/report.md` | `.venv/bin/python -m eval.run_eval` | VERIFIED: fresh 15/15 local run |
| 10-minute demonstration plan | `docs/demo_script.md` | Follow timed script | VERIFIED as a plan; no video recorded |
| README and reproducible setup | `README.md`, `.env.example`, `requirements.txt` | Follow Local Setup | VERIFIED for documented existing setup |
| Reflex versus Streamlit/Gradio requirement | `README.md` | Obtain instructor sign-off if another UI framework is mandated | PARTIAL: Reflex is intentionally retained; instructor approval may be needed |
| Preliminary public deployment | `README.md`, `docs/huggingface_zerogpu.md` | Open both Space pages and standalone apps | VERIFIED: both Spaces serve the full app on free `zero-a10g`; generation evaluation remains pending |
| Cloud generation accuracy / demo video | Cloud evaluation is resumable in `deploy/hf_zerogpu_smoke/evaluation/`; video not recorded | Run batches only after free ZeroGPU quota is verified; record demo separately | PENDING; no cloud metrics claimed |

## Rubric category status (no speculative marks)

- **Ingestion (20): VERIFIED** — five CC0 sample documents produced five chunks in the dry split and were embedded/indexed in isolated fresh runs.
- **Orchestration (25): VERIFIED** — fresh Qwen3 4B/Nomic run verified hybrid retrieval, citations, refusals, and exact context configuration.
- **Langfuse (20): VERIFIED** — real 15-item experiment, root/retrieval/model traces, model IDs, tags, session IDs, per-observation latency, and token usage were verified.
- **Evaluation (20): VERIFIED** — fresh local and Langfuse 15-case runs passed 15/15; deterministic score definitions and reports are checked in.
- **Repository/demo (15): PARTIAL** — structure, docs, timed plan, and a preliminary public Space are available; cloud generation evaluation and demo video remain pending, and instructor approval may be needed if Reflex is not accepted.
