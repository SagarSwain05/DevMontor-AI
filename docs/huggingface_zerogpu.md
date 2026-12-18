# Hugging Face ZeroGPU edition

The original Reflex/Ollama application remains the primary academic edition. A separate Gradio package is deployed as a preliminary hosted companion on free Hugging Face ZeroGPU.

## Current public status

- Primary Space: [Sagar's DevMentor-AI](https://huggingface.co/spaces/sagarswain/DevMentor-AI) · [standalone app](https://sagarswain-devmentor-ai.hf.space). It is running on free `zero-a10g`; its page, config and theme endpoints returned HTTP 200. Remote CPU-side checks passed for static analysis, quality output, control flow, workspace-scoped history, temporary TXT ingestion/removal, refusal, Markdown metadata filtering, and public GitHub import.
- Secondary Space: [Saanvi's DevMentor-AI](https://huggingface.co/spaces/saanvisahoo26/DevMentor-AI) · [standalone app](https://saanvisahoo26-devmentor-ai.hf.space). Commit `ffa3cf4799cbfbc709f9cf4f8cef9ccb68c1faf7` is published and verified on `main`. It is running on free `zero-a10g`; page, config, and theme endpoints returned HTTP 200. Workspace initialization, static analysis, quality output, and control-flow checks passed remotely.
- The two Spaces use identical allowlisted application-source files; their README metadata and deployment URLs are Space-specific.
- The cloud 15-case generation evaluation, live recommendations, optimization, chat, and generated citation checks remain pending. The ZeroGPU quota endpoint returned HTTP 403; no further model calls are made until free quota is verified.
- Hosted Langfuse trace delivery is not implemented in this adaptation. The local Reflex edition retains its optional, verified Langfuse integration and its separate evaluation evidence.

These cloud API checks are not interactive-browser acceptance tests and are not RAG accuracy metrics. Theme configuration and navigation components were verified through the served Gradio config; no screenshot-based visual check was available. The local academic results in the main README are not cloud results.

## Hosted configuration and limitations

The Space package is in the [`deploy/hf_zerogpu_smoke/` source branch](https://github.com/saanvi-sahoo/DevMentor-AI/tree/deploy/huggingface-zerogpu/deploy/hf_zerogpu_smoke/). It uses Gradio 6 on Python 3.12, Qwen/Qwen3-4B-Thinking-2507 in BF16 with an 8,192-token context, and CPU Nomic embeddings. It preserves the hybrid Chroma/BM25 RRF retrieval and grounded citation/refusal logic. Qwen model calls require free `zero-a10g` ZeroGPU and may queue or be unavailable when free quota is exhausted; no paid hardware or API is part of the deployment.

Each Space has an independent filesystem. The image contains only the approved public sample documents; it excludes local indexes, uploaded files, audit databases, workspace identities, logs, and credentials. Free Space storage is ephemeral. Do not upload secrets or information you are not authorized to process on Hugging Face infrastructure. Arbitrary code execution and arbitrary server-directory scans are disabled.

The Space's README documents setup and the bounded, resumable three-case evaluation workflow. Do not publish any evaluation metrics until the full unchanged 15-case cloud evaluation has run and its result file has been reviewed.
