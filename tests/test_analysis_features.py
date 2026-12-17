"""Safe, offline tests for analysis, CFG, local scanning, and audit persistence."""
from __future__ import annotations

import ast
import asyncio
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

from codementor.services import linter_service
from codementor.services.audit_store import (
    delete_audit, get_audit, list_audits, save_audit, update_audit_summary,
)
from codementor.services.history_service import (
    normalize_audit_detail, normalize_audit_summaries, normalize_snippets,
)
from codementor.services.analysis_service import (
    analyze_source, apply_optimization_code, audit_analysis_payload, sync_editor_file,
)
from codementor.services.ast_analyzer import analyze_ast
from codementor.services.cfg_service import CFGBuilder, generate_cfg, summarize_control_flow
from codementor.services.project_scanner import scan_project_directory


class AnalysisTests(unittest.TestCase):
    def test_analyze_empty_input_is_a_clear_non_failure(self):
        report = analyze_source("", "python")
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["cfg_image"], "")
        self.assertIn("No source code", report["cfg_error"])

    def test_optimization_requires_confirmation_and_rejects_stale_source(self):
        original = "print('before')"
        candidate = "print('after')"
        self.assertEqual(
            apply_optimization_code(original, original, candidate, confirmed=False),
            (False, original, "Preview the optimization before applying it."),
        )
        applied, source, error = apply_optimization_code(
            "print('edited')", original, candidate, confirmed=True
        )
        self.assertFalse(applied)
        self.assertNotEqual(source, candidate)
        self.assertIn("changed", error)
        self.assertEqual(
            apply_optimization_code(original, original, candidate, confirmed=True),
            (True, candidate, ""),
        )
        exact_original = "# keep comment\n\ndef f():\n\treturn 1  \n"
        restored = sync_editor_file([{"name": "a.py", "code": candidate}], "a.py", exact_original)
        self.assertEqual(restored[0]["code"], exact_original)

    def test_ai_service_failure_is_returned_as_a_real_error(self):
        from codementor.services import gemini_service
        from unittest.mock import Mock
        client = Mock()
        client.chat.completions.create.side_effect = RuntimeError("test transport failure")
        with patch.object(gemini_service, "_get_client", return_value=(client, "ollama", "qwen3:4b")):
            with self.assertLogs("codementor.services.gemini_service", level="ERROR"):
                result = asyncio.run(gemini_service.generate_optimized_code("print('x')"))
        self.assertFalse(result["ok"])
        self.assertIn("RuntimeError", result["error"])

    def test_history_page_constructs_for_empty_and_incomplete_records(self):
        from codementor.pages.history import audit_card, history, snippet_card
        self.assertIsNotNone(history())
        normalized_audit = normalize_audit_summaries([{"audit_id": "test"}])[0]
        normalized_snippet = normalize_snippets([{}])[0]
        self.assertIsNotNone(audit_card(normalized_audit))
        self.assertIsNotNone(snippet_card(normalized_snippet))

    def test_analyze_orchestration_populates_real_results_and_cfg(self):
        report = analyze_source(
            "import os\n\ndef greet(name):\n    if name:\n        return missing\n    return ''\n",
            "python",
        )
        codes = {item["code"] for item in report["errors"]}
        self.assertIn("UnusedImport", codes)
        self.assertIn("UndefinedName", codes)
        self.assertLess(report["style"]["score"], 100)
        self.assertTrue(report["cfg_image"].startswith("data:image/png;base64,"))
        self.assertIn("Functions: 1", report["cfg_summary_text"])
        self.assertEqual(report["cfg_summary"]["counts"]["branches"], 1)

    def test_analyze_orchestration_reports_syntax_error_without_fake_cfg(self):
        report = analyze_source("def broken(:\n    pass\n", "python")
        self.assertTrue(any(item["code"] == "SyntaxError" for item in report["errors"]))
        self.assertEqual(report["cfg_image"], "")
        self.assertIn("Syntax error at line", report["cfg_error"])
        self.assertEqual(report["maintainability"], 0)

    def test_one_analysis_tool_failure_preserves_other_results(self):
        with patch("codementor.services.linter_service.check_style",
                   side_effect=RuntimeError("style engine unavailable")):
            report = analyze_source("import os\nprint(undefined_name)\n", "python")
        self.assertTrue(any(item["code"] == "UndefinedName" for item in report["errors"]))
        self.assertTrue(any(item["code"] == "STYLE_ERROR" for item in report["errors"]))
        self.assertIsInstance(report["complexity"], list)

    def test_unsupported_language_has_explicit_no_cfg_diagnostic(self):
        report = analyze_source("fn main() {}\n", "rust")
        self.assertEqual(report["cfg_image"], "")
        self.assertIn("only available for Python", report["cfg_error"])
        self.assertIn("SECURITY_UNSUPPORTED", {item["code"] for item in report["errors"]})
        self.assertEqual(report["maintainability"], 0)

    def test_syntax_unused_import_and_undefined_name_are_reported(self):
        issues = linter_service.check_errors(
            "import os\nprint(missing_name)\n", "python"
        )
        codes = {item["code"] for item in issues}
        self.assertIn("UnusedImport", codes)
        self.assertIn("UndefinedName", codes)
        syntax = linter_service.check_errors("def bad(:\n pass\n", "python")
        self.assertEqual(syntax[0]["code"], "SyntaxError")
        self.assertGreater(syntax[0]["line"], 0)

    def test_style_score_responds_to_real_style_findings(self):
        clean = linter_service.check_style("def add(a, b):\n    return a + b\n", "python")
        poor = linter_service.check_style("def add( a,b ):  \n return a+b\n", "python")
        self.assertGreaterEqual(clean["score"], poor["score"])
        self.assertTrue(poor["issues"])

    def test_bandit_reports_real_unsafe_eval(self):
        findings = linter_service.check_security("value = eval(input())\n")
        self.assertTrue(any(item["code"] == "B307" for item in findings), findings)

    def test_optional_tools_degrade_without_crashing(self):
        with patch.object(linter_service, "HAS_PYFLAKES", False):
            self.assertTrue(linter_service.check_errors("x = 1\n", "python"))
        with patch.object(linter_service, "HAS_PYCODESTYLE", False):
            fallback = linter_service.check_style("x=  1  \n", "python")
            self.assertTrue(any(item["category"] == "tool" for item in fallback["issues"]))
        with patch.object(linter_service, "HAS_BANDIT", False):
            self.assertEqual(linter_service.check_security("x = 1\n")[0]["code"], "TOOL_MISSING")
        with patch.object(linter_service, "HAS_RADON", False):
            self.assertIsInstance(linter_service.check_complexity("if True:\n pass\n"), list)

    def test_cfg_includes_all_functions_branches_loops_and_returns(self):
        source = (
            "def first(x):\n"
            "    if x:\n"
            "        return 1\n"
            "    return 0\n"
            "def second(items):\n"
            "    for item in items:\n"
            "        if item:\n"
            "            continue\n"
            "        break\n"
            "    return None\n"
            "first(2)\n"
        )
        summary = summarize_control_flow(source)
        self.assertEqual(summary["counts"]["functions"], 2)
        self.assertEqual(summary["counts"]["branches"], 2)
        self.assertEqual(summary["counts"]["loops"], 1)
        tree = ast.parse(source)
        builder = CFGBuilder(source)
        graph = builder.build(tree)
        labels = set(builder.node_labels.values())
        self.assertIn("def first()", labels)
        self.assertIn("def second()", labels)
        self.assertTrue(any(label.startswith("for ") for label in labels))
        self.assertTrue(any(label.startswith("if ") for label in labels))
        self.assertIn("break", labels)
        self.assertTrue(any(data.get("label") == "calls" for _, _, data in graph.edges(data=True)))
        self.assertGreater(len(graph.edges), 5)
        self.assertTrue(generate_cfg(source).startswith("data:image/png;base64,"))

    def test_cfg_does_not_make_graph_for_syntax_error(self):
        self.assertEqual(generate_cfg("def bad(:\n pass\n"), "")
        self.assertFalse(summarize_control_flow("def bad(:").get("syntax_ok"))

    def test_concurrent_cfg_renders_are_serialized_and_complete(self):
        sources = [
            "def alpha(x):\n    if x:\n        return 1\n    return 0\n",
            "def beta(items):\n    for item in items:\n        if item:\n            print(item)\n",
            "def gamma(n):\n    while n > 0:\n        n -= 1\n    return n\n",
        ]
        with ThreadPoolExecutor(max_workers=3) as pool:
            images = list(pool.map(generate_cfg, sources))
        self.assertTrue(all(image.startswith("data:image/png;base64,") for image in images))


