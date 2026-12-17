"""Deterministic code quality score and snapshot regression coverage."""
from __future__ import annotations

import tempfile
import asyncio
import time
import unittest
from pathlib import Path

from codementor.services.analysis_service import (
    analyze_source, compare_quality, control_flow_status_message,
    is_analysis_snapshot_current, run_blocking_with_retry,
)
from codementor.services.audit_store import get_audit, list_audit_summaries, save_audit
from codementor.services.history_service import normalize_audit_detail, normalize_audit_summaries
from codementor.services.quality_scoring import ALGORITHM_VERSION, WEIGHTS, score_analysis


def full_report(**changes):
    report = {
        "status": "complete",
        "ast_info": {"syntax_ok": True, "complexity": 1},
        "errors": [],
        "style": {"score": 100, "issues": []},
        "security": [],
        "complexity": [],
        "maintainability": 100,
        "analyzer_status": {key: "available" for key in WEIGHTS},
    }
    report.update(changes)
    return report


class QualityScoringTests(unittest.TestCase):
    def test_score_is_weighted_deterministic_and_versioned(self):
        report = full_report()
        first, second = score_analysis(report), score_analysis(report)
        self.assertEqual(first, second)
        self.assertEqual(first["algorithm_version"], ALGORITHM_VERSION)
        self.assertEqual(first["overall_score"], 100)
        self.assertEqual(first["grade"], "A")
        self.assertEqual(sum(first["weights"].values()), 100)

    def test_severity_penalties_are_deduplicated_and_security_uses_bandit_severity(self):
        same_warning = {"category": "error", "code": "UnusedImport", "line": 2,
                        "message": "unused", "severity": "warning"}
        report = full_report(
            errors=[same_warning, dict(same_warning)],
            security=[{"category": "security", "code": "B307", "line": 4,
                       "message": "eval", "severity": "warning", "bandit_severity": "HIGH"}],
        )
        result = score_analysis(report)
        self.assertEqual(result["category_scores"]["correctness"], 92)
        self.assertEqual(result["category_scores"]["security"], 60)
        self.assertEqual(result["severity_counts"]["warning"], 2)

    def test_duplicate_style_findings_do_not_double_deduct(self):
        finding = {"category": "style", "code": "E501", "line": 1,
                   "message": "long line", "severity": "warning"}
        one = score_analysis(full_report(ast_info={"syntax_ok": True, "complexity": 1,
                                                   "nonblank_line_count": 1},
                                         style={"score": 97, "issues": [finding]}))
        repeated = score_analysis(full_report(ast_info={"syntax_ok": True, "complexity": 1,
                                                        "nonblank_line_count": 1},
                                              style={"score": 94, "issues": [finding, finding]}))
        self.assertEqual(one["category_scores"]["readability"],
                         repeated["category_scores"]["readability"])

    def test_unavailable_analyzer_prevents_misleading_overall_score(self):
        report = full_report(analyzer_status={**{key: "available" for key in WEIGHTS},
                                              "security": "unavailable"})
        result = score_analysis(report)
        self.assertIsNone(result["overall_score"])
        self.assertEqual(result["category_scores"]["security"], None)
        self.assertEqual(result["status"], "partial")

    def test_empty_invalid_and_unsupported_sources_are_not_scored_as_zero(self):
        empty = score_analysis(analyze_source("", "python", include_cfg=False), "python")
        invalid = score_analysis(analyze_source("def broken(:\n pass\n", "python", include_cfg=False), "python")
        unsupported = score_analysis(analyze_source("fn main() {}", "rust", include_cfg=False), "rust")
        for result in (empty, invalid, unsupported):
            self.assertIsNone(result["overall_score"])
        self.assertEqual(empty["status"], "not_analyzed")
        self.assertEqual(invalid["status"], "invalid_source")
        self.assertEqual(unsupported["status"], "unsupported")

    def test_original_and_optimized_sources_use_identical_real_scoring(self):
        original = "import os\n\ndef greet(name):\n    return eval(name)\n"
        optimized = "def greet(name):\n    return str(name)\n"
        result = compare_quality(original, optimized)
        self.assertEqual(result["algorithm_version"], ALGORITHM_VERSION)
        self.assertIn(result["comparison_status"], {"available", "partial"})
        self.assertIn("security", result["original_findings"])
        self.assertIn("complexity", result["optimized_findings"])
        if result["comparison_status"] == "available":
            self.assertEqual(result["change"], result["optimized"]["overall_score"]
                             - result["original"]["overall_score"])

    def test_snapshot_token_rejects_old_source_language_file_and_revision(self):
        base = (4, 4, "print(1)", "print(1)", "python", "python", "main.py", "main.py")
        self.assertTrue(is_analysis_snapshot_current(*base))
        for index in (1, 3, 5, 7):
            altered = list(base)
            altered[index] = "changed"
            self.assertFalse(is_analysis_snapshot_current(*altered))

    def test_control_flow_status_explains_syntax_errors_without_claiming_a_graph(self):
        report = analyze_source("def bad(:\n pass\n", "python", include_cfg=False)
        message = control_flow_status_message(report, "python")
        self.assertIn("Syntax error at line 1", message)
        self.assertNotEqual(message, "Generating control-flow graph...")

    def test_hash_cache_returns_independent_report_copies(self):
        code = "def cached_value():\n    return 17\n"
        first = analyze_source(code, "python", include_cfg=False)
        first["errors"].append({"code": "caller mutation"})
        second = analyze_source(code, "python", include_cfg=False)
        self.assertNotIn("caller mutation", {item.get("code") for item in second["errors"]})

    def test_ai_request_helper_retries_once_and_enforces_timeout(self):
        calls = []
        def transient():
            calls.append(len(calls) + 1)
            return "## AI Error: temporary" if len(calls) == 1 else "completed"
        result = asyncio.run(run_blocking_with_retry(
            transient, timeout=1, retry_if=lambda value: value.startswith("## AI Error")
        ))
        self.assertEqual(result, "completed")
        self.assertEqual(len(calls), 2)

        def slow():
            time.sleep(0.05)
            return "late"
        with self.assertRaises(asyncio.TimeoutError):
            asyncio.run(run_blocking_with_retry(slow, timeout=0.001))

    def test_quality_and_duration_persist_and_legacy_history_says_not_available(self):
        with tempfile.TemporaryDirectory() as temp:
            db = Path(temp) / "audits.sqlite3"
            quality = score_analysis(full_report())
            audit_id = save_audit(filename="quality.py", language="python", code="pass",
                                  issues=[], style_score=100, quality=quality,
                                  analysis_duration_ms=18.5, owner_id="quality-owner", db_path=db)
            stored = get_audit(audit_id, owner_id="quality-owner", db_path=db)
            self.assertEqual(stored["quality"]["overall_score"], 100)
            self.assertEqual(stored["analysis_duration_ms"], 18.5)
            summary = normalize_audit_summaries(list_audit_summaries(owner_id="quality-owner", db_path=db))[0]
            detail = normalize_audit_detail(stored)
            self.assertEqual(summary["quality_score"], 100)
            self.assertEqual(detail["quality_algorithm_version"], ALGORITHM_VERSION)
            old = normalize_audit_summaries([{"audit_id": "old", "quality": {}}])[0]
            self.assertEqual(old["quality_score_display"], "Not available")
            old_detail = normalize_audit_detail({"audit_id": "old", "quality": {}})
            self.assertEqual(old_detail["quality_score_display"], "Not available")


if __name__ == "__main__":
    unittest.main()
