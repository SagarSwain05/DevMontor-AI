---
title: DevMentor-AI · Your AI-powered coding mentor
emoji: 🧑‍💻
colorFrom: blue
colorTo: purple
sdk: gradio
sdk_version: 6.33.1
python_version: "3.12"
app_file: app.py
pinned: false
---

# DevMentor-AI

A hosted companion to the original Reflex application. It reuses the project's static analyzers, quality scoring, optimization validator, AST control-flow service, public GitHub fetcher, audit store, RAG chunking and grounded-answer prompt. The Hugging Face interface is implemented with Gradio Blocks because ZeroGPU supports Gradio Spaces.

**Inference and embedding run on this hosted server, not in your browser or on your device.** Do not upload credentials, private keys, or content you are not authorized to share. The app uses anonymous signed browser workspaces, not user accounts.

## Hosted features

- Deterministic code analysis, actionable findings, and a quality score without GPU inference.
- On-demand Qwen3 4B Thinking recommendations, coding assistance, and validated optimization previews. Applying a candidate requires explicit confirmation; apply/revert checks the original source.
- Python AST control-flow visualization.
- Bounded public GitHub import; private repositories are supported with an optional user-supplied fine-grained read-only token that is sent only for that request and is not persisted.
- TXT, Markdown, and Python knowledge ingestion; local Nomic embeddings, persistent Chroma vectors, BM25, Reciprocal Rank Fusion, metadata filters, source citations, and evidence-based refusal.
- Browser-scoped audit history with source snapshots, quality results, and optimization metadata.
- A password-gated 15-case cloud evaluation that runs at most three new cases per batch and resumes from a downloaded checkpoint.

Arbitrary code execution and scans of server directories are disabled in public mode. The hosted UI is a functional adaptation and is not pixel-identical to Reflex. The complete local app remains in the repository; this hosted adaptation does not currently export Langfuse traces.

## Models and retrieval

- **Generation:** `Qwen/Qwen3-4B-Thinking-2507`, pinned revision `768f209d9ea81521153ed38c47d515654e938aea`, BF16, 8,192-token context. The RAG response cap is 512 generated tokens, matching local `num_predict=512`; internal reasoning is withheld. ZeroGPU runs only on submitted generation actions.
- **Embeddings:** `nomic-ai/nomic-embed-text-v1.5` revision `e9b6763023c676ca8431644204f50c2b100d9aab` with model code revision `7710840340a098cfb869c4f65e87cf2b1b70caca`, CPU execution, normalized 768-dimensional vectors, raw text to match the local Ollama pipeline's lack of query/document prefixes.
- **Chunking:** recursive character splitter, 850 characters with 120 overlap.
- **Hybrid retrieval:** Chroma vector results and BM25 are combined with Reciprocal Rank Fusion (`k=60`). Both retrieval paths receive the workspace and document-type metadata filter.
- Context is packed by whole chunks. If question, evidence, and output budget do not fit the 8,192-token window, the request fails clearly rather than silently truncating evidence.

The hosted Nomic CPU probe returned 768-dimensional normalized embeddings and retrieved the expected source first for 5/5 fixed probes (Recall@4 1.000, MRR 1.000). It did **not** establish numeric embedding parity: measured mean pairwise cosine delta was 0.0441, maximum delta 0.1034, top-four set overlap 0.90, and ordered top-four matches 0/5. The unchanged 15-case evaluation for this hosted app is pending.

The project-authored sample knowledge files are shipped under `codementor/rag_lab/data/`. User uploads are indexed under the signed workspace owner. Re-ingestion uses stable IDs and replaces stale chunks for a changed file.

## Safety and data

- Qwen and Nomic are public model checkpoints; no paid inference API is required.
- Hugging Face processes uploaded source and prompts on its servers. Model loading and generation use the Space's ZeroGPU allocation.
- Uploaded files, SQLite audits, and Chroma data live in the Space filesystem. Free Space storage is ephemeral; runtime replacement can erase them. The container image includes only the five approved public sample documents, never a local database, upload, credential, or Chroma runtime index.
- Workspace IDs are random server-issued values signed by a process secret. For a stable identity during runtime replacement, configure the Space secret `DEVMENTOR_WORKSPACE_SIGNING_KEY` with a securely generated random value of at least 32 bytes. Without it, a Space restart safely invalidates old browser identities.
- Langfuse tracing is not implemented in this hosted adaptation. The local Reflex application retains its optional integration. Never place tracing credentials in this repository.
- Free ZeroGPU quota and queue availability vary. A quota API check was unavailable in this environment (HTTP 403); do not infer that further GPU evaluation is free from the prior single successful probe.

## Deploy

This repository's source of truth remains the local Reflex application. The Space package is allowlisted in `export_smoke.py`; its exporter copies only reviewed app files and public sample docs into a new/empty directory. From a project checkout with Hugging Face CLI authentication configured:

