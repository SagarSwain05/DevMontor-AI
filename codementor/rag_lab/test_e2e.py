"""Model-backed smoke test isolated from the user's persistent Chroma index."""
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from .config import settings, check_ollama_models
from .pipeline import ingest_documents, retrieve, answer, REFUSAL

DATA = Path(__file__).parent / "data"


def run():
    state = check_ollama_models()
    if not state.get("available") or not state.get("llm") or not state.get("embedding"):
        raise RuntimeError(f"Ollama/model check failed: {state}")
    import codementor.rag_lab.pipeline as pipeline
    with TemporaryDirectory(prefix="devmentor-rag-e2e-") as temp:
        pipeline.settings = replace(settings, chroma_path=str(Path(temp) / "chroma"),
                                    collection="e2e_knowledge")
        files = sorted(p for p in DATA.iterdir() if p.suffix in {".txt", ".md", ".py"})
        count = ingest_documents(files)
        assert count >= len(files), f"expected chunks from all docs; got {count}"
        ingest_documents(files)
        from codementor.rag_lab.pipeline import _store
        total = _store()._collection.count()
        assert total == count, f"duplicate records: indexed={count} persistent count={total}"
        cases = [
            ("What does asyncio.gather do?", "python_async.md"),
            ("Why use stable IDs when ingesting a Chroma collection?", "chroma_persistence.txt"),
            ("What does BM25 retrieve well?", "rag_hybrid.md"),
            ("How should leaked API keys be handled?", "security.txt"),
            ("How does pytest discover a test function?", "testing.py"),
        ]
        results = []
        for query, expected in cases:
            docs = retrieve(query, k=3)
            assert docs and any(expected in d.metadata.get("filename", "") for d in docs), (query, [d.metadata for d in docs])
            result = answer(query, session_id="rag-e2e")
            assert result["retrieved"] and expected in " ".join(x["source"] for x in result["retrieved"])
            assert result["citations"] and all(Path(c).is_file() for c in result["citations"])
            results.append((query, result))
        filtered = retrieve("BM25 vector RRF", filters={"document_type": "md"}, k=4)
        assert filtered and all(d.metadata["document_type"] == "md" for d in filtered)
        unknown = answer("What is the capital of Atlantis?", session_id="rag-e2e")
        print(f"INGEST docs={len(files)} chunks={count} persistent_count={total} path={pipeline.settings.chroma_path}")
        for query, result in results:
            print(f"Q: {query}\nA: {result['answer']}\nCITATIONS: {result['citations']}\nLATENCY_MS: {result['latency_ms']}")
        print(f"FILTER md results={len(filtered)}; REFUSAL={unknown['answer']}")
        assert REFUSAL.lower() in unknown["answer"].lower(), unknown["answer"]
        print("PASS: isolated ingest, persistence/idempotency, hybrid relevance, filters, citations, 5 generations, refusal")


if __name__ == "__main__":
    run()
