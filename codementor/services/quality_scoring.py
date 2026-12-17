"""Deterministic code quality scoring, version 1.

The score is a transparent static-analysis summary, not proof that code works
or is secure. Missing critical analyzers make the overall result unavailable.
"""
from __future__ import annotations

from collections import Counter

ALGORITHM_VERSION = "quality-v1"
WEIGHTS = {
    "correctness": 30,
    "security": 25,
    "maintainability": 20,
    "readability": 15,
    "complexity": 10,
}
GRADE_THRESHOLDS = ((90, "A"), (80, "B"), (70, "C"), (60, "D"), (0, "F"))


def _clamp(value: float) -> int:
    return max(0, min(100, round(value)))


def _unique(items: list[dict]) -> list[dict]:
    seen: set[tuple] = set()
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = (item.get("category"), item.get("code"), item.get("line"), item.get("message"))
        if key not in seen:
            seen.add(key)
            result.append(item)
    return result


def _penalty_score(items: list[dict], *, security: bool = False) -> tuple[int, list[str]]:
    deductions = {"error": 20, "warning": 8, "info": 1}
    total = 0
    explanations = []
    for item in _unique(items):
        code = str(item.get("code", ""))
        if code in {"TOOL_MISSING", "TOOL_ERROR", "TOOL_FALLBACK", "TOOL_UNAVAILABLE"}:
            continue
        severity = str(item.get("severity", "info")).lower()
        if security:
            bandit = str(item.get("bandit_severity", "")).upper()
            points = {"HIGH": 40, "MEDIUM": 25, "LOW": 10}.get(bandit)
        else:
            points = None
        points = points if points is not None else deductions.get(severity, 1)
        total += points
        explanations.append(f"-{points} for {code or 'finding'} at line {item.get('line', 0)} ({severity}).")
    return max(0, 100 - min(total, 100)), explanations


def _grade(score: int | None) -> str:
    if score is None:
        return "Not available"
    return next(label for threshold, label in GRADE_THRESHOLDS if score >= threshold)


