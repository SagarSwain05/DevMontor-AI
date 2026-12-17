"""Normalize persisted history records before exposing them to Reflex rendering."""
from __future__ import annotations


def normalize_snippets(rows: object) -> list[dict]:
    if not isinstance(rows, list):
        return []
    normalized = []
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        try:
            score = max(0, min(100, int(raw.get("style_score") or 0)))
            errors = max(0, int(raw.get("error_count") or 0))
        except (TypeError, ValueError):
            score, errors = 0, 0
        created = str(raw.get("created_at") or "")
        normalized.append({
            **raw,
            "id": raw.get("id") or 0,
            "title": str(raw.get("title") or "untitled"),
            "code": str(raw.get("code") or ""),
            "language": str(raw.get("language") or "unknown"),
            "style_score": score,
            "error_count": errors,
            "score_color": "green" if score >= 80 else ("yellow" if score >= 50 else "red"),
            "has_errors": errors > 0,
            "date_display": created[:10] or "Date unavailable",
        })
    return normalized


def normalize_audit_summaries(rows: object) -> list[dict]:
    if not isinstance(rows, list):
        return []
    normalized = []
    for raw in rows:
        if not isinstance(raw, dict) or not raw.get("audit_id"):
            continue
        try:
            score = max(0, min(100, int(raw.get("style_score") or 0)))
            counts = {
                key: max(0, int(raw.get(key) or 0))
                for key in ("error_count", "warning_count", "info_count")
            }
        except (TypeError, ValueError):
            score, counts = 0, {"error_count": 0, "warning_count": 0, "info_count": 0}
        quality = raw.get("quality") if isinstance(raw.get("quality"), dict) else {}
        overall = quality.get("overall_score")
        try:
            overall = max(0, min(100, int(overall))) if overall is not None else None
        except (TypeError, ValueError):
            overall = None
        normalized.append({
            **raw,
            "audit_id": str(raw["audit_id"]),
            "filename": str(raw.get("filename") or "untitled"),
            "language": str(raw.get("language") or "unknown"),
            "date_display": str(raw.get("date_display") or "Date unavailable"),
            "style_score": score,
            "quality_score": overall,
            "quality_grade": str(quality.get("grade") or "Not available"),
            "quality_score_display": f"{overall}/100 · {quality.get('grade', 'Not available')}" if overall is not None else "Not available",
            "quality_algorithm_version": str(quality.get("algorithm_version") or ""),
            **counts,
            "ai_summary": str(raw.get("ai_summary") or ""),
        })
    return normalized


def normalize_audit_detail(row: object) -> dict:
    if not isinstance(row, dict):
        return {}
    audit = dict(row)
    raw_issues = row.get("issues") if isinstance(row.get("issues"), list) else []
    safe_issues = []
    for issue in raw_issues:
        if not isinstance(issue, dict):
            continue
        safe_issues.append({
            **issue,
            "severity": str(issue.get("severity") or "info"),
            "code": str(issue.get("code") or "UNKNOWN"),
            "line": issue.get("line") or 0,
            "message": str(issue.get("message") or "No message provided."),
        })
    quality = row.get("quality") if isinstance(row.get("quality"), dict) else {}
    overall = quality.get("overall_score")
    try:
        overall = max(0, min(100, int(overall))) if overall is not None else None
    except (TypeError, ValueError):
        overall = None
    category_scores = quality.get("category_scores") if isinstance(quality.get("category_scores"), dict) else {}
    category_status = quality.get("category_status") if isinstance(quality.get("category_status"), dict) else {}
    categories = [
        ("Correctness", "correctness", 30), ("Security", "security", 25),
        ("Maintainability", "maintainability", 20), ("Readability and style", "readability", 15),
        ("Complexity", "complexity", 10),
    ]
    quality_rows = [{
        "label": label,
        "score_display": f"{category_scores[key]}/100" if category_scores.get(key) is not None else "Not available",
        "weight_display": f"{weight}%",
        "status": str(category_status.get(key) or "unavailable"),
    } for label, key, weight in categories]
    optimization = row.get("optimization") if isinstance(row.get("optimization"), dict) else {}
    comparison = optimization.get("quality_comparison") if isinstance(optimization.get("quality_comparison"), dict) else {}
    before_score = comparison.get("original", {}).get("overall_score")
    after_score = comparison.get("optimized", {}).get("overall_score")
    optimization_quality_display = (f"{before_score}/100 → {after_score}/100"
                                    if before_score is not None and after_score is not None
                                    else "Not available")
    audit.update({
        "filename": str(row.get("filename") or "untitled"),
        "language": str(row.get("language") or "unknown"),
        "created_at": str(row.get("created_at") or ""),
        "code_snapshot": str(row.get("code_snapshot") or ""),
        "ai_summary": str(row.get("ai_summary") or ""),
        "issues": safe_issues,
        "optimization": optimization,
        "optimization_quality_display": optimization_quality_display,
        "quality": quality,
        "quality_score": overall,
        "quality_score_display": f"{overall}/100 · {quality.get('grade', 'Not available')}" if overall is not None else "Not available",
        "quality_algorithm_version": str(quality.get("algorithm_version") or "Not available"),
        "quality_category_rows": quality_rows,
        "analysis_duration_ms": max(0, float(row.get("analysis_duration_ms") or 0)),
    })
    return audit
