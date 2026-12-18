# DevMentor-AI

### Your AI-powered coding mentor.

[![Python 3.14](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)](https://www.python.org/)
[![Reflex 0.12](https://img.shields.io/badge/UI-Reflex%200.12-6C49B8)](https://reflex.dev/)
[![Hybrid RAG](https://img.shields.io/badge/AI-Hybrid%20RAG-1769AA)](#hybrid-rag-workflow)
[![Sample corpus CC0](https://img.shields.io/badge/Sample%20corpus-CC0%201.0-green)](data/LICENSE-CC0.txt)

DevMentor-AI brings code analysis, repository context, and a grounded developer knowledge assistant into one Reflex workspace. Its academic project follows the **Retrieval-Augmented Generation (RAG) track** and preserves the existing code review and GitHub import workflows.

## Live demos

- **Local academic edition:** run the Reflex app with Ollama using the setup below. This remains the primary environment for reproducing the academic evaluation and optional Langfuse traces.
- **Preliminary hosted edition:** [Sagar's Hugging Face Space](https://huggingface.co/spaces/sagarswain/DevMentor-AI) · [standalone app](https://sagarswain-devmentor-ai.hf.space). This is a Gradio adaptation using free ZeroGPU; generation evaluation is pending and it is not a substitute for the local evaluation results below.
- **Saanvi's hosted Space:** [Saanvi's Hugging Face Space](https://huggingface.co/spaces/saanvisahoo26/DevMentor-AI) · [standalone app](https://saanvisahoo26-devmentor-ai.hf.space). It runs the same reviewed Gradio source on free ZeroGPU. Both public pages/configs return HTTP 200; remote non-GPU analysis, quality scoring, and control-flow checks passed. Interactive browser coverage and model-backed cloud evaluation remain pending.

The cloud app processes prompts and uploads on the hosted server, uses ephemeral free-Space storage, and may queue or refuse inference when ZeroGPU quota is unavailable. Public mode disables arbitrary code execution and server-directory scanning. See [hosted edition notes](docs/huggingface_zerogpu.md).

- **Native Reflex Cloud (separate `deploy/reflex-cloud` branch):** deployment is prepared for a verified Free `c1m1` project. Hosted AI requires owner-configured Groq and Gemini Secrets; no public Reflex URL or hosted accuracy result is claimed until deployment and browser evaluation are verified. See the [Reflex Cloud Free deployment notes](docs/reflex_cloud_free.md).

## Overview

The RAG assistant runs locally through Ollama: Qwen3 4B answers from retrieved evidence, and Nomic Embed Text creates embeddings. For each query, BM25 keyword search and Chroma vector search are fused with Reciprocal Rank Fusion (RRF). Answers cite retrieved sources; unsupported questions receive a refusal.

## Key features

- Static analysis for Python syntax, undefined names, style, security, and complexity.
- Code quality scoring, control-flow visualization, optimization preview, and persistent audit history.
- GitHub repository import and workspace-scoped document upload.
- Hybrid BM25 and vector retrieval with source metadata, citations, and evidence-based refusal.
- Optional Langfuse traces for academic public-data runs; private browser tracing is disabled unless explicitly opted in.
- Responsive dark developer workspace built with Reflex.

The built-in code runner executes selected code on the local host and is disabled in public deployment mode. Do not run untrusted code locally.

### Screenshots

No verified application screenshots are currently published.

## System architecture

```mermaid
flowchart LR
  Browser --> Reflex[Reflex workspace]
  Reflex --> Tools[Static analysis, history, GitHub import]
  Reflex --> Query[Local RAG query]
  Query --> Embed[Ollama Nomic embeddings]
  Embed --> Vector[Persistent Chroma vector search]
  Query --> BM25[BM25 keyword search]
  Vector --> RRF[Reciprocal Rank Fusion]
  BM25 --> RRF
  RRF --> Context[Metadata-filtered evidence]
  Context --> Qwen[Ollama Qwen3 4B, num_ctx 8192]
  Qwen --> Answer[Cited answer or refusal]
  Query -. optional public evaluation traces .-> Langfuse[Langfuse]
```

## Technology stack

| Area | Technology |
|---|---|
| Application | Python 3.14, Reflex 0.12 |
| RAG orchestration | LangChain, BM25 (`rank-bm25`), ChromaDB, Reciprocal Rank Fusion |
| Local models | Ollama `qwen3:4b` and `nomic-embed-text`; `num_ctx=8192` |
| Analysis | Pyflakes, Pycodestyle, Bandit, Radon, Python AST |
| Observability | Langfuse 5.3.0 CallbackHandler (optional) |
| Storage | SQLite, persistent Chroma, Alembic migrations |
| Integrations | GitHub API, optional configured assistant providers |

## Hybrid RAG workflow

The ingestion pipeline loads the five project-authored sample documents, splits them with LangChain's recursive character splitter (850-character chunks, 120-character overlap), attaches source and chunk metadata, embeds locally, and writes stable-ID records to persistent Chroma. Re-ingestion is idempotent.

At query time, metadata-filtered BM25 and vector results are combined with RRF. Qwen receives the retrieved evidence and source markers. The pipeline validates citations against retrieved sources and refuses when the evidence threshold is not met. Browser workspaces are isolated; academic evaluation is restricted to the packaged public sample corpus.

## Quick start

Prerequisites: Python 3.14, [Ollama](https://ollama.com/), and the two local models below. Python 3.14 is the runtime verified for this repository.

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
test -f .env || cp .env.example .env
ollama pull qwen3:4b
ollama pull nomic-embed-text
.venv/bin/python scripts/ensure_reflex_secret.py
.venv/bin/python -m src.rag.ingest
.venv/bin/python src/app.py
```

Skip model pulls if they are already installed. The app uses the existing Ollama server at `127.0.0.1:11434`; it does not start another one. Open [http://127.0.0.1:3000](http://127.0.0.1:3000). Keep `.env` local and untracked. Langfuse is optional and disabled by default.

### Reproduce the local evaluation

The evaluation uses a curated, 15-question dataset. These commands create a temporary Chroma location so the run does not reuse or reset a local index; fresh results are written under `eval/`.

```bash
export RAG_CHROMA_PATH="$(mktemp -d)"
export RAG_COLLECTION=devmentor_academic_eval
export LANGFUSE_ENABLED=false
.venv/bin/python -m eval.run_eval
```

To run the automated suite: `.venv/bin/python -m unittest discover -s tests`.

## Evaluation results

Latest verified local and Langfuse Dataset runs against the **curated sample dataset**:

| Metric | Result |
|---|---:|
| Retrieval Recall@4 | 1.000 |
| Mean Reciprocal Rank (MRR) | 1.000 |
| Citation correctness | 1.000 |
| Deterministic answer relevance | 0.919 |
| Refusal accuracy | 1.000 |
| Evaluation pass rate | **15/15** |
| Automated tests | **84 passed** |

These are results for the checked-in evaluation questions and sample corpus; they do **not** represent universal model accuracy. Answer relevance is deterministic token overlap, not a general semantic judge. See the [ground-truth dataset](eval/dataset.json), [case-level report](eval/report.md), [runner](eval/run_eval.py), and [failure-to-fix record](evaluation/failure_case.md).

## Langfuse observability

A real Langfuse Dataset experiment (`devmentor-ai-academic-rag-15`, experiment `5dfa1e8ece1b66bc`) passed all 15 cases. Fourteen answerable queries produced Qwen3 generation traces with token usage; the refusal case required no generation. Sanitized trace trees and reproduction notes are in [`docs/langfuse_traces/`](docs/langfuse_traces/).

Configure `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_HOST` only in the ignored local `.env` to run tracing. Browser query and document contents remain untraced unless `LANGFUSE_PRIVATE_DATA_OPT_IN=true` is set explicitly. See the [trace guide](docs/langfuse_traces/README.md) for privacy details.

To rerun the public sample Dataset experiment, with Ollama running and Langfuse credentials configured locally:

```bash
LANGFUSE_ENABLED=true LANGFUSE_PRIVATE_DATA_OPT_IN=false \
  .venv/bin/python -m eval.run_langfuse_eval
```

## Repository structure

```text
codementor/       Existing Reflex application, services, and canonical RAG pipeline
src/              Academic compatibility entry points and versioned prompt
data/             CC0 sample corpus, provenance, and curated sample queries
evaluation/       Canonical dataset, deterministic scorer, and failure-to-fix report
eval/             Required academic evaluation commands and current results
docs/             Deployment, demo, checklist, and sanitized Langfuse evidence
tests/            Application and academic entry-point tests
```

## Deployment and demo

The ARM64 Docker image previously passed a local production smoke test; no Oracle deployment is claimed. The preliminary Hugging Face deployment is described above. See the [Docker deployment guide](docs/deployment.md), [Hugging Face ZeroGPU notes](docs/huggingface_zerogpu.md), [Caddy example](docs/Caddyfile.example), and `docker-compose.yml`. The ten-minute [demo run sheet](docs/demo_script.md) is ready; **a demo video has not been recorded**.

## Privacy and security

Local RAG inference and embeddings run through the configured local Ollama server. On a hosted deployment, code, questions, and uploaded documents are processed on that server; the visitor's browser does not run the model. A configured cloud assistant provider may receive the code or query sent to it.

Public mode disables arbitrary code execution and local server-directory scans. Anonymous browser workspaces use a signed, persistent identity and owner-scoped storage; this is workspace isolation, not account authentication. Langfuse is optional and private browser traces are off by default. Review the [deployment guide](docs/deployment.md) and [Langfuse privacy notes](docs/langfuse_traces/README.md) before hosting user data.

## Documentation

- [Academic requirement checklist](docs/submission_checklist.md)
- [Ten-minute demo script](docs/demo_script.md)
- [Dataset provenance and sample license](data/README.md)
- [Evaluation report](eval/report.md) and [failure-to-fix documentation](evaluation/failure_case.md)
- [Langfuse trace evidence](docs/langfuse_traces/)
- [Deployment guide](docs/deployment.md)

## Contributors and licensing

Project attribution in the existing repository: **Saanvi Sahoo**. Git history also credits **Sagar Swain** for project contributions. The sample corpus and sample queries are dedicated under [CC0 1.0](data/LICENSE-CC0.txt). No separate license for the application source is currently provided in the repository.
