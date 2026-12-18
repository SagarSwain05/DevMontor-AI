# 10-minute DevMentor-AI capstone demonstration

This is a timed run sheet, not evidence that a video has been recorded. Use a
local Ollama endpoint with `qwen3:4b` and `nomic-embed-text` already pulled.
For a live trace, configure Langfuse and run the academic public-data workflow.

| Time | Demonstration |
|---|---|
| 0:00–0:45 | State the problem: developers need code understanding, static checks, repository context, and grounded technical answers in one workspace. Declare the chosen RAG track. |
| 0:45–1:45 | Show the repository structure. Point out that `src/` and `eval/` are thin academic entry points over `codementor/rag_lab/` and `evaluation/`; Reflex remains the existing UI. |
| 1:45–2:30 | Show `data/README.md`, the five project-authored CC0 sample documents, and the 850/120 chunking configuration. Run `python -m src.rag.ingest` and mention content-derived IDs make re-ingestion idempotent. |
| 2:30–3:30 | Explain Chroma vector retrieval + BM25 exact-term retrieval and Reciprocal Rank Fusion. Ask “Which search is strong for exact API names and error strings?” Show answer and citation. |
| 3:30–4:00 | Ask an unsupported question such as “What is the capital city of Atlantis?” Show the evidence-based refusal. |
| 4:00–5:15 | Open Langfuse and inspect the latest public academic trace: root RAG chain, vector/BM25 retrieval, fusion, Qwen generation, model/session metadata, latency, and token counts. Only claim fields visible in this run. |
| 5:15–6:15 | Show the 15-case local evaluation report and distinguish Recall@4/MRR/citation/refusal/latency from deterministic token-overlap answer relevance. Show the Langfuse Dataset experiment only if its run completed and is visible. |
| 6:15–7:00 | Present the failure-to-fix: e08 Qwen output truncation/analysis-style response, the extraction/output-budget correction, and recorded before/after scores. Note any missing original trace honestly. |
| 7:00–8:45 | In the local Reflex workspace, run Analyze and review findings/quality, ask the AI Mentor to explain a function, preview an optimization, apply it with confirmation, revert it, and show the AST control-flow graph. Mention that code execution is disabled in public mode. |
| 8:45–9:30 | Show GitHub repository import and persistent audit history; point out browser-workspace privacy boundaries and hosted-server processing disclosure. |
| 9:30–10:00 | Give reproduction commands, known limitations, and the final checklist status. The local Reflex/Ollama app remains the academic demo; optionally open [Sagar's Space](https://sagarswain-devmentor-ai.hf.space) and [Saanvi's Space](https://saanvisahoo26-devmentor-ai.hf.space) as separate hosted adaptations. State that cloud generation evaluation remains pending. |

## Reproduction commands

```bash
ollama pull qwen3:4b
ollama pull nomic-embed-text
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp .env.example .env  # only if .env does not already exist
.venv/bin/python scripts/ensure_reflex_secret.py
.venv/bin/python -m src.rag.ingest
.venv/bin/python src/app.py
```

For a fresh isolated evaluation, set a temporary `RAG_CHROMA_PATH`, then run
`.venv/bin/python -m eval.run_eval`. For Langfuse, configure local credentials
and run `.venv/bin/python -m eval.run_langfuse_eval`. Keep private browser RAG
tracing disabled unless the explicit private-data opt-in is intended.