```bash
python deploy/hf_zerogpu_smoke/export_smoke.py /tmp/devmentor-space-export
cd /tmp/devmentor-space-export
git init
git branch -M main
git add .
git commit -m "Deploy DevMentor-AI hosted app"
git remote add origin https://huggingface.co/spaces/sagarswain/DevMentor-AI
git push -u origin main
```

Configure the Space hardware as **ZeroGPU (`zero-a10g`)** before GPU-backed generation. Do not select paid hardware. Allow the Space to build and reach `RUNNING`; verify `/` before testing inference. The package pins Python-3.12-compatible core model and LangChain dependencies in `requirements.txt`. The Gradio, Torch, and `spaces` integration are provided by the Hugging Face ZeroGPU image.

## Troubleshooting

If a Space build reports a dependency conflict between Transformers and SafeTensors, keep the tested pair `transformers==5.17.0` and `safetensors==0.8.0`. Review the latest Space build logs before changing the other pins. For Gradio 6, `gr.Chatbot` uses message dictionaries by default; do not pass the removed `type="messages"` argument.

## Validation status

### Current deployment repair

The latest stabilization fixes Gradio 6 theme/CSS initialization (Gradio 6 expects
these launch options on `launch()`, not `Blocks()`), replaces raw JSON as the
primary analysis display with severity summaries and a weighted quality dashboard,
and keeps JSON diagnostics collapsed. Apply Optimization starts disabled and is
enabled only after a complete candidate passes validation; failed generation and
stale-source checks leave the editor unchanged. Model failures now distinguish
quota exhaustion, rate limits, timeouts, and GPU task failures in the UI, without
automatic retries or exposing provider exception text. ZeroGPU action durations
are bounded per generation type to accommodate the existing output budgets. These
are source and handler fixes; they do not establish that free GPU quota is
currently available or that generation succeeds on the live Space.

History entries label the overall quality score separately from the legacy
style-only score, avoiding confusion between those two metrics.

Automated package tests and a local Gradio 6.33.1 Blocks construction check pass.
Live, non-generation handler checks have verified analysis/quality parity for one
fixed sample in both Spaces. Interactive browser tests of the latest package and
GPU-backed recommendations, optimization, chat, and generated RAG answers remain
pending; no inference result is claimed by these checks.

The first full-app Space build found a real dependency mismatch: Transformers 5.17.0 requires `safetensors>=0.8.0`, while the first package pinned 0.7.0. The pin is corrected to 0.8.0, and the full Space dependency set passed a Python 3.12 `pip --dry-run` resolution. The next runtime startup exposed a Gradio 6 incompatibility because `Chatbot(type=...)` is no longer accepted; removing that argument fixed startup. A live Gradio client check then found and fixed a metadata-filter mismatch between the `markdown` UI option and `.md` chunk metadata. The deployed primary Space now starts as `RUNNING` on `zero-a10g`.

On 2026-12-18, remote Gradio client checks passed for static analysis, quality score output, control-flow generation, audit retrieval/opening and cross-workspace history isolation. A temporary TXT upload was indexed and removed, and the unmatched-filter refusal returned `model_called: false`. A public `psf/requests` GitHub import returned 30 source files and reported 28 with findings; the returned file populated the editor. Markdown-only retrieval returned two `.md` chunks, while an unrelated query was refused without generation. These are deployed handler/API checks, not a claim of interactive-browser coverage. Interactive browser testing, AI recommendations, optimization, chat, cited generated RAG answers and the hosted 15-case generation evaluation remain pending because the Hugging Face quota endpoint returned HTTP 403 and available free GPU minutes could not be verified.

- User-reported compatibility probe: Qwen3-4B-Thinking-2507 on NVIDIA RTX PRO 6000 Blackwell, BF16, 8,192 context; 226 input tokens, 294 output tokens, completed cited answer, 9.773 s inference, 30.083 tokens/s, 18.34 s startup, ~7,857 MB peak GPU memory. This is the user's manually executed probe, not a test repeated or independently observed in this package.
- User-reported CPU Nomic probe completed with 768-dimensional embeddings. The recorded five-query retrieval and parity metrics above come from the prior probe evidence.
- The source-package unit tests use an isolated temporary Chroma collection and do not call GPU inference. They must be run from the source repository before export; they are not included in the public Space image. For the hosted 15-case evaluation, an operator may configure a Space secret named `DEVMENTOR_EVALUATION_KEY` with at least 32 random bytes. This reveals a password-protected evaluator that runs at most three new cases per batch. Download the results checkpoint and upload it to resume after a later free-quota window. The key is not returned to the browser or written to disk.
- Full application browser acceptance and 15-case cloud generation evaluation are pending. No cloud generation evaluation scores are claimed.

For implementation details and the local feature mapping, see [`FEATURE_INVENTORY.md`](FEATURE_INVENTORY.md) in the source deployment package, and [`parity_manifest.json`](parity_manifest.json) for measured compatibility evidence.
