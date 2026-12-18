# Local application feature inventory for the hosted edition

Audited from `codementor/codementor.py`, `codementor/pages/`,
`codementor/components/`, `codementor/state.py`, and the service modules on the
`rag-mini-project` branch. The hosted edition is a functional port of these workflows,
not a generic chatbot. Reflex remains the source application and is not changed.

| Local screen/workflow | Existing implementation | Hosted implementation | Constraint/status |
| --- | --- | --- | --- |
| Home/dashboard | `pages/home.py`, shared navbar and hero | Landing/dashboard tab with direct workspace navigation | UI port |
| Coding workspace | Three-column explorer, editor, assistant, resizable bottom panels | Implemented Gradio Blocks workspace with editor, file list, assistant, tabbed results and responsive CSS | Browser layout differs from Reflex; resize behavior must be tested |
| Code editor | `components/code_editor.py`, `State.code`, file/language state | Gradio `Code`, language/file selector, current-source state | Preserve active source snapshot across actions |
| Run Code | `services/code_runner.py` | Disabled in public mode with the existing safety message | Server-side arbitrary execution remains off |
| Analyze | `analysis_service.analyze_source` | Reuses copied source service for syntax/lint/style/security/complexity findings | Deterministic and available without GPU |
| Quality score | `quality_scoring.score_analysis` | Reuse the same algorithm/version and show coverage state | Must not present partial scores as complete |
| AI recommendations | `gemini_service.get_optimization_suggestions` via local Ollama | Qwen ZeroGPU wrapper using the existing prompt/response contract | Qwen-backed structured recommendations; actual cloud inference evaluation remains pending |
| Optimization | `gemini_service.generate_optimized_code`, validation and stale-source guard in state | Qwen output parsed and validated; explicit preview/apply/revert; audit stores validated optimization | Never apply automatically; preserve complete-file validation |
| Control flow | AST summaries and `cfg_service.generate_cfg` | Reuses AST/CFG implementation and displays returned graph | Python only; no fabricated graph on parse errors |
| GitHub import | `github_service` URL/tree/file fetch; repo state and scan handlers | Bounded GitHub HTTPS import; optional request-only user PAT supports private repos; real files appear in editor and are scanned by shared analyzers | Arbitrary local server-directory scan and token persistence are excluded |
| Assistant chat | `gemini_service.chat_with_ai`, code context, quick prompts, beginner toggle | Qwen-backed assistant with beginner toggle and bounded conversation context | Generation parity and token budget still require evaluation |
| Hybrid RAG | `rag_lab.pipeline`: recursive splitting, metadata filters, BM25 + Chroma vector retrieval, RRF, citations/refusal | Same chunk settings and RRF with Nomic SentenceTransformer embeddings and isolated Chroma metadata | Space filesystem is ephemeral on free hosting; user documents are not guaranteed across restart |
| RAG upload | Reflex upload handler, owner-scoped paths and local index | TXT/Markdown/Python ingestion; stable IDs, per-workspace metadata filtering and re-ingestion | No private local files are bundled; user uploads stay within that hosted session owner |
| History | SQLite `audit_store`, signed Reflex workspace identity | Reuses audit store with opaque hosted session owner; stores analysis, recommendation summary and optimization result | Hosted filesystem is ephemeral; persistence across Space restart is not guaranteed without paid storage |
| Evaluation | 15 curated cases and deterministic local scoring | Password-gated, resumable cloud evaluation batches capped at three cases per run | Requires operator-configured Space secret and free ZeroGPU quota; no paid hardware |
| Settings | Ollama model/health, GitHub token, privacy/history controls | Hosted model/status, appearance and privacy disclosure | No Ollama-on-Mac dependency, no API key entry for inference |
| About/docs | `pages/about.py`, technology and privacy copy | About/help section with model, privacy and hosting limits | Must disclose server-side processing and ephemeral storage |

## Current release verification notes

- Public Run Code remains intentionally disabled; no user code is executed on the Space server. Browser-side Pyodide execution has not been implemented or browser-verified.
- The latest source repair moves theme/CSS configuration to the Gradio 6 `launch()` API and presents analysis findings and the weighted quality score as readable Markdown, with raw diagnostics in collapsed accordions.
- Optimization apply starts disabled and is enabled only after a complete validated candidate is returned. Generation failures and stale-source checks preserve the current editor content.
- Model errors now distinguish quota, rate limiting, timeout, and GPU task failure. Longer ZeroGPU durations are declared per existing generation budget; quota availability and live generation success remain unverified.
- Local Gradio 6.33.1 UI construction and package unit tests passed. Remote static analysis/quality API checks passed for one identical sample on both Spaces. Interactive browser tests and GPU-backed feature tests remain pending.

## Security constraints retained

- No shell execution or arbitrary code execution in public mode.
- No scanning arbitrary paths on the Space host.
- GitHub import is limited to validated HTTPS GitHub endpoints and bounded files.
- Workspace owner IDs are server-issued/verified; client-supplied owner IDs are not trusted.
- Chroma and audit queries always include the workspace owner filter; bundled sample data is public and shared.
- The hosted adaptation does not implement Langfuse trace export; local Reflex tracing remains unchanged.
- No local `.env`, database, Chroma directory, uploaded files, source history, or credentials are part of the export allowlist.

## Hosted limitations to disclose

Hugging Face ZeroGPU is an inference service, not a persistent database host. On free ephemeral storage, per-workspace uploaded documents and audit history can be lost when the Space restarts. The cloud UI is a Gradio adaptation; it cannot be pixel-identical to Reflex. Local-only features (running code and scanning a local directory) remain disabled by design.