def score_analysis(report: dict, language: str = "python") -> dict:
    """Return stable weighted scores and explicit coverage/completeness state."""
    lang = language.lower().lstrip(".")
    if not report or report.get("status") == "not_analyzed":
        return _unavailable("not_analyzed", "Analyze source code to calculate quality.")
    if lang not in {"python", "py"}:
        return _unavailable("unsupported", f"Full quality scoring is not configured for {language}.")

    errors = list(report.get("errors") or [])
    style = report.get("style") if isinstance(report.get("style"), dict) else {}
    security = list(report.get("security") or [])
    complexity = list(report.get("complexity") or [])
    analyzers = report.get("analyzer_status") if isinstance(report.get("analyzer_status"), dict) else {}
    syntax_valid = report.get("ast_info", {}).get("syntax_ok", True)

    correctness_findings = [x for x in errors if x.get("category") in {"error", "correctness"}]
    correctness, correctness_notes = _penalty_score(correctness_findings)
    security_issues = [x for x in security if x.get("category") != "tool"]
    security_score, security_notes = _penalty_score(security_issues, security=True)

    mi = report.get("maintainability")
    maintainability = _clamp(mi) if isinstance(mi, (int, float)) and not isinstance(mi, bool) else None
    style_issues = _unique(list(style.get("issues") or []))
    line_count = report.get("ast_info", {}).get("nonblank_line_count")
    if not isinstance(line_count, int):
        line_count = report.get("ast_info", {}).get("line_count", 0)
    style_penalty = sum(6 if item.get("severity") == "error"
                        else 3 if item.get("severity") == "warning" else 0
                        for item in style_issues)
    readability = (_clamp(100 - min(round(100 * style_penalty / (max(line_count, 1) + 10)), 100))
                   if isinstance(style.get("score"), (int, float)) else None)

    ast_complexity = report.get("ast_info", {}).get("complexity")
    if isinstance(ast_complexity, (int, float)):
        decision_points = max(0, ast_complexity - 1)
        complexity_deduction = min(100, decision_points * 2)
        for item in _unique(complexity):
            value = item.get("complexity")
            if isinstance(value, (int, float)):
                complexity_deduction += max(0, value - 5) * 4
        complexity_score = _clamp(100 - min(100, complexity_deduction))
    else:
        complexity_score = None

    statuses = {
        "correctness": analyzers.get("correctness", "available"),
        "security": analyzers.get("security", "available"),
        "maintainability": analyzers.get("maintainability", "available"),
        "readability": analyzers.get("readability", "available"),
        "complexity": analyzers.get("complexity", "available"),
    }
    categories = {
        "correctness": correctness,
        "security": security_score,
        "maintainability": maintainability,
        "readability": readability,
        "complexity": complexity_score,
    }
    for name, status in statuses.items():
        if status != "available":
            categories[name] = None
    missing = [name for name in WEIGHTS if categories[name] is None or statuses[name] != "available"]
    invalid_source = not syntax_valid
    complete = not missing and not invalid_source
    overall = None
    if complete:
        overall = _clamp(sum(categories[name] * weight for name, weight in WEIGHTS.items()) / 100)
    severity_counts = Counter()
    for issue in _unique(errors + list(style.get("issues") or []) + security + complexity):
        severity_counts[str(issue.get("severity", "info")).lower()] += 1

    explanations = [
        f"Correctness is weighted at {WEIGHTS['correctness']}% and deducts 20/8/1 points per unique error/warning/info finding.",
        f"Security is weighted at {WEIGHTS['security']}%; Bandit HIGH/MEDIUM/LOW issues deduct 40/25/10 points.",
        (f"Maintainability uses the Radon index {maintainability}/100 ({WEIGHTS['maintainability']}% weight); the index is not additionally penalized." if maintainability is not None and statuses["maintainability"] == "available" else
         f"Maintainability is unavailable; Radon did not return an index ({WEIGHTS['maintainability']}% weight)."),
        (f"Readability uses the deduplicated style score {readability}/100 ({WEIGHTS['readability']}% weight): each unique style error/warning contributes 6/3 points, normalized by nonblank lines + 10 and clamped; issue details are listed above." if readability is not None and statuses["readability"] == "available" else
         f"Readability is unavailable; the style analyzer did not return a score ({WEIGHTS['readability']}% weight)."),
        (f"Complexity starts at 100 and deducts 2 points per AST decision above the first plus 4 per Radon complexity point above 5 ({WEIGHTS['complexity']}% weight); score: {complexity_score}/100." if complexity_score is not None and statuses["complexity"] == "available" else
         f"Complexity is unavailable; AST/Radon did not return a measure ({WEIGHTS['complexity']}% weight)."),
        "Overall score is the weighted category average, rounded to the nearest integer and clamped to 0–100.",
        *correctness_notes,
        *security_notes,
    ]
    if invalid_source:
        explanations.append("Overall score is unavailable because the source has a syntax error.")
    if missing:
        explanations.append("Overall score is unavailable because analysis coverage is incomplete: " + ", ".join(missing) + ".")
    return {
        "algorithm_version": ALGORITHM_VERSION,
        "status": "available" if complete else ("invalid_source" if invalid_source else "partial"),
        "analysis_complete": complete,
        "overall_score": overall,
        "grade": _grade(overall),
        "weights": dict(WEIGHTS),
        "category_scores": categories,
        "category_status": statuses,
        "severity_counts": {key: severity_counts.get(key, 0) for key in ("error", "warning", "info")},
        "explanations": explanations,
        "caveat": "A high score does not prove functional correctness or security.",
    }


def _unavailable(status: str, explanation: str) -> dict:
    return {
        "algorithm_version": ALGORITHM_VERSION,
        "status": status,
        "analysis_complete": False,
        "overall_score": None,
        "grade": "Not available",
        "weights": dict(WEIGHTS),
        "category_scores": {key: None for key in WEIGHTS},
        "category_status": {key: status for key in WEIGHTS},
        "severity_counts": {"error": 0, "warning": 0, "info": 0},
        "explanations": [explanation],
        "caveat": "A high score does not prove functional correctness or security.",
    }
