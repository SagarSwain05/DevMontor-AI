import json
from pathlib import Path
import unittest
from unittest.mock import patch

from src.config import EMBEDDING_MODEL, NUM_CTX, RAG_MODEL, settings
from src.prompts import PROMPT_NAME, PROMPT_VERSION, RAG_SYSTEM_PROMPT, build_rag_prompt


ROOT = Path(__file__).resolve().parents[1]


class AcademicSubmissionTests(unittest.TestCase):
    def test_config_facade_reuses_qwen_nomic_and_context_settings(self):
        self.assertEqual(RAG_MODEL, settings.llm_model)
        self.assertEqual(EMBEDDING_MODEL, settings.embedding_model)
        self.assertEqual(NUM_CTX, settings.num_ctx)
        self.assertEqual(RAG_MODEL, "qwen3:4b")
        self.assertEqual(EMBEDDING_MODEL, "nomic-embed-text")
        self.assertEqual(NUM_CTX, 8192)

    def test_canonical_versioned_prompt_includes_evidence_and_question(self):
        prompt = build_rag_prompt("[SOURCE: sample.md]\nEvidence", "What is RRF?")
        self.assertIn("I don't have enough information", prompt)
        self.assertIn("[SOURCE: sample.md]", prompt)
        self.assertIn("Question: What is RRF?", prompt)
        self.assertTrue(PROMPT_NAME)
        self.assertEqual(PROMPT_VERSION, "v1")
        self.assertIn("Do not invent sources", RAG_SYSTEM_PROMPT)

    def test_required_dataset_path_resolves_to_fifteen_ground_truth_cases(self):
        cases = json.loads((ROOT / "eval" / "dataset.json").read_text())
        self.assertEqual(len(cases), 15)
        self.assertTrue(all(c.get("expected_answer") and c.get("expected_behavior") for c in cases))

    def test_public_sample_data_has_provenance_and_approved_query_set(self):
        provenance = (ROOT / "data" / "README.md").read_text()
        self.assertIn("CC0 1.0", provenance)
        queries = json.loads((ROOT / "data" / "sample_queries.json").read_text())
        self.assertGreaterEqual(len(queries), 5)
        self.assertTrue(any(row["behavior"] == "refuse" for row in queries))

    def test_ingestion_entrypoint_delegates_only_the_canonical_sample_files(self):
        from src.rag import ingest as entrypoint
        with patch.object(entrypoint, "ingest_documents", return_value=8) as ingest:
            self.assertEqual(entrypoint.main(), 0)
        paths = ingest.call_args.args[0]
        self.assertEqual(len(paths), 5)
        self.assertTrue(all(path.resolve().parent == entrypoint.SAMPLE_DATA.resolve() for path in paths))

    def test_evaluation_entrypoint_delegates_and_targets_academic_results(self):
        import eval.run_eval as entrypoint
        with patch.object(entrypoint, "_canonical_main", return_value=None) as runner:
            self.assertEqual(entrypoint.main(), 0)
        self.assertEqual(runner.call_args.kwargs["output_dir"], ROOT / "eval")
        self.assertTrue((ROOT / "eval" / "run_eval.py").is_file())

    def test_app_entrypoint_targets_existing_reflex_launcher(self):
        import src.app as entrypoint
        with patch.object(entrypoint.subprocess, "call", return_value=0) as call:
            self.assertEqual(entrypoint.main(), 0)
        self.assertEqual(call.call_args.args[0][-1], "scripts/run_dev.py")
        self.assertEqual(Path(call.call_args.kwargs["cwd"]), ROOT)

    def test_installed_langfuse_callback_maps_native_ollama_usage_metadata(self):
        from langchain_core.messages import AIMessage
        from langchain_core.outputs import ChatGeneration, LLMResult
        from langfuse.langchain.CallbackHandler import _parse_usage

        response = LLMResult(
            generations=[[ChatGeneration(message=AIMessage(
                content="answer",
                usage_metadata={"input_tokens": 31, "output_tokens": 7, "total_tokens": 38},
            ))]],
            llm_output=None,
        )
        self.assertEqual(_parse_usage(response), {"input": 31, "output": 7, "total": 38})

    def test_public_trace_filter_allows_only_the_packaged_sample_sources(self):
        from codementor.rag_lab.pipeline import _academic_sample_filter
        clause = _academic_sample_filter({"document_type": "md"})
        source_clause = clause["$and"][0]["source"]["$in"]
        self.assertEqual(len(source_clause), 5)
        self.assertTrue(all(Path(path).parent == (ROOT / "codementor/rag_lab/data").resolve()
                             for path in source_clause))
        self.assertEqual(clause["$and"][1], {"document_type": "md"})

    def test_public_langfuse_mode_rejects_private_workspace_owner(self):
        from codementor.rag_lab.pipeline import answer
        with self.assertRaises(ValueError):
            answer("sample query", owner_id="private-workspace", public_evaluation=True)


if __name__ == "__main__":
    unittest.main()