class ProjectScanTests(unittest.TestCase):
    def test_scanner_respects_ignore_sensitive_and_generated_paths_without_execution(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            marker = root / "executed.txt"
            (root / ".gitignore").write_text("ignored.py\nnested/no*.py\n!keep.py\n")
            (root / "main.py").write_text("import os\nprint(missing)\n")
            (root / "keep.py").write_text("value = 1\n")
            (root / "ignored.py").write_text("x = 1\n")
            (root / "unsafe_name_api_key.py").write_text("x = 1\n")
            (root / ".env").write_text("NOT_A_REAL_SECRET=placeholder\n")
            (root / ".venv").mkdir()
            (root / ".venv" / "generated.py").write_text("x = 1\n")
            (root / "nested").mkdir()
            (root / "nested" / "nope.py").write_text("x = 1\n")
            (root / "side_effect.py").write_text(
                f"from pathlib import Path\nPath({str(marker)!r}).write_text('executed')\n"
            )
            (root / "security.js").write_text(
                'const apiKey = "not-a-real-secret-value";\neval(userInput);\n'
            )
            result = scan_project_directory(root)
            paths = {item["path"] for item in result["files"]}
            self.assertEqual(paths, {"main.py", "keep.py", "side_effect.py", "security.js"})
            main = next(item for item in result["files"] if item["path"] == "main.py")
            self.assertTrue(any(issue["code"] == "UndefinedName" for issue in main["issues"]))
            self.assertTrue(all(issue.get("recommendation") for issue in main["issues"]))
            security = next(item for item in result["files"] if item["path"] == "security.js")
            security_codes = {issue["code"] for issue in security["issues"]}
            self.assertIn("HARDCODED_CREDENTIAL", security_codes)
            self.assertIn("DYNAMIC_EVAL", security_codes)
            self.assertFalse(marker.exists(), "Scanner must never execute repository source.")

    def test_existing_rag_and_github_modules_remain_importable(self):
        import codementor.services.rag_service  # noqa: F401
        from codementor.services.github_service import parse_github_url
        parsed = parse_github_url("https://github.com/example/project")
        self.assertEqual(parsed.get("owner"), "example")
        self.assertEqual(parsed.get("repo"), "project")


class AuditPersistenceTests(unittest.TestCase):
    def test_audit_is_durable_unique_inspectable_and_deletable(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "audit.sqlite3"
            audit_id = save_audit(
                filename="sample.py", language="python", code="print('ok')",
                issues=[{"severity": "warning", "code": "UnusedImport", "line": 1}],
                style_score=91, ai_summary="A real saved analysis summary.", owner_id="audit-owner", db_path=db,
            )
            first = get_audit(audit_id, owner_id="audit-owner", db_path=db)
            self.assertIsNotNone(first)
            self.assertEqual(first["severity_breakdown"]["warning"], 1)
            self.assertEqual(first["filename"], "sample.py")
            self.assertEqual(len(list_audits(owner_id="audit-owner", db_path=db)), 1)
            self.assertTrue(update_audit_summary(
                audit_id, owner_id="audit-owner", optimization={"summary": "Refactored", "optimized_code": "print('ok')"},
                db_path=db,
            ))
            # A new interpreter connection models application restart.
            check = subprocess.run(
                [sys.executable, "-c",
                 "from codementor.services.audit_store import get_audit; "
                 "import sys; row=get_audit(sys.argv[1], owner_id='audit-owner', db_path=sys.argv[2]); "
                 "assert row and row['optimization']['summary']=='Refactored'",
                 audit_id, str(db)],
                capture_output=True, text=True,
                env={**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1])},
                check=False,
            )
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertTrue(delete_audit(audit_id, owner_id="audit-owner", db_path=db))
            self.assertIsNone(get_audit(audit_id, owner_id="audit-owner", db_path=db))

    def test_audit_stores_full_analysis_results(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "audit.sqlite3"
            report = analyze_source("def f(x):\n    return x + 1\n")
            audit_id = save_audit(
                filename="full.py", language="python", code="def f(x):\n    return x + 1\n",
                issues=report["errors"] + report["style"]["issues"],
                style_score=report["style"]["score"], analysis_results=audit_analysis_payload(report),
                owner_id="audit-owner", db_path=db,
            )
            stored = get_audit(audit_id, owner_id="audit-owner", db_path=db)
            self.assertIn("cfg_summary", stored["analysis_results"])
            self.assertNotIn("cfg_image", stored["analysis_results"])

    def test_existing_audit_schema_is_migrated_additively(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "old.sqlite3"
            connection = sqlite3.connect(db)
            connection.execute("""CREATE TABLE code_audits (
                audit_id TEXT PRIMARY KEY, created_at TEXT NOT NULL, filename TEXT NOT NULL,
                language TEXT NOT NULL, code_snapshot TEXT NOT NULL, code_sha256 TEXT NOT NULL,
                issues_json TEXT NOT NULL, severity_json TEXT NOT NULL, style_score INTEGER NOT NULL,
                ai_summary TEXT NOT NULL DEFAULT '', optimization_json TEXT NOT NULL DEFAULT '{}')""")
            connection.execute("INSERT INTO code_audits VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               ("legacy-id", "2024-01-01T00:00:00+00:00", "legacy.py", "python",
                                "print('legacy')", "hash", "[]", "{}", 100, "", "{}"))
            connection.commit()
            connection.close()
            record = get_audit("legacy-id", owner_id="new-owner", db_path=db)
            self.assertIsNone(record)

    def test_malformed_persisted_json_degrades_to_safe_history_data(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "corrupt.sqlite3"
            audit_id = save_audit(filename="safe.py", language="python", code="pass",
                                  issues=[], style_score=100, owner_id="audit-owner", db_path=db)
            connection = sqlite3.connect(db)
            connection.execute("UPDATE code_audits SET issues_json=?, severity_json=? WHERE audit_id=?",
                               ("not-json", "[]", audit_id))
            connection.commit()
            connection.close()
            record = get_audit(audit_id, owner_id="audit-owner", db_path=db)
            self.assertEqual(record["issues"], [])
            self.assertEqual(record["severity_breakdown"], {})


class HistoryNormalizationTests(unittest.TestCase):
    def test_empty_and_malformed_history_records_are_normalized(self):
        self.assertEqual(normalize_snippets(None), [])
        self.assertEqual(normalize_audit_summaries([]), [])
        snippets = normalize_snippets([None, {}, {"title": None, "error_count": "bad"}])
        self.assertEqual(len(snippets), 2)
        self.assertEqual(snippets[0]["title"], "untitled")
        self.assertEqual(snippets[1]["style_score"], 0)
        audits = normalize_audit_summaries([None, {}, {"audit_id": "a"}])
        self.assertEqual(len(audits), 1)
        detail = normalize_audit_detail({"audit_id": "a", "issues": [None, {"message": None}]})
        self.assertEqual(detail["issues"][0]["severity"], "info")
        self.assertEqual(detail["issues"][0]["message"], "No message provided.")


if __name__ == "__main__":
    unittest.main()
