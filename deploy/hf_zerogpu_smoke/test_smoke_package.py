from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from export_smoke import ALLOWLIST, PACKAGE_DIR, export_package

sys.path.insert(0, str(PACKAGE_DIR))


class DeploymentPackageTests(unittest.TestCase):
    def test_space_models_and_prompts_are_pinned_and_no_truncation_is_silent(self):
        from src.prompts import RAG_SYSTEM_PROMPT
        app = (PACKAGE_DIR / "app.py").read_text(encoding="utf-8")
        models = (PACKAGE_DIR / "cloud_models.py").read_text(encoding="utf-8")
        manifest = json.loads((PACKAGE_DIR / "parity_manifest.json").read_text())
        self.assertIn('QWEN_MODEL_ID = "Qwen/Qwen3-4B-Thinking-2507"', models)
        self.assertIn('QWEN_REVISION = "768f209d9ea81521153ed38c47d515654e938aea"', models)
        self.assertIn("CONTEXT_LIMIT = 8192", models)
        self.assertIn("output_tokens=512", app)
        self.assertIn("generate_rag_answer(question.strip(), context, 512)", app)
        self.assertIn("No input was truncated", models)
        self.assertIn("internal reasoning was withheld", models)
        self.assertIn("build_rag_prompt", models)
        self.assertEqual(
            manifest["rag_generation"]["rag_system_prompt_sha256"],
            hashlib.sha256(RAG_SYSTEM_PROMPT.encode()).hexdigest(),
        )
        self.assertIn("concurrency_limit=1", app)
        self.assertIn("apply_optimization_code", app)

    def test_feature_services_are_exact_copies_of_local_shared_implementations(self):
        local_root = next(
            candidate for candidate in PACKAGE_DIR.parents
            if (candidate / "codementor" / "services").is_dir()
        )
        for relative in (
            "analysis_service.py", "ast_analyzer.py", "audit_store.py", "cfg_service.py",
            "gemini_service.py", "github_service.py", "linter_service.py", "quality_scoring.py",
        ):
            self.assertEqual(
                (PACKAGE_DIR / "codementor/services" / relative).read_bytes(),
                (local_root / "codementor/services" / relative).read_bytes(),
                relative,
            )

    def test_export_is_exact_allowlist_and_excludes_private_runtime_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "space-upload"
            exported = export_package(destination)
            self.assertEqual(exported, sorted(ALLOWLIST))
            actual = sorted(path.relative_to(destination).as_posix()
                            for path in destination.rglob("*") if path.is_file())
            self.assertEqual(actual, sorted(ALLOWLIST))
            forbidden = {
                ".env", ".env.production", "codementor.db", "data/chroma",
                "compatibility_probe.py", "audit.sqlite3", "workspace_identity.sqlite3",
            }
            self.assertFalse(forbidden.intersection(actual))
            self.assertEqual(
                (destination / "src/prompts.py").read_bytes(),
                (PACKAGE_DIR / "src/prompts.py").read_bytes(),
            )

    def test_exporter_refuses_to_overwrite_nonempty_destination(self):
        with tempfile.TemporaryDirectory() as temporary:
            destination = Path(temporary) / "existing"
            destination.mkdir()
            marker = destination / "keep.txt"
            marker.write_text("leave intact")
            with self.assertRaises(FileExistsError):
                export_package(destination)
            self.assertEqual(marker.read_text(), "leave intact")

    def test_workspace_identity_is_signed_tamper_evident_and_expires(self):
        from cloud_workspace import issue_workspace_token, verify_workspace_token
        token = issue_workspace_token(now=100)
        owner = verify_workspace_token(token, now=101)
        self.assertRegex(owner or "", r"^[a-f0-9]{32}$")
        self.assertIsNone(verify_workspace_token(token[:-1] + ("0" if token[-1] != "0" else "1"), now=101))
        self.assertIsNone(verify_workspace_token(token, now=100 + 60 * 60 * 24 * 365 + 1))
        self.assertIsNone(verify_workspace_token("../other-workspace"))

    def test_github_pat_is_forwarded_only_to_bounded_fetch_calls(self):
        import cloud_backend
        token = "ghp_test_user_supplied_read_only_token"
        with patch.object(cloud_backend, "fetch_repo_tree", return_value={
            "ok": True, "branch": "main", "truncated": False,
            "files": [{"path": "src/main.py", "size": 20, "language": "python"}],
        }) as tree, patch.object(cloud_backend, "fetch_single_file", return_value={
            "ok": True, "path": "src/main.py", "filename": "main.py",
            "content": "def main():\n    return 1\n",
        }) as fetch:
            result = cloud_backend.import_public_github_repo(
                "https://github.com/example/private", github_token=token,
            )
        tree.assert_called_once_with("example", "private", "main", token)
        fetch.assert_called_once_with("example", "private", "main", "src/main.py", token)
        self.assertNotIn(token, json.dumps(result))
        with self.assertRaisesRegex(ValueError, "format is invalid"):
            cloud_backend.import_public_github_repo(
                "https://github.com/example/private", github_token="bad\nheader",
            )

    def test_static_analysis_scores_and_history_are_owner_scoped(self):
        import cloud_backend
        from codementor.services import audit_store
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(audit_store, "DEFAULT_DB", Path(temporary) / "audit.sqlite3"):
                result = cloud_backend.run_static_analysis(
                    "import os\n\ndef greet():\n    return missing_name\n",
                    "python", "sample.py", "a" * 32,
                )
                self.assertTrue(result["audit_id"])
                self.assertTrue(any(item.get("code") in {"UndefinedName", "SyntaxError"}
                                    for item in result["issues"]))
                self.assertIsNotNone(result["quality"].get("status"))
                rows = cloud_backend.get_history("a" * 32)
                self.assertEqual(len(rows), 1)
                self.assertEqual(cloud_backend.get_history("b" * 32), [])
                opened = cloud_backend.open_history_item(result["audit_id"], "a" * 32)
                self.assertIn("missing_name", opened["code_snapshot"])
                self.assertIsNone(cloud_backend.open_history_item(result["audit_id"], "b" * 32))
                with self.assertRaisesRegex(ValueError, "Confirm deletion"):
                    cloud_backend.delete_history_item(result["audit_id"], "a" * 32, False)
                self.assertTrue(cloud_backend.update_history_summary(
                    result["audit_id"], "a" * 32,
                    ai_summary="Static review completed",
                    optimization={"validated": True, "summary": "test"},
                ))
                opened = cloud_backend.open_history_item(result["audit_id"], "a" * 32)
                self.assertEqual(opened["ai_summary"], "Static review completed")
                self.assertTrue(opened["optimization"]["validated"])

    def test_shared_optimization_apply_requires_confirmation_and_fresh_source(self):
        from codementor.services.analysis_service import apply_optimization_code
        original = "def value():\n    return 1\n"
        candidate = "def value():\n    return 2\n"
        self.assertFalse(apply_optimization_code(original, original, candidate, confirmed=False)[0])
        self.assertFalse(apply_optimization_code(original + "# changed\n", original, candidate, confirmed=True)[0])
        ok, updated, message = apply_optimization_code(
            original, original, candidate, confirmed=True,
            current_filename="a.py", original_filename="a.py",
            current_language="python", original_language="python",
        )
        self.assertTrue(ok, message)
        self.assertEqual(updated, candidate)

    def test_hybrid_retrieval_merges_vector_and_bm25_and_filters_owner(self):
        from langchain_core.documents import Document
        import cloud_rag

        class FakeRetriever:
            def __init__(self, docs): self.docs = docs
            def invoke(self, _query): return self.docs

        class FakeStore:
            def __init__(self):
                self.docs = [
                    Document(page_content="BM25 matches exact API names and error strings.", metadata={"source":"rag_hybrid.md","filename":"rag_hybrid.md","document_type":"md","owner_id":cloud_rag.SHARED_OWNER,"chunk_index":0,"start_index":0}),
                    Document(page_content="asyncio.gather returns awaitables in input order.", metadata={"source":"python_async.md","filename":"python_async.md","document_type":"md","owner_id":"a"*32,"chunk_index":0,"start_index":0}),
                    Document(page_content="A private other user's secret text.", metadata={"source":"private.txt","filename":"private.txt","document_type":"txt","owner_id":"b"*32,"chunk_index":0,"start_index":0}),
                ]
                self.last_filter = None
            def get(self, where=None, include=None):
                self.last_filter = where
                docs = [d for d in self.docs if d.metadata["owner_id"] in {cloud_rag.SHARED_OWNER,"a"*32}]
                return {"ids":[str(i) for i,_ in enumerate(docs)],"documents":[d.page_content for d in docs],"metadatas":[d.metadata for d in docs]}
            def as_retriever(self, search_kwargs=None): return FakeRetriever([self.docs[1],self.docs[0]])
            def similarity_search_with_relevance_scores(self,*args,**kwargs): return [(self.docs[0],0.8)]

        store = FakeStore()
        with patch.object(cloud_rag, "_store", return_value=store):
            docs, score = cloud_rag.retrieve("exact API error strings", "a"*32, k=2, filters={"document_type":"md"})
        sources = [doc.metadata["filename"] for doc in docs]
        self.assertIn("rag_hybrid.md", sources)
        self.assertIn("python_async.md", sources)
        self.assertNotIn("private.txt", sources)
        self.assertEqual(score, 0.8)
        self.assertIn("$and", store.last_filter)

    def test_source_citations_only_accept_retrieved_source_or_chunk(self):
        from langchain_core.documents import Document
        from cloud_rag import validated_citations
        docs = [Document(page_content="evidence", metadata={
            "filename": "security.txt", "chunk_index": 3,
        })]
        self.assertEqual(
            validated_citations("Use least privilege. [SOURCE: security.txt#chunk-3]", docs),
            ["security.txt"],
        )
        self.assertEqual(
            validated_citations("Use least privilege. [SOURCE: security.txt]", docs),
            ["security.txt"],
        )
        self.assertEqual(
            validated_citations("[SOURCE: private.txt#chunk-3]", docs),
            [],
        )

    def test_markdown_filter_covers_both_persisted_markdown_suffixes(self):
        from cloud_rag import document_type_filter
        self.assertIsNone(document_type_filter("all"))
        markdown_filter = document_type_filter("markdown")
        self.assertEqual(markdown_filter, {
            "$or": [{"document_type": "md"}, {"document_type": "markdown"}],
        })
        self.assertEqual(document_type_filter("md"), markdown_filter)
        self.assertEqual(document_type_filter("py"), {"document_type": "py"})
        with self.assertRaises(ValueError):
            document_type_filter("pdf")

    def test_real_chroma_persistence_reingestion_and_workspace_filter(self):
        import re
        from langchain_core.embeddings import Embeddings
        from langchain_chroma import Chroma
        import cloud_rag

        class TinyDeterministicEmbeddings(Embeddings):
            def _vector(self, text):
                terms = re.findall(r"[a-z0-9_]+", text.lower())
                vector = [float(sum(term.count(char) for term in terms)) for char in "abcdefghijklmnopqrstuvwxyz"]
                norm = sum(value * value for value in vector) ** 0.5 or 1.0
                return [value / norm for value in vector]
            def embed_documents(self, texts): return [self._vector(text) for text in texts]
            def embed_query(self, text): return self._vector(text)

        with tempfile.TemporaryDirectory() as temporary:
            data = Path(temporary)
            collection = f"test_{os.getpid()}"
            store = Chroma(
                collection_name=collection,
                embedding_function=TinyDeterministicEmbeddings(),
                persist_directory=str(data / "chroma"),
            )
            source = data / "guide.md"
            source.write_text("The exact symbol ASTNode42 identifies parser traversal.\n", encoding="utf-8")
            owner_a, owner_b = "a" * 32, "b" * 32
            try:
                with patch.object(cloud_rag, "_store", return_value=store), \
                     patch.object(cloud_rag, "DATA_DIR", data), \
                     patch.object(cloud_rag, "CHROMA_DIR", data / "chroma"):
                    first = cloud_rag.ingest_files([source], owner_a)
                    second = cloud_rag.ingest_files([source], owner_a)
                    self.assertEqual(first["chunks"], 1)
                    self.assertEqual(second["chunks"], 1)
                    self.assertEqual(len(store.get(where={"owner_id": owner_a}, include=[])["ids"]), 1)
                    docs, score = cloud_rag.retrieve("ASTNode42 parser traversal", owner_a)
                    self.assertEqual(len(docs), 1)
                    self.assertEqual(docs[0].metadata["filename"], "guide.md")
                    self.assertGreater(score, 0)
                    self.assertEqual(cloud_rag.retrieve("ASTNode42 parser traversal", owner_b), ([], 0.0))
                    reopened = Chroma(
                        collection_name=collection,
                        embedding_function=TinyDeterministicEmbeddings(),
                        persist_directory=str(data / "chroma"),
                    )
                    self.assertEqual(len(reopened.get(where={"owner_id": owner_a}, include=[])["ids"]), 1)
            finally:
                store.delete_collection()

    def test_full_app_binds_all_major_actions_and_keeps_public_execution_disabled(self):
        import ast
        tree = ast.parse((PACKAGE_DIR / "app.py").read_text(encoding="utf-8"))
        bound = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                if node.func.attr in {"click", "submit", "change"} and node.args:
                    callback = node.args[0]
                    if isinstance(callback, ast.Name):
                        bound.add(callback.id)
        expected = {
            "analyze_action", "recommendations_action", "optimize_action",
            "apply_action", "revert_action", "cfg_action", "github_import_action",
            "github_select_file", "_chat_action", "ingest_action", "ask_rag_action",
            "history_refresh", "history_open", "history_delete",
            "clear_workspace_documents", "upload_editor_files", "save_editor_file",
            "delete_editor_file", "select_editor_file",
        }
        self.assertTrue(expected.issubset(bound), sorted(expected - bound))
        source = (PACKAGE_DIR / "app.py").read_text(encoding="utf-8")
        self.assertIn('run_button = gr.Button("Run code", interactive=False)', source)
        self.assertIn("arbitrary code execution", source)

    def test_evaluation_metrics_are_deterministic_and_resume_budget_is_bounded(self):
        from evaluation.run_eval import answer_relevance, score_case, summarize
        self.assertEqual(answer_relevance("run concurrent awaitable operations", "Runs concurrent awaitable operations."), 0.75)
        answer_case = {
            "id": "e01", "category": "semantic", "expected_behavior": "answer",
            "expected_source": "python_async.md", "expected_answer": "runs concurrent awaitable operations",
        }
        row = score_case(answer_case, ["python_async.md"],
                         "Runs concurrent awaitable operations. [SOURCE: python_async.md]",
                         ["python_async.md"], 125.0)
        self.assertTrue(row["passed"])
        metrics = summarize([row], 15)
        self.assertEqual(metrics["retrieval_recall_at_4"], 1.0)
        self.assertEqual(metrics["mrr"], 1.0)
        self.assertEqual(metrics["pending_cases"], 14)
        refusal_case = {
            "id": "e15", "category": "unanswerable", "expected_behavior": "refuse",
            "expected_source": None, "expected_answer": "",
        }
        refusal = score_case(refusal_case, [], "I don't have enough information in the indexed sources to answer that.", [], 5.0)
        self.assertTrue(refusal["refusal_correct"])
        self.assertTrue(refusal["passed"])
        from evaluation.run_eval import run
        with self.assertRaisesRegex(ValueError, "max_cases"):
            run(max_cases=16)

    def test_full_gradio_app_definition_builds_in_model_free_ui_harness(self):
        class FakeTheme:
            def set(self, **tokens):
                self.tokens = tokens
                return self

        class Element:
            def __init__(self, *args, **kwargs):
                self.events = []
                self.config = kwargs
            def __enter__(self): return self
            def __exit__(self, *_args): return False
            def click(self, fn, **kwargs): self.events.append(("click", fn, kwargs))
            def change(self, fn, **kwargs): self.events.append(("change", fn, kwargs))
            def submit(self, fn, **kwargs): self.events.append(("submit", fn, kwargs))
            def load(self, fn, **kwargs): self.events.append(("load", fn, kwargs))
            def queue(self, **kwargs): self.queue_config = kwargs; return self
            def launch(self, **kwargs): self.launch_config = kwargs; return self

        fake_gradio = ModuleType("gradio")
        for name in ("Blocks", "Tabs", "Tab", "Row", "Column", "Accordion", "State", "BrowserState",
                     "HTML", "Markdown", "File", "Button", "Dropdown", "Textbox", "Code",
                     "Chatbot", "Checkbox", "JSON", "Image", "ClearButton"):
            setattr(fake_gradio, name, type(name, (Element,), {}))
        fake_gradio.Error = type("Error", (Exception,), {})
        fake_gradio.update = lambda **kwargs: kwargs
        fake_gradio.themes = SimpleNamespace(Base=lambda **_kwargs: FakeTheme())
        fake_pil = ModuleType("PIL")
        fake_pil.Image = SimpleNamespace(open=lambda *_args, **_kwargs: None)
        from cloud_workspace import issue_workspace_token
        from codementor.services import audit_store
        with patch.dict(os.environ, {"DEVMENTOR_TEST_MODE": "true"}), \
             patch.dict(sys.modules, {"gradio": fake_gradio, "PIL": fake_pil}):
            sys.modules.pop("app", None)
            import app
            self.assertTrue(hasattr(app.demo, "launch_config"))
            self.assertEqual(app.demo.queue_config["default_concurrency_limit"], 1)
            self.assertIn("max_file_size", app.demo.launch_config)
            self.assertIn("theme", app.demo.launch_config)
            self.assertIn("css", app.demo.launch_config)
            self.assertFalse(app.run_button.config["interactive"])
            self.assertNotIn("type", app.chatbot.config)
            self.assertEqual(app.demo.launch_config["theme"].tokens["body_background_fill"], "#0b1020")
            self.assertEqual(app.demo.launch_config["theme"].tokens["body_background_fill_dark"], "#0b1020")
            self.assertIn(":root { color-scheme:dark", app.demo.launch_config["css"])
            with tempfile.TemporaryDirectory() as temporary, \
                 patch.object(audit_store, "DEFAULT_DB", Path(temporary) / "audits.sqlite3"):
                token, _ = app.initialize_workspace("")
                self.assertIsNotNone(app.verify_workspace_token(token))
                source = "def value():\n    return 1\n"
                analyzed = app.analyze_action(source, "python", "sample.py", token)
                analysis_state = analyzed[4]
                self.assertIn("audit_id", analysis_state)
                with patch.object(app, "get_history", return_value=[{
                    "date_display": "2026-12-18 12:00:00", "filename": "sample.py",
                    "quality": {"overall_score": 85}, "style_score": 60,
                    "audit_id": analysis_state["audit_id"],
                }]):
                    history_update, _rows, _status = app.history_refresh(token)
                self.assertIn("Quality 85/100 · Style 60/100", history_update["choices"][0][0])
                candidate = "def value():\n    return 2\n"
                class ZeroGPUQuotaExceeded(RuntimeError):
                    pass
                with patch.object(app, "generate_recommendations", side_effect=ZeroGPUQuotaExceeded("quota")):
                    recommendation, recommendation_metrics = app.recommendations_action(
                        source, "python", analysis_state, token,
                    )
                self.assertIn("free ZeroGPU quota", recommendation)
                self.assertEqual(recommendation_metrics["failure_category"], "quota")
                with patch.object(app, "generate_optimized_source", side_effect=ZeroGPUQuotaExceeded("quota")):
                    failed_preview = app.optimize_action(source, "python", "sample.py", analysis_state, token)
                self.assertEqual(failed_preview[1], "")
                self.assertEqual(failed_preview[2], {})
                self.assertFalse(failed_preview[4]["interactive"])
                self.assertFalse(failed_preview[5]["value"])
                self.assertEqual(source, "def value():\n    return 1\n")
                with patch.object(app, "generate_optimized_source", return_value={
                    "optimized_code": candidate, "summary": "Simplified return", "changes": ["Update result"], "validated": True,
                }):
                    preview = app.optimize_action(source, "python", "sample.py", analysis_state, token)
                optimization_state = preview[2]
                applied, _status, optimization_state, apply_update, confirm_update = app.apply_action(
                    source, candidate, "sample.py", "python", optimization_state, True, token,
                )
                self.assertEqual(applied, candidate)
                self.assertFalse(apply_update["interactive"])
                self.assertFalse(confirm_update["value"])
                audit = app.open_history_item(analysis_state["audit_id"], app._owner(token))
                self.assertTrue(audit["optimization"]["applied"])
                restored, _status, _state, apply_update, confirm_update = app.revert_action(optimization_state, token)
                self.assertEqual(restored, source)
                self.assertTrue(apply_update["interactive"])
                self.assertFalse(confirm_update["value"])
                audit = app.open_history_item(analysis_state["audit_id"], app._owner(token))
                self.assertFalse(audit["optimization"]["applied"])
                with patch.dict(os.environ, {"DEVMENTOR_SPACE_DATA": temporary}), \
                     patch.object(app, "_EVALUATION_ENABLED", True), \
                     patch.object(app, "_EVALUATION_KEY", "K" * 40):
                    from evaluation import run_eval
                    with patch.object(run_eval, "run", return_value={
                        "metrics": {"completed_cases": 3, "total_cases": 15, "pending_cases": 12},
                        "cases": [],
                    }) as mocked_eval:
                        batch = app.evaluation_batch_action("K" * 40, None, token)
                    self.assertEqual(batch[1]["pending_cases"], 12)
                    self.assertEqual(batch[4], "")  # clears the password field
                    self.assertEqual(mocked_eval.call_args.kwargs["max_cases"], 3)
                    with self.assertRaises(fake_gradio.Error):
                        app.evaluation_batch_action("wrong", None, token)
            sys.modules.pop("app", None)
            import app
        self.assertTrue(hasattr(app.demo, "launch_config"))
        self.assertEqual(app.demo.queue_config["default_concurrency_limit"], 1)
        self.assertIn("max_file_size", app.demo.launch_config)
        self.assertFalse(app.run_button.config["interactive"])
        from cloud_workspace import issue_workspace_token
        from codementor.services import audit_store
        with tempfile.TemporaryDirectory() as temporary, \
             patch.object(audit_store, "DEFAULT_DB", Path(temporary) / "audits.sqlite3"):
            token = issue_workspace_token()
            self.assertIsNotNone(app.verify_workspace_token(token))
            source = "def value():\n    return 1\n"
            analyzed = app.analyze_action(source, "python", "sample.py", token)
            analysis_state = analyzed[4]
            self.assertIn("audit_id", analysis_state)
            candidate = "def value():\n    return 2\n"
            with patch.object(app, "generate_optimized_source", return_value={
                "optimized_code": candidate, "summary": "Simplified return", "changes": ["Update result"], "validated": True,
            }):
                preview = app.optimize_action(source, "python", "sample.py", analysis_state, token)
            optimization_state = preview[2]
            applied, _status, optimization_state, apply_update, confirm_update = app.apply_action(
                source, candidate, "sample.py", "python", optimization_state, True, token,
            )
            self.assertEqual(applied, candidate)
            self.assertFalse(apply_update["interactive"])
            self.assertFalse(confirm_update["value"])
            audit = app.open_history_item(analysis_state["audit_id"], app._owner(token))
            self.assertTrue(audit["optimization"]["applied"])
            restored, _status, _state, apply_update, confirm_update = app.revert_action(optimization_state, token)
            self.assertEqual(restored, source)
            self.assertTrue(apply_update["interactive"])
            self.assertFalse(confirm_update["value"])
            audit = app.open_history_item(analysis_state["audit_id"], app._owner(token))
            self.assertFalse(audit["optimization"]["applied"])
        sys.modules.pop("app", None)

    def test_zero_gpu_durations_cover_generation_budgets(self):
        with patch.dict(os.environ, {"DEVMENTOR_TEST_MODE": "true"}):
            sys.modules.pop("cloud_models", None)
            import cloud_models
            self.assertGreaterEqual(cloud_models.generate_rag_answer._spaces_gpu_duration, 90)
            self.assertGreaterEqual(cloud_models.generate_chat_answer._spaces_gpu_duration, 120)
            self.assertGreaterEqual(cloud_models.generate_recommendations._spaces_gpu_duration, 120)
            self.assertGreaterEqual(cloud_models.generate_optimized_source._spaces_gpu_duration, 180)
        sys.modules.pop("cloud_models", None)

    def test_quality_dashboard_renders_scores_bars_latency_and_severity(self):
        import cloud_backend
        quality = {
            "overall_score": 85, "grade": "B",
            "weights": {"correctness":30,"security":25,"maintainability":20,"readability":15,"complexity":10},
            "category_scores": {"correctness":72,"security":100,"maintainability":100,"readability":60,"complexity":98},
            "category_status": {key:"available" for key in ("correctness","security","maintainability","readability","complexity")},
            "severity_counts": {"error":2,"warning":1,"info":0},
        }
        rendered = cloud_backend.quality_markdown(quality, elapsed_ms=12.5, finding_count=3)
        for expected in ("85/100", "Grade B", "Correctness", "Security", "Maintainability", "Readability and style", "Complexity", "█", "12.5 ms", "2 errors"):
            self.assertIn(expected, rendered)

    def test_gpu_error_classification_is_specific_without_claiming_quota(self):
        class ZeroGPUQuotaExceeded(RuntimeError):
            pass
        from cloud_backend import model_error_message
        category, message = model_error_message("AI Mentor", ZeroGPUQuotaExceeded("quota unavailable"))
        self.assertEqual(category, "quota")
        self.assertIn("free ZeroGPU quota", message)
        category, message = model_error_message("Optimization", RuntimeError("CUDA RuntimeError"))
        self.assertEqual(category, "gpu_task_failed")
        self.assertIn("does not confirm quota exhaustion", message)
        self.assertIn("No result was applied", message)

    def test_issue_markdown_escapes_source_derived_text(self):
        import cloud_backend
        rendered = cloud_backend.issues_markdown({"issues": [{
            "severity":"error", "code":"Unsafe", "line":3,
            "message":"bad <script>alert(1)</script> | value",
        }]})
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn("<script>", rendered)
        self.assertIn("1 errors", rendered)


if __name__ == "__main__":
    unittest.main()
