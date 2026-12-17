# Langfuse trace evidence

A real query was sent to the configured Langfuse Cloud and verified through the current v2 observations API. The sanitized evidence is in `verified_trace.json`; it contains span names, trace/session identifiers, and timing metadata only, with no prompts, answers, or credentials. The trace had `hybrid_retriever`, `VectorStoreRetriever`, `BM25Retriever`, and `ChatOllama` observations under the same trace ID/session.

The installed integration is Langfuse 5.3.0 (`langfuse.langchain.CallbackHandler`). `CallbackHandler(trace_context={"trace_id": ...})` links independent LangChain invocations into one trace. Credentials are loaded from local environment variables (the application loads `.env` without overriding already-set variables).

For Langfuse Cloud, set `LANGFUSE_ENABLED=true`, `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, and `LANGFUSE_HOST` to your Cloud region URL in an untracked `.env`. For self-hosting, set `LANGFUSE_HOST` to the instance base URL. Never commit credentials. Run `.venv/bin/python -m codementor.rag_lab.test_langfuse` to send another real query. Verify the resulting trace in the dashboard before claiming delivery.

The local Ollama response provides token usage, but the verified Langfuse observations did not include token usage values. Langfuse delivery of token counts therefore remains unverified/not available for this model integration. Latency is returned by the pipeline; individual observation latency fields from the Cloud API may be absent.
