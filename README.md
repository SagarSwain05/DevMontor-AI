# DevMentor-AI

Your AI-powered coding mentor.

DevMentor-AI helps developers review code, understand projects, and learn with a local hybrid knowledge assistant — built with Python and Reflex.

**Academic track: Retrieval-Augmented Generation (RAG).** The assignment implementation is a **Hybrid RAG orchestration pattern**: Ollama embeddings + persistent Chroma vector search and BM25 lexical search are fused with Reciprocal Rank Fusion (RRF), then Qwen3 4B generates answers from cited evidence or refuses unsupported questions.

**Problem it addresses:** developers often need to switch between static-analysis tools, code execution, repository context, and general-purpose chat to understand a codebase. DevMentor-AI brings those workflows into one developer workspace, with grounded local RAG for reusable project knowledge.

The workspace supports Python, JavaScript, and TypeScript execution; other languages can be edited and analyzed, but are not executed by the built-in runner.

---

## Features

| Feature | Description |
|---|---|
| **Bug Detection** | AST + Pyflakes — catches syntax errors, undefined variables, unused imports |
| **PEP 8 / Style Analysis** | Pycodestyle — enforces Python style guide, gives a Style Score /100 |
| **Security Scanning** | Bandit — detects OWASP-equivalent vulnerabilities (eval, hardcoded secrets, SQL injection, etc.) |
| **Complexity Analysis** | Radon — cyclomatic complexity grade (A–F) + Maintainability Index |
| **AI Chat Assistant** | Context-aware AI chat powered by Groq LLaMA 3.1 8B (cloud) or Ollama (local) |
| **Control Flow Graph** | NetworkX + Matplotlib — visual graph of branches, loops, and function calls |
| **GitHub Repo Import** | PyGitHub + ChromaDB RAG — import and analyze entire GitHub repositories |
| **Live Code Execution** | Time-bounded local Python, JavaScript, and TypeScript execution; disabled in public deployment mode because host subprocess execution is not a sandbox |
| **Analysis History** | Every review session saved with full results and timestamps |
| **Persistent Audit History** | Each successful analysis is stored in a separate local SQLite audit database with source snapshot, findings, severity counts and score; records can be inspected or deleted from History |
| **Local Repository Scan** | Recursively scans a selected local directory using static checks, respects `.gitignore`, and excludes environments, generated files and sensitive paths |
| **Optimization Preview** | Requests a complete improved source file from the configured AI provider and requires explicit confirmation before applying it |
| **Responsive UI** | Dark-themed, mobile-friendly interface built with Reflex + Radix |

---

## Language Support

