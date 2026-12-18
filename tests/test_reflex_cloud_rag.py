from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch


def _embedding(text: str, dimensions: int = 768) -> list[float]:
    vector = [0.0] * dimensions
    for token in set(__import__("re").findall(r"[a-z0-9_]+", text.lower())):
        slot = int(hashlib.sha256(token.encode()).hexdigest()[:8], 16) % dimensions
        vector[slot] += 1.0
    norm = sum(value * value for value in vector) ** 0.5 or 1.0
    return [value / norm for value in vector]


class _Response:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self):
        return json.dumps(self.payload).encode()


class ReflexCloudRagTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="devmentor-cloud-test-")
        self.db_path = Path(self.temp.name) / "rag.sqlite3"
        self.env = patch.dict(os.environ, {
            "DEVMENTOR_CLOUD_MODE": "true",
            "DEVMENTOR_CLOUD_RAG_DB": str(self.db_path),
            "GEMINI_API_KEY": "test-key",
            "GROQ_API_KEY": "test-key",
            "LANGFUSE_ENABLED": "false",
        })
        self.env.start()
        from codementor.rag_lab import cloud_pipeline
        self.cloud = cloud_pipeline

        def fake_urlopen(request, timeout=0):
            body = json.loads(request.data)
            vectors = []
            for item in body["requests"]:
                text = item["content"]["parts"][0]["text"]
                vectors.append({"values": _embedding(text)})
            return _Response({"embeddings": vectors})

        self.url_mock = patch("urllib.request.urlopen", side_effect=fake_urlopen)
        self.url_mock.start()

    def tearDown(self):
        self.url_mock.stop()
        self.env.stop()
        self.temp.cleanup()

    def test_consent_is_required_before_remote_embedding(self):
        with self.assertRaisesRegex(self.cloud.CloudRAGError, "Allow external AI"):
            self.cloud._embed_texts(["private source"], task="document", consent=False)

    def test_ingestion_is_idempotent_and_preserves_metadata(self):
        source = Path(self.temp.name) / "vector_search.py"
        source.write_text("BM25 and vector search results are combined using reciprocal rank fusion.", encoding="utf-8")
        owner = "a" * 32
        first = self.cloud.ingest_documents([source], owner_id=owner, external_consent=True)
        second = self.cloud.ingest_documents([source], owner_id=owner, external_consent=True)
        self.assertEqual(first, 1)
        self.assertEqual(second, 1)
        db = self.cloud._connect()
        try:
            rows = db.execute("SELECT * FROM rag_chunks").fetchall()
        finally:
            db.close()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["filename"], "vector_search.py")
        self.assertEqual(rows[0]["language"], "python")
        self.assertEqual(rows[0]["owner_id"], owner)
        self.assertEqual(rows[0]["embedding_model"], self.cloud.EMBEDDING_MODEL)

    def test_hybrid_retrieval_metadata_filter_and_owner_isolation(self):
        py_file = Path(self.temp.name) / "vector_search.py"
        md_file = Path(self.temp.name) / "other.md"
        py_file.write_text("Stable identifiers prevent duplicate vector records during ingestion.", encoding="utf-8")
        md_file.write_text("Vector distance ranks semantically similar documents.", encoding="utf-8")
        owner = "b" * 32
        self.cloud.ingest_documents([py_file, md_file], owner_id=owner, external_consent=True)
        result = self.cloud.retrieve("How does vector retrieval prevent duplicate records?", owner_id=owner,
                                     filters={"language": "python"}, external_consent=True)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["metadata"]["filename"], "vector_search.py")
        self.assertEqual(result[0]["metadata"]["language"], "python")
        self.assertEqual(self.cloud.retrieve("duplicate vector records", owner_id="c" * 32,
                                             external_consent=True), [])

    def test_generation_returns_real_source_reference_and_refuses_unsupported_query(self):
        source = Path(self.temp.name) / "hybrid.md"
        source.write_text("Hybrid search combines BM25 keyword ranking with vector similarity by Reciprocal Rank Fusion.", encoding="utf-8")
        owner = "d" * 32
        self.cloud.ingest_documents([source], owner_id=owner, external_consent=True)

        class FakeChatOpenAI:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            def invoke(self, prompt, config=None):
                self_prompt = str(prompt)
                if "capital of Neptune" in self_prompt:
                    return SimpleNamespace(content="I don't have enough information in the indexed sources to answer that.", usage_metadata=None)
                self.assert_prompt = self_prompt
                return SimpleNamespace(content="Hybrid retrieval merges BM25 and vector rankings with Reciprocal Rank Fusion.",
                                       usage_metadata={"input_tokens": 30, "output_tokens": 12})

        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

        fake_module = SimpleNamespace(ChatOpenAI=FakeChatOpenAI)
        with patch.dict("sys.modules", {"langchain_openai": fake_module}), \
             patch("codementor.services.gemini_service._get_client",
                   return_value=(FakeOpenAI(), "groq", "qwen/qwen3.8-27b")):
            answer = self.cloud.answer("BM25 and vector ranking Reciprocal Rank Fusion", owner_id=owner,
                                       external_consent=True)
            refusal = self.cloud.answer("What is the capital of Neptune?", owner_id=owner,
                                        external_consent=True)
        self.assertIn("Reciprocal Rank Fusion", answer["answer"])
        self.assertEqual(answer["citations"], [f"workspace/{source.name}"])
        self.assertIn(source.name, answer["answer"])
        self.assertIn("enough information", refusal["answer"])
        self.assertEqual(refusal["citations"], [])

    def test_cloud_model_selection_never_falls_back_to_ollama_or_openai(self):
        from codementor.services import gemini_service
        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
        with patch.dict(os.environ, {"DEVMENTOR_CLOUD_MODE": "true", "GROQ_API_KEY": "", "OPENAI_API_KEY": "paid-key"}), \
             patch.object(gemini_service, "_ollama_running", side_effect=AssertionError("must not probe Ollama")), \
             patch.object(gemini_service, "_load_openai_sdk", return_value=(FakeOpenAI, None, None)):
            self.assertEqual(gemini_service._get_client(), (None, "none", ""))

    def test_cloud_provider_selects_configured_free_qwen_model(self):
        from codementor.services import gemini_service
        class FakeOpenAI:
            def __init__(self, **kwargs):
                self.kwargs = kwargs
        with patch.dict(os.environ, {"DEVMENTOR_CLOUD_MODE": "true", "GROQ_API_KEY": "test-key"}), \
             patch.object(gemini_service, "_load_openai_sdk", return_value=(FakeOpenAI, None, None)):
            client, backend, model = gemini_service._get_client()
        self.assertIsInstance(client, FakeOpenAI)
        self.assertEqual(backend, "groq")
        self.assertEqual(model, "qwen/qwen3.8-27b")
        self.assertEqual(client.kwargs["timeout"], 45)
        self.assertEqual(client.kwargs["max_retries"], 0)


if __name__ == "__main__":
    unittest.main()