| Language | Editor / analysis | Built-in execution |
|---|---|---|
| Python | Yes | Yes |
| JavaScript / TypeScript | Yes | Yes (TypeScript uses a lightweight syntax transform) |
| Java, C/C++, Go, Rust | Yes | No; the app shows local run guidance |

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Framework** | [Reflex](https://reflex.dev) 0.12.0 — Python full-stack, compiles to React |
| **AI (Cloud)** | [Groq API](https://console.groq.com) — LLaMA 3.1 8B Instant (free tier) |
| **AI (Local)** | [Ollama](https://ollama.ai) — configurable local model; RAG uses Qwen3 4B |
| **Static Analysis** | Pyflakes, Pycodestyle, Bandit, Radon |
| **RAG / Search** | ChromaDB + BM25 (rank-bm25) |
| **Graph Visualization** | NetworkX, Matplotlib |
| **GitHub Integration** | PyGitHub |
| **Database** | SQLite (dev) / PostgreSQL (prod via SQLModel + Alembic) |
| **Deployment** | Reflex; set `REFLEX_API_URL` to the deployed backend URL |

---

## Project Structure

```
DevMentor-AI/
├── data/                     # Public academic sample queries and provenance
├── src/                      # Thin academic entry points; no duplicate pipeline
│   ├── config.py             # Re-exports the canonical codementor RAG settings
│   ├── prompts.py            # Versioned grounded prompt used by RAG
│   ├── app.py                # Launches the existing Reflex application
│   └── rag/                  # Ingestion and query compatibility commands
├── codementor/
│   ├── components/             # Workspace, chat, explorer, navigation and panels
│   ├── pages/                  # Home, analyze, history, about and settings routes
│   ├── services/               # Analysis, execution, database, AI, GitHub and repo RAG
│   ├── rag_lab/                # Isolated local hybrid RAG pipeline and sample sources
│   └── state.py                # Reflex application state and event handlers
├── assets/
│   ├── styles/custom.css       # Global and responsive workspace styles
│   ├── chat_scroll.js           # Chat auto-scroll
│   └── resize_panel.js          # Bottom panel resizing
├── evaluation/               # Canonical 15-case ground-truth set and local runner
├── eval/                     # Required academic paths; dataset/failure use symlinks
│   ├── run_eval.py            # Writes fresh results into eval/
│   └── run_langfuse_eval.py   # Actual Langfuse Dataset experiment command
├── docs/                     # Demo, checklist, Caddy and sanitized Langfuse evidence
├── scripts/                  # Dev launcher, prompt sync and trace export
├── tests/                    # Backend and academic entry-point tests
├── alembic/                  # Checked-in database migration environment
├── Dockerfile
├── docker-compose.yml
├── rxconfig.py                 # Reflex configuration; local API URL by default
├── requirements.txt
└── .env.example
```

Static analysis uses Pyflakes, Pycodestyle, Radon and Bandit when available. Optional tool failures are reported in the analysis diagnostics; Python syntax checking and control-flow summaries use the standard-library AST. Analyze does not execute the reviewed source. Python control-flow graphs are generated from parsed syntax and omitted when the source has syntax errors.

Every successful Analyze action writes one audit record to `data/audit_history.sqlite3` by default. This is a separate database from the application database and the Chroma index. Set `DEVMENTOR_AUDIT_DB` to choose another location. History can open an audit snapshot for inspection and requires an explicit confirmation before deleting an individual record. Local Repo Scan reads source files as data and never imports or executes them.

The Reflex development watcher excludes `data/`, `evaluation/`, and `docs/`. These contain mutable SQLite/vector data and generated evaluation or trace evidence; watcher reloads were observed when an evaluation report changed.

### Deterministic quality score

The Analyze workspace reports a `quality-v1` score from 0–100, with A (90–100), B (80–89), C (70–79), D (60–69), and F (below 60) grades. It uses fixed weights: correctness 30%, security 25%, maintainability 20%, readability/style 15%, and complexity 10%. Unique findings use explicit severity deductions; Bandit HIGH/MEDIUM/LOW findings deduct 40/25/10 from the security category. Maintainability uses Radon's index, readability uses Pycodestyle, and complexity uses AST decision points plus Radon. An overall score is unavailable when a required analyzer is unavailable, source syntax is invalid, or the language is unsupported. A high score does not prove code works or is secure.

Analyze runs deterministic checks, persistence, and CFG work independently from optional AI recommendations. The Analyze loading state ends when static results are ready. AI review is an explicit action in the AI Optimizations panel, runs as its own Reflex background event, and has separate loading and measured-duration states. Static-analysis timings are recorded in audit history separately from AI recommendation latency. Deterministic results use a bounded in-memory cache keyed by SHA-256 source digest, language, CFG mode, and analyzer cache version.

### Measured Analyze latency

On the project’s existing MacBook environment, a small Python sample took **182 ms for cold static analysis** (including first-time Python/analyzer imports) and a median **77 ms for uncached warm static analysis** across seven distinct same-size sources. A cache hit measured 0.01 ms. In browser verification, Analyze displayed its static score and released the button in about **0.5 seconds**; recorded static durations were **203–255 ms**. These timings exclude model inference. The first separate CFG render took **10.43 seconds** while Matplotlib built its font cache; later identical CFG calls were cache hits. AI recommendation remains a separate request: Ollama JSON-schema output and response validation fixed the observed prose-parsing failure, and a real browser retry returned a structured review in **14.09 seconds**.

### Full-source optimization timing

The optimizer now measures prompt preparation, Ollama model loading, prompt evaluation, token generation, JSON parsing, source validation, and total time. It uses Qwen3 4B by default, `num_ctx=8192`, an output ceiling of 4096 tokens (reduced to the source-size estimate when possible), a 150-second per-request timeout, a 180-second overall Ollama deadline, and a 5-minute keep-alive. Static findings in its prompt are capped at 12. A transport timeout is returned after one request; only malformed or invalid content gets the one validation retry. Results still require explicit preview/apply and are discarded if the editor source changes while inference is running.

On the exact starter `example.py` source with six real static findings, a warm Qwen3 4B run completed in **5.35 seconds**: model load **73 ms**, prompt evaluation **711 ms**, generation **4.44 s**, JSON parsing **0.03 ms**, and validation **0.98 ms**. It returned a validated source in one attempt with the required `calculate_average` function present. A separate short five-line optimization took **3.33 seconds**. An installed Qwen2.5 Coder 1.5B comparison took **12.70 seconds** for the same starter case and failed to return parseable complete-source JSON after two content-validation attempts, so the default remains Qwen3 4B. The earlier roughly two-minute browser optimization run did not have stage telemetry and is not directly comparable; do not treat the warm benchmark as a guaranteed latency for cold or larger inputs.

The migration warning came from `db_service` creating owner indexes that the model metadata omitted. Both model declarations now include those same indexes. A fresh temporary database was migrated from the checked-in initial revision; a copy of the existing database was stamped only after checking schema and row digests, then the real `codementor.db` received the same metadata-only stamp after backup. Existing application rows and schema were unchanged. `reflex db makemigrations` now reports no model changes. The supported `RadixThemesPlugin` config removed the `App(theme=...)` deprecation. `reflex.Model` remains because switching those ORM models to plain SQLModel without a schema/API migration is unsafe. The local `.env` has a persistent signing key; its value is never logged or committed.

Only run one Reflex instance from this workspace at a time. Reflex shares `.web` and `.states` between runs; an already-running app plus a second instance on fallback ports caused session-origin and reload warnings during testing. Use `scripts/run_dev.py`; it refuses to start if another process holds the standard ports or the workspace lock. A reported `.states` cleanup `FileNotFoundError` could not be reproduced, and the installed Reflex source has no Python cleanup handler for that directory. The two existing `.states` files were left untouched. The watcher excludes `data/`, `evaluation/`, `docs/`, `tests/`, and `alembic/`, so runtime writes, test runs, reports, and migration files do not trigger app reloads.

### macOS Python 3.14 server stability

Recent macOS DiagnosticReports showed repeated Python 3.14.0 `SIGABRT` exits on `tokio-rt-worker`; all non-system crash frames belonged to Granian's native `_granian.cpython-314-darwin.so`. On macOS Python 3.14, `rxconfig.py` now defaults `REFLEX_USE_GRANIAN=false`, selecting the installed Uvicorn development server. Set `REFLEX_USE_GRANIAN=true` to explicitly opt back in. Two isolated Reflex start/stop cycles compiled and shut down cleanly with Uvicorn. The existing `.venv` remains Python 3.14; Python 3.12 dependency installation was blocked by unavailable package-index access, so migration is unverified. `pip check` found no broken requirements. PyTorch is not installed; NumPy, Matplotlib, ChromaDB, and ONNX Runtime are present.

---

## Local Setup

```bash
# 1. Clone the repository (after the release branch is published)
git clone --branch rag-mini-project https://github.com/saanvi-sahoo/DevMentor-AI.git DevMentor-AI
cd DevMentor-AI

# 2. Install dependencies in a project-local environment
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

# 3. Set up environment variables
[ -f .env ] || cp .env.example .env

# 4. Ensure the existing Ollama server is running and the models are installed
ollama list
# If missing, install only these models:
ollama pull qwen3:4b
ollama pull nomic-embed-text

# 5. Start the app
.venv/bin/python scripts/run_dev.py
```

Open [http://127.0.0.1:3000](http://127.0.0.1:3000). Local runs use the backend at `http://127.0.0.1:8000`; for deployment, set `REFLEX_API_URL` to the public backend URL.

After copying `.env.example`, create a persistent session key without printing or replacing any existing settings:

```bash
.venv/bin/python scripts/ensure_reflex_secret.py
```

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `GROQ_API_KEY` | Recommended | Free cloud AI — get at [console.groq.com](https://console.groq.com) |
| `OPENAI_API_KEY` | Optional | Paid fallback if Groq unavailable |
| `DATABASE_URL` | Optional | PostgreSQL URL (SQLite used by default) |

---

## AI Architecture

Code analysis runs with local Python tools. Assistant provider availability depends on your configuration. The isolated hybrid RAG module uses local Ollama models for inference and embeddings; Langfuse tracing is optional. AI requests sent to a configured cloud provider leave the local machine.

Full-source optimization sends the entire editor buffer and never truncates it silently. Ollama optimization uses `OLLAMA_NUM_CTX` (default `8192`) and `OLLAMA_MAX_OUTPUT_TOKENS` (default `4096`); if the full input and estimated replacement cannot fit, the request is rejected with a size explanation. The installed Qwen3 4B model advertises a 262,144-token maximum context, while the app keeps the lower configured context by default for local resource use. Returned source is parsed or compiler-checked before it can be previewed, with one retry for malformed, invalid, or truncated output.

---

## Deployment

### Architecture

```mermaid
flowchart LR
  Browser --> ReflexUI[Reflex frontend]
  ReflexUI --> API[Reflex backend / workspace identity]
  API --> Static[Static analysis and audit SQLite]
  API --> Ollama[Local or private Ollama]
  Ollama --> Qwen[Qwen3 4B]
  Ollama --> Embed[nomic-embed-text]
  API --> Chroma[Persistent Chroma + workspace filters]
  API --> BM25[BM25]
  Chroma --> RRF[Reciprocal Rank Fusion]
  BM25 --> RRF
  RRF --> API
  API -. opt-in private traces .-> LF[Langfuse]
```

### Public deployment mode and security

Set `DEVMENTOR_PUBLIC_DEPLOYMENT=true` only behind an HTTPS reverse proxy. It fails closed unless the persistent `REFLEX_SECRET_KEY`, HTTPS frontend/API URL, and allowed HTTPS browser origins are configured. Reflex production serves the frontend and API/WebSocket from one origin and port; set `REFLEX_DEPLOY_URL` and `REFLEX_API_URL` to the same public URL. `REFLEX_TRUSTED_PROXY_HOPS` must match the real trusted proxy chain. The app exposes `/healthz` as a minimal liveness response, and `scripts/run_prod.py` runs Reflex with `--env prod --single-port` and no development hot reload.

Public mode disables arbitrary local code execution at both the toolbar and service boundary, and disables arbitrary server-folder scanning. Local development retains both features. Uploads are limited to 2 MiB per file, 10 per request, 50 files and 25 MiB per workspace; the included Caddy example also caps HTTP bodies at 22 MiB. A process-local per-workspace limiter bounds upload, chat, recommendation and optimization requests, and concurrent model calls are capped at two per app process. Since anonymous users can create new workspaces, these per-workspace limits are not an abuse-proof IP/account quota and do not coordinate across replicas; use a single app replica behind an IP-aware proxy limit or add authenticated accounts and a shared limiter before scaling. The local code runner is not an OS sandbox; never enable it on an internet-facing service.

GitHub import accepts only HTTPS GitHub API/content hosts, validates repo/file components, restricts redirects to allowlisted HTTPS hosts, and drops authorization headers on cross-host redirects. Local folder scan is blocked in public mode. Workspace ownership comes from a verified Reflex session binding; it is not accepted from client state. Private text tracing remains opt-in. SQLite, Chroma, workspace uploads and workspace identity need persistent storage and backups. This is an anonymous workspace model, not account authentication; same browser profiles share a workspace, and deleting cookies can lose access. For production multi-user deployments, add account authentication, centralized rate limiting, monitored backups and a dedicated execution sandbox before enabling more capabilities.

`/healthz` indicates only that the backend process responds; it does not prove Ollama, Chroma, the database, or model readiness. The Ollama HTTP endpoint must be private and reachable by the app. Do not expose port 11434 to the public internet.

### Docker (local validation / single-node deployment)

The Docker image uses the same Python 3.14 runtime as this workspace. Reflex requires the frontend and backend to share a port in `prod`; the compose service binds this combined port to loopback. Put a TLS/WebSocket-aware reverse proxy in front of it.

```bash
cp -n .env.production.example .env.production
# Edit .env.production locally: set the real HTTPS site URL for both deploy and API,
# allowed origin, a strong persistent key,
# and OLLAMA_BASE_URL. Never commit this file.
.venv/bin/python scripts/ensure_reflex_secret.py .env.production
docker compose --env-file .env.production build
docker compose --env-file .env.production up -d
docker compose --env-file .env.production ps
curl -fsS http://127.0.0.1:3000/healthz
```

The compose deployment uses named volumes for SQLite/Chroma (`devmentor_data`) and private uploads (`devmentor_uploads`). Back them up before upgrades. With an Ollama server already running on the host, Docker Desktop on macOS can use `http://host.docker.internal:11434`. On Linux, configure a private reachable Ollama endpoint; do not publish it publicly. The optional `ollama` compose profile persists models in `ollama_models`; to use it set `OLLAMA_BASE_URL=http://ollama:11434` in `.env.production`, then run `docker compose --env-file .env.production --profile ollama up -d` and fetch the required models with `docker compose --env-file .env.production exec ollama ollama pull qwen3:4b` and `docker compose --env-file .env.production exec ollama ollama pull nomic-embed-text`. The app container does not download models automatically.

Before serving, `scripts/run_prod.py` runs `reflex db migrate`; it initializes a fresh volume and is a no-op when the database is current. Review migration upgrade operations before each release and back up persistent volumes. The only checked-in migration currently creates the Reflex model tables and owner indexes.

Production host setup: use a dedicated VPS with persistent disk, HTTPS, WebSocket proxying, firewall rules and a private Ollama endpoint. Budget at least 8 vCPU and 16 GiB RAM as a starting point for CPU inference with Qwen3 4B plus embeddings; actual latency and memory depend on quantization, context and concurrency. A GPU-backed host is preferable for interactive latency. Keep only ports 80/443 public; bind the app to loopback and Ollama to a private interface. Set `REFLEX_TRUSTED_PROXY_HOPS` to the actual proxy count. Do not use ephemeral disks for SQLite or Chroma.

For a single-node VPS, install Docker Compose, Caddy, and Ollama using their official install instructions, create DNS for the app host, then:

```bash
git clone <reviewed-repository-url> DevMentor-AI
cd DevMentor-AI
cp -n .env.production.example .env.production
.venv/bin/python scripts/ensure_reflex_secret.py .env.production
# Edit .env.production: set the same HTTPS URL for REFLEX_DEPLOY_URL and
# REFLEX_API_URL, set REFLEX_CORS_ALLOWED_ORIGINS to that origin, and use
# OLLAMA_BASE_URL=http://ollama:11434 for the bundled Ollama service.
docker compose --env-file .env.production --profile ollama up -d --build
docker compose --env-file .env.production --profile ollama exec ollama ollama pull qwen3:4b
docker compose --env-file .env.production --profile ollama exec ollama ollama pull nomic-embed-text
docker compose --env-file .env.production restart devmentor
```

Copy `docs/Caddyfile.example` to the Caddy host config after replacing `mentor.example.com`, allow inbound 80/443, and reload Caddy. It proxies the combined Reflex production port and supports WebSocket upgrades. Wait for Compose to report healthy, then verify `https://<your-domain>/healthz`. Model downloads, frontend compilation and first inference may take longer than backend liveness startup. Back up named volumes before image upgrades. These steps are prepared but have not been run on a VPS.

Platform trade-offs checked 2026-12-18: Hugging Face lists 2 vCPU/16 GB CPU Basic at no hourly charge but paid GPU hardware starting at $0.40/hour; a continuously running T4 at that rate is about $292 per 730-hour month before storage and tax ([official pricing](https://huggingface.co/pricing)). Railway Free is capped at 0.5 GB RAM / 1 vCPU, while its Hobby plan supports more resources and persistent volume capacity with usage billing ([official pricing docs](https://docs.railway.com/pricing/plans)); the free tier is inadequate for Ollama. Render lists 1 CPU/2 GB at $25/month and disk-backed persistence on paid service plans ([official pricing](https://render.com/pricing)); separate Ollama resources would add cost. A dedicated VPS is the practical starting choice for persistent state and an externally hosted Ollama endpoint; price depends on region, CPU/GPU, disk, backups and bandwidth, so check the provider's current quote before purchasing. These are platform capability comparisons, not tested deployments. Hugging Face Spaces could host a container demo, but storage persistence, port routing and local inference performance must be validated for the selected hardware before using it for user data.

### Reproducible deployment configuration

```bash
cp -n .env.production.example .env.production
.venv/bin/python scripts/ensure_reflex_secret.py .env.production
# Set matching HTTPS REFLEX_DEPLOY_URL and REFLEX_API_URL,
# REFLEX_CORS_ALLOWED_ORIGINS,
# private OLLAMA_BASE_URL and persistent volume paths in .env.production.
docker compose --env-file .env.production build
docker compose --env-file .env.production up -d
```

For local development, keep the current startup command below; public mode stays off. No deployment has been made and no infrastructure has been purchased.

---

## Authors

**Saanvi Sahoo** — [github.com/saanvi-sahoo](https://github.com/saanvi-sahoo)

---

© 2026 DevMentor-AI — Your AI-powered coding mentor. Built with [Reflex](https://reflex.dev), [Groq](https://groq.com), and [Ollama](https://ollama.ai).

---

## DevMentor-AI Hybrid RAG Mini Project

The assignment RAG implementation is isolated in `codementor/rag_lab/` and keeps the existing code review, GitHub repository import, and legacy assistant available. The AI chat sidebar has a **RAG** toggle. When enabled, chat uses the local knowledge index; uploading `.txt`, `.md`, or `.py` files through the existing file explorer saves and indexes them. Turn RAG off to return to the original assistant flow.

This capstone retains **Reflex** because it is the existing application framework and provides the complete code-review workspace, state/events, responsive panels, and private workspace integration. `src/app.py` launches that same application. Streamlit and Gradio were not added because that would create a competing UI and duplicate functionality. **Instructor approval is required if the course checklist explicitly mandates Streamlit/Gradio rather than allowing the existing Reflex application.**

### Architecture

- **Ingestion:** LangChain `RecursiveCharacterTextSplitter` adds overlap and source, filename, language, document type, start offset, and chunk index metadata.
- **Embeddings and generation:** Ollama `nomic-embed-text` and `qwen3:4b`, both local. Qwen is configured with `num_ctx=8192`.
- **Vector store:** persistent local Chroma at `data/chroma`; content-derived IDs make repeat ingestion idempotent.
- **Retrieval:** Chroma vector search and BM25 keyword search, fused with Reciprocal Rank Fusion. Metadata filters are supported.
- **Grounding:** retrieved chunks are passed to Qwen with source markers. Only emitted citations matching retrieved source files are returned. Chroma relevance below `0.30` triggers a refusal; this threshold was calibrated against the small sample evaluation corpus.
- **Observability:** optional Langfuse 5.3.0 `CallbackHandler` on LangChain retrieval and model runs. Browser query/context tracing requires the explicit `LANGFUSE_PRIVATE_DATA_OPT_IN=true` setting; see the privacy section for data sent externally. Historical smoke trace exports are under `docs/langfuse_traces/`.

### Setup and run

Use Python **3.14** (the validated project/Docker runtime), an existing Ollama installation, and the `qwen3:4b` and `nomic-embed-text` models. Python 3.12 dependency installation was not validated in this workspace. From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
ollama pull qwen3:4b
ollama pull nomic-embed-text
[ -f .env ] || cp .env.example .env
.venv/bin/python scripts/ensure_reflex_secret.py
.venv/bin/python -m codementor.rag_lab.ingest
.venv/bin/python scripts/run_dev.py
```

If those Ollama models are already installed, skip the `ollama pull` commands. The application uses `http://127.0.0.1:11434` by default and does not start another Ollama server. Existing project dependencies install Reflex; `scripts/run_dev.py` starts the existing DevMentor-AI application with the RAG toggle and prevents a second development instance from sharing `.web` and `.states`.

After prerequisites, dependency installation, `.env` configuration, and model pulls, the reproducible single-command launch is `.venv/bin/python src/app.py` (equivalent to `.venv/bin/python scripts/run_dev.py`).

### Dataset provenance, chunking, and prompt

The academic corpus is five short, project-authored synthetic documents under `codementor/rag_lab/data/` (Python async, Chroma persistence, hybrid search, security, and testing). The corpus and `data/sample_queries.json` are released as CC0 1.0; provenance is recorded in `data/README.md`. No third-party corpus is copied, and no user uploads/history are included. Ingestion uses `RecursiveCharacterTextSplitter` with **850-character chunks and 120-character overlap**, stable content-derived chunk IDs, source/filename/language/document-type/chunk/start-offset metadata, `OllamaEmbeddings(nomic-embed-text)`, and persistent Chroma under `data/chroma`. A dry split of these current five short sample files produces **5 chunks**; this was not an embedding/index write. The ingestion command reports the actual indexed count when Ollama is reachable. `src/rag/ingest.py` delegates only to the existing idempotent implementation.

`src/config.py` re-exports the canonical `codementor.rag_lab.config.settings` values: `qwen3:4b`, `nomic-embed-text`, Ollama base URL, and `num_ctx=8192`. `src/prompts.py` owns prompt `devmentor-rag-grounded-answer` version `v1`; the existing pipeline consumes this prompt. If Langfuse is configured, synchronize the public academic prompt with `.venv/bin/python scripts/sync_langfuse_prompts.py`.

### Environment

`.env.example` documents the local model and optional Langfuse variables. Keep credentials only in the local, git-ignored `.env`; do not commit it. Langfuse is optional: leave `LANGFUSE_ENABLED=false` for local-only use. For Cloud set the host to your region URL; for self-hosting use your instance base URL. Set `LANGFUSE_PUBLIC_KEY` and `LANGFUSE_SECRET_KEY` locally. Never paste actual credentials into source code or documentation.

### Ingest and evaluate

```bash
.venv/bin/python -m codementor.rag_lab.ingest
.venv/bin/python -m codementor.rag_lab.test_e2e
.venv/bin/python -m evaluation.run_eval
.venv/bin/python src/rag/ingest.py
.venv/bin/python -m eval.run_eval
.venv/bin/python -m eval.run_langfuse_eval
```

The first three commands above are the established project commands. The required academic aliases do not implement another RAG path: `eval/dataset.json` and `eval/failure_case.md` are symlinks to the canonical files under `evaluation/`; `eval/run_eval.py` delegates to the existing runner and writes the fresh report and result in `eval/`.

`evaluation/dataset.json` contains 15 deterministic ground-truth cases. The latest full run used Qwen3 4B and nomic-embed-text:

| Metric | Result |
|---|---:|
| Retrieval Recall@4 | 1.000 |
| MRR | 1.000 |
| Source/citation correctness | 1.000 |
| Deterministic answer relevance | 0.919 |
| Refusal accuracy | 1.000 |
| Overall pass rate | 1.000 (15/15) |
| Mean latency | 21,847.1 ms |

Fresh local run on 2026-12-18: Qwen3 4B + nomic-embed-text, the 15 public cases, and a new temporary Chroma index. All 15 passed. The fresh case-level report/results are in `eval/report.md` and `eval/results.json`; the older `evaluation/results.json` and `evaluation/report.md` were preserved.

The privacy-isolation pass also reran all 15 cases with a fresh temporary Chroma index; its aggregates remain in `evaluation/privacy_isolation_metrics.json`. The current final container uses `DEVMENTOR_MAX_CONCURRENT_INFERENCE=1` on the 2-OCPU class machine; local development defaults are unchanged. An explicitly configured fallback is `OLLAMA_MODEL=qwen2.5-coder:1.5b` after pulling that model. It is not the default; the earlier optimizer benchmark found its complete-source output less reliable than Qwen3 4B.

The privacy-isolation regression run on 2026-12-17 passed **60 unit tests**. Release preparation passed **74**. This academic compliance pass passed **84 automated tests**, Python compilation, `pip check`, and `git diff --check`. Reflex migration status remains current. A production-mode ARM64 Docker image previously built and passed an isolated smoke test: the container became healthy, `/healthz` returned `{"status":"ok"}`, and `/` returned HTTP 200 with the home page rendered in a headless browser. This is local container validation only; no public deployment was performed. Existing application and Chroma data were preserved.

### Langfuse verification

A genuine Langfuse Dataset experiment ran all 15 public cases (dataset `devmentor-ai-academic-rag-15`, experiment ID `5dfa1e8ece1b66bc`). Locate it in the configured Langfuse dashboard under that dataset/run name. Its scores were Recall@4 **1.000**, MRR **1.000**, citation correctness **1.000**, deterministic answer relevance **0.919**, refusal accuracy **1.000**, overall pass **1.000 (15/15)**, and mean answer latency **16,835.8 ms**. The corrected e04 scorer result and initial failure are documented in `evaluation/failure_case.md`.

The Langfuse 5.3.0 `CallbackHandler` delivered 15 trace trees with `devmentor_rag_query`, `hybrid_retriever`, `BM25Retriever`, `VectorStoreRetriever`, and (for 14 answerable queries) `ChatOllama` generation observations. Model metadata identifies `qwen3:4b`; session IDs, tags, stage latency, and numeric token usage were present on the real generation observations (14/14). One example recorded 179 input / 512 output / 691 total tokens. Sanitized exports at `docs/langfuse_traces/academic_dataset_run.json` include trace IDs, span names/parents, timings, model, session/tags, usage and scores, while omitting all inputs and outputs. The first actual run is retained at `docs/langfuse_traces/academic_dataset_run_115eeb1697de563d.json`. The canonical prompt synchronized to Langfuse Prompt Management as `devmentor-rag-grounded-answer` v1.

### Limitations

The evaluation corpus is a small local sample, so its relevance threshold is not a general confidence calibration. Deterministic answer relevance uses token overlap and can undervalue good paraphrases. Cold model loads and larger files take longer; local native HTTP generation cannot be cancelled mid-inference, although stale optimization results are discarded. Langfuse scores are deterministic experiment evaluators, not an LLM judge. Reflex `.states` cleanup `FileNotFoundError` was not reproducible; use the single-instance launcher to prevent shared `.web`/`.states` collisions. Browser upload was not exercised in the earlier privacy-isolation pass because the available Reflex instance pointed at the user's existing Chroma index; authenticated private GitHub import remains untested.

### Security and privacy

**Hosted-service disclosure:** A local installation runs static checks and local Ollama inference on the developer's machine. On a public/hosted deployment, code, uploaded documents, questions, and model inference are processed on the DevMentor-AI server. Visitors' browsers do not run the models. If a cloud AI provider is selected, the relevant code/query is sent to that configured provider. The public deployment should display this disclosure before accepting uploads.

The backend creates a random anonymous workspace identity and stores it in a signed `HttpOnly`, `SameSite=Lax` cookie based on `REFLEX_SECRET_KEY`. Production HTTPS deployments receive the `Secure` cookie attribute. Reflex validates a `SessionToken` at the ASGI boundary; the workspace cookie is bound to that opaque session ID in `data/workspace_identity.sqlite3`. During Reflex's first socket connection, middleware also validates the framework's short-lived session-exchange token before binding it, covering the normal case where the socket opens before its cookie exchange finishes. State handlers resolve the owner from Reflex's verified `EventContext.session_token`, not request-local context or client state. This fixes the observed Analyze/History exception: Reflex processes events in a separate task, so the old ASGI `ContextVar` was not available to State handlers. Missing bindings fail closed, and a missing or tampered workspace cookie can be recovered from an already-bound verified Reflex session. The identity is never accepted from Reflex state, request parameters, IP addresses or browser fingerprints. It is not an account: clearing both the workspace and Reflex session cookies or changing browser profiles can prevent access to that workspace, while people sharing one browser profile share its workspace.

Audit history, saved snippets and chat-log rows have an additive nullable `owner_id` column. New rows are scoped to the verified cookie identity in every read, update, export and delete query. Existing rows remain NULL-owned and are not exposed or assigned to the first visitor. Existing databases are not reset. Workspace reset only deletes rows and RAG chunks with the current verified owner ID.

The session-to-workspace binding table is separate from audit records and Chroma. It is persistent, ignored by Git with other local SQLite files, and is not cleared by Workspace Reset so the same browser retains its identity. Fresh-browser tests verified first-visit Analyze, History persistence after refresh, independent-context audit isolation, and recovery after tampering with the workspace cookie.

User-uploaded RAG files and embeddings are scoped to the verified workspace. Vector search, evidence scoring and BM25 corpus construction are all filtered to that owner plus the bundled read-only sample knowledge base. Legacy uploaded vectors without an owner remain inaccessible. The old bundled sample entries are promoted to shared ownership only when their source path exactly matches a packaged sample file; that metadata-only migration does not remove or re-embed records. Upload files are stored under `codementor/rag_lab/uploads/<workspace-id>/` and the persistent vector database remains under `data/chroma/` by default. Both paths are ignored by Git.

Langfuse is disabled for browser RAG requests by default, even when its credentials are configured, because LangChain traces can contain the query, prompt context and retrieved document text. To opt in explicitly, set `LANGFUSE_ENABLED=true` and `LANGFUSE_PRIVATE_DATA_OPT_IN=true` in the local `.env`; this sends query and retrieved content to the configured Langfuse instance. The anonymous workspace identity is not added to telemetry. Earlier trace evidence in `docs/langfuse_traces/` predates this privacy default and documents only the earlier smoke run; it is not evidence that new private traces are currently being sent.

GitHub public imports retrieve source over verified HTTPS; a personal access token is optional and needed only for private repositories or higher rate limits. Do not place tokens in source code or commit `.env`. Local code execution runs user-selected code directly on the developer machine, so only run code you trust; public deployment mode blocks it.

### Troubleshooting

- **Second-instance refusal:** stop the existing app before launching another. `scripts/run_dev.py` intentionally refuses duplicate workspace workers because Reflex shares state/web output directories.
- **Container restart during first boot:** the production image includes `unzip` for Reflex's Bun bootstrap. If building a customized image, retain this utility; first boot also compiles the Reflex frontend and requires package-registry access.
- **GitHub SSL certificate verification:** use the project `.venv` and reinstall requirements so the pinned `certifi` trust bundle is present. TLS hostname and certificate checks remain enabled.
- **Ollama unavailable or model missing:** verify `curl http://127.0.0.1:11434/api/tags`, then install `qwen3:4b` and `nomic-embed-text` only if missing. DevMentor-AI does not start a second Ollama daemon.
- **Optimization timeout:** the original code remains in the editor. Retry after the model is warm or with a smaller file; output is never applied without preview and confirmation.

### Capstone submission artifacts

- **10-minute demonstration video:** `[add recorded video URL here — not recorded]`
- **Live deployment:** `[add public HTTPS URL here — not deployed]`
- Timed presentation plan: [`docs/demo_script.md`](docs/demo_script.md)
- Requirement-to-file/evidence map: [`docs/submission_checklist.md`](docs/submission_checklist.md)
- Academic compatibility entry points: `src/` and `eval/`; implementation remains canonical under `codementor/rag_lab/` and `evaluation/`.
