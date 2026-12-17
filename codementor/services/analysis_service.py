"""One safe orchestration entry point for deterministic static code analysis."""
from __future__ import annotations

import asyncio
import logging
import copy
import hashlib
from collections import OrderedDict
from threading import RLock

from codementor.services.ast_analyzer import analyze_ast

logger = logging.getLogger(__name__)


def apply_optimization_code(current: str, original: str, candidate: str,
                            *, confirmed: bool, current_filename: str | None = None,
                            original_filename: str | None = None,
                            current_language: str | None = None,
                            original_language: str | None = None) -> tuple[bool, str, str]:
    """Guarded apply operation: explicit confirmation and unchanged source required."""
    if not confirmed:
        return False, current, "Preview the optimization before applying it."
    if not candidate.strip():
        return False, current, "There is no optimized source to apply."
    if current != original:
        return False, current, "Editor content changed after preview; generate a fresh optimization."
    if original_filename is not None and current_filename != original_filename:
        return False, current, "A different file is open; generate a fresh optimization for this file."
    if original_language is not None and current_language != original_language:
        return False, current, "The editor language changed after preview; generate a fresh optimization."
    return True, candidate, ""


def sync_editor_file(files: list[dict], filename: str, source: str) -> list[dict]:
    """Return a file list whose active-file buffer exactly matches editor source."""
    updated = []
    found = False
    for item in files if isinstance(files, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("name") == filename:
            updated.append({**item, "code": source})
            found = True
        else:
            updated.append(item)
    if not found:
        updated.append({"name": filename, "code": source})
    return updated


def audit_analysis_payload(report: dict) -> dict:
    """Keep structured analysis in SQLite without embedding a large graph image."""
    return {key: value for key, value in report.items() if key != "cfg_image"}


def prepare_optimization_baseline(source: str, filename: str, baseline: str,
                                 baseline_filename: str, ready: bool) -> tuple[str, str, bool]:
    """Keep the first source snapshot for repeated optimizer previews of one file."""
    if not ready or baseline_filename != filename:
        return source, filename, True
    return baseline, baseline_filename, True


def is_analysis_snapshot_current(revision: int, current_revision: int,
                                 source: str, current_source: str,
                                 language: str, current_language: str,
                                 filename: str, current_filename: str) -> bool:
    """Reject background results after the editor or active file has changed."""
    return (revision == current_revision and source == current_source
            and language == current_language and filename == current_filename)


def control_flow_status_message(report: dict, language: str) -> str:
    """Return an explicit pending, syntax-error, or unsupported CFG status."""
    if language == "python":
        ast_info = report.get("ast_info") if isinstance(report, dict) else {}
        if ast_info.get("syntax_ok"):
            return "Generating control-flow graph..."
        syntax = ast_info.get("syntax_error") or {}
        return (f"Syntax error at line {syntax.get('lineno', 0)}: "
                f"{syntax.get('message', 'invalid Python')}")
    return (report.get("cfg_error", "") if isinstance(report, dict)
            else "Control-flow analysis is unavailable.")


async def run_blocking_with_retry(request, *, timeout: float, retry_if=None):
    """Run a blocking provider request off-loop with one optional retry."""
    result = await asyncio.wait_for(asyncio.to_thread(request), timeout=timeout)
    if retry_if is not None and retry_if(result):
        result = await asyncio.wait_for(asyncio.to_thread(request), timeout=timeout)
    return result


def _analyze_source_uncached(code: str, language: str = "python", include_cfg: bool = True) -> dict:
    """Return real analyzer results; optional tool failures become diagnostics."""
    if not code.strip():
        return {
            "ast_info": analyze_ast(""), "errors": [], "style": {"issues": [], "score": 100},
            "complexity": [], "security": [], "maintainability": 100,
            "cfg_image": "", "cfg_error": "No source code was provided.",
            "cfg_summary": {}, "cfg_summary_text": "", "status": "not_analyzed",
        }
    if language == "python":
        ast_info = analyze_ast(code)
    else:
        ast_info = {
            "syntax_ok": True, "syntax_error": None, "functions": [], "classes": [],
            "imports": [], "complexity": 0, "line_count": len(code.splitlines()),
            "node_count": 0,
        }
    diagnostics = []
    try:
        from codementor.services import linter_service
    except Exception as exc:
        logger.exception("Static-analysis tools could not be imported")
        linter_service = None
        diagnostics.append({
            "line": 0, "col": 0, "code": "ANALYZER_IMPORT_ERROR",
            "message": f"Static-analysis tools could not be imported ({type(exc).__name__}).",
            "severity": "info", "category": "tool",
        })

    def run_tool(name, method, fallback):
        diagnostic_name = name.upper().replace(" ", "_")
        if linter_service is None:
            return fallback
        function = getattr(linter_service, method, None)
        if function is None:
            diagnostics.append({
                "line": 0, "col": 0, "code": f"{diagnostic_name}_UNAVAILABLE",
                "message": f"{name} analysis is unavailable in this installation.",
                "severity": "info", "category": "tool",
            })
            return fallback
        try:
            return function(code, language) if method in {"check_errors", "check_style"} else function(code)
        except Exception as exc:
            logger.exception("%s analysis failed", name)
            diagnostics.append({
                "line": 0, "col": 0, "code": f"{diagnostic_name}_ERROR",
                "message": f"{name} analysis failed ({type(exc).__name__}); other checks continued.",
                "severity": "info", "category": "tool",
            })
            return fallback

    errors = run_tool("Static checks", "check_errors", [])
    style = run_tool("Style", "check_style", {"issues": [], "score": 0})
    if language == "python":
        complexity = run_tool("Complexity", "check_complexity", [])
        security = run_tool("Security", "check_security", [])
        maintainability = run_tool("Maintainability", "get_maintainability_index", 0)
        if not ast_info.get("syntax_ok") and not any(item.get("code") == "SyntaxError" for item in errors):
            syntax = ast_info.get("syntax_error") or {}
            errors.append({
                "line": syntax.get("lineno") or 0, "col": syntax.get("offset") or 0,
                "code": "SyntaxError", "message": syntax.get("message", "Invalid Python syntax."),
                "severity": "error", "category": "error",
            })
    else:
        complexity, security, maintainability = [], [], 0
        diagnostics.extend([
            {"line": 0, "col": 0, "code": "COMPLEXITY_UNSUPPORTED",
             "message": f"Cyclomatic complexity analysis is not configured for {language}.",
             "severity": "info", "category": "tool"},
            {"line": 0, "col": 0, "code": "SECURITY_UNSUPPORTED",
             "message": f"Security analysis is not configured for {language}.",
             "severity": "info", "category": "tool"},
            {"line": 0, "col": 0, "code": "MAINTAINABILITY_UNSUPPORTED",
             "message": f"Maintainability scoring is not configured for {language}.",
             "severity": "info", "category": "tool"},
        ])
        errors.extend(diagnostics)
    if diagnostics:
        for diagnostic in diagnostics:
            if diagnostic not in errors:
                errors.append(diagnostic)
    if not isinstance(style, dict):
        style = {"issues": [], "score": 0}
        errors.append({"line": 0, "col": 0, "code": "STYLE_RESULT_INVALID",
                       "message": "Style analyzer returned an unsupported result.",
                       "severity": "info", "category": "tool"})
    style.setdefault("issues", [])
    style.setdefault("score", 0)

    cfg_image, cfg_error, cfg_summary, cfg_summary_text = "", "", {}, ""
    if language == "python" and include_cfg:
        try:
            from codementor.services.cfg_service import generate_cfg, summarize_control_flow
            cfg_summary = summarize_control_flow(code)
            if cfg_summary.get("syntax_ok"):
                counts = cfg_summary["counts"]
                cfg_summary_text = (
                    f"Functions: {counts['functions']} · Loops: {counts['loops']} · "
                    f"Branches: {counts['branches']} · Returns/raises: {counts['returns']}"
                )
                cfg_image = generate_cfg(code)
                if not cfg_image:
                    cfg_error = "CFG renderer could not produce an image for this source."
            else:
                syntax = cfg_summary.get("error", {})
                cfg_error = f"Syntax error at line {syntax.get('line', 0)}: {syntax.get('message', 'invalid Python')}"
        except (ImportError, RuntimeError, OSError) as exc:
            logger.exception("Control-flow visualization is unavailable")
            cfg_error = f"Control-flow visualization unavailable ({type(exc).__name__}); static analysis completed."
        except Exception as exc:
            logger.exception("Control-flow visualization failed")
            cfg_error = f"Control-flow visualization failed ({type(exc).__name__}); static analysis completed."
    elif language != "python":
        cfg_error = f"Control Flow Graph is only available for Python (current: {language})."

    analyzer_status = {
        "correctness": "available",
        "security": "available",
        "maintainability": "available",
        "readability": "available",
        "complexity": "available",
    }
    if linter_service is not None:
        availability = getattr(linter_service, "analyzer_availability", None)
        if callable(availability):
            analyzer_status.update(availability(language))
    for diagnostic in diagnostics:
        code = diagnostic.get("code", "")
        if code.startswith(("STATIC_CHECKS_", "ANALYZER_IMPORT_")):
            analyzer_status["correctness"] = "unavailable"
        elif code.startswith("SECURITY_"):
            analyzer_status["security"] = "unavailable"
        elif code.startswith("COMPLEXITY_"):
            analyzer_status["complexity"] = "unavailable"
        elif code.startswith("MAINTAINABILITY_"):
            analyzer_status["maintainability"] = "unavailable"
        elif code.startswith("STYLE_"):
            analyzer_status["readability"] = "unavailable"
    if maintainability is None:
        analyzer_status["maintainability"] = "unavailable"
    for name, findings in (("correctness", errors), ("readability", style.get("issues", [])),
                           ("security", security), ("complexity", complexity)):
        if any(isinstance(item, dict) and item.get("code") in {"TOOL_MISSING", "TOOL_ERROR"}
               for item in findings):
            analyzer_status[name] = "unavailable"

    return {
        "ast_info": ast_info,
        "errors": errors,
        "style": style,
        "complexity": complexity,
        "security": security,
        "maintainability": maintainability,
        "cfg_image": cfg_image,
        "cfg_error": cfg_error,
        "cfg_summary": cfg_summary,
        "cfg_summary_text": cfg_summary_text,
        "severity_breakdown": {
            severity: sum(issue.get("severity") == severity
                           for issue in errors + style["issues"] + complexity + security)
            for severity in ("error", "warning", "info")
        },
        "analyzer_status": analyzer_status,
        "status": "complete" if language == "python" else "unsupported",
    }


_CACHE_LOCK = RLock()
_ANALYSIS_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_CFG_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_CACHE_MAX_SIZE = 128


def clear_owner_analysis_cache(owner_id: str) -> int:
    """Drop cached private source analysis for a workspace reset."""
    removed = 0
    with _CACHE_LOCK:
        for cache in (_ANALYSIS_CACHE, _CFG_CACHE):
            keys = [key for key in cache if key and key[0] == owner_id]
            for key in keys:
                cache.pop(key, None)
                removed += 1
    return removed


def _source_key(code: str, language: str, config_version: str) -> tuple[str, str, str]:
    digest = hashlib.sha256(code.encode("utf-8", errors="replace")).hexdigest()
    return digest, language, config_version


def _cached_result(cache: OrderedDict, key: tuple, builder) -> dict:
    with _CACHE_LOCK:
        result = cache.get(key)
        if result is not None:
            cache.move_to_end(key)
            return copy.deepcopy(result)
    result = builder()
    with _CACHE_LOCK:
        cache[key] = copy.deepcopy(result)
        cache.move_to_end(key)
        while len(cache) > _CACHE_MAX_SIZE:
            cache.popitem(last=False)
    return copy.deepcopy(result)


def analyze_source(code: str, language: str = "python", *, include_cfg: bool = True,
                   owner_id: str | None = None) -> dict:
    """Hash-keyed deterministic analysis; callers receive independent copies."""
    key = (owner_id or "local-test", *_source_key(code, language, "analyzers-v1"), include_cfg)
    return _cached_result(_ANALYSIS_CACHE, key,
                          lambda: _analyze_source_uncached(code, language, include_cfg=include_cfg))


def _control_flow_uncached(code: str, language: str) -> dict:
    """Build the Python CFG independently from linters, AI, and score work."""
    if language != "python":
        return {"image": "", "error": f"Control Flow Graph is only available for Python (current: {language}).", "summary": {}, "summary_text": ""}
    try:
        from codementor.services.cfg_service import generate_cfg, summarize_control_flow
        summary = summarize_control_flow(code)
        if not summary.get("syntax_ok"):
            syntax = summary.get("error", {})
            return {"image": "", "error": f"Syntax error at line {syntax.get('line', 0)}: {syntax.get('message', 'invalid Python')}", "summary": summary, "summary_text": ""}
        counts = summary["counts"]
        text = (f"Functions: {counts['functions']} · Loops: {counts['loops']} · "
                f"Branches: {counts['branches']} · Returns/raises: {counts['returns']}")
        image = generate_cfg(code)
        return {"image": image, "error": "" if image else "CFG renderer could not produce an image for this source.", "summary": summary, "summary_text": text}
    except Exception as exc:
        logger.exception("Control-flow visualization failed")
        return {"image": "", "error": f"Control-flow visualization unavailable ({type(exc).__name__}).", "summary": {}, "summary_text": ""}


def analyze_control_flow(code: str, language: str = "python", *, owner_id: str | None = None) -> dict:
    key = (owner_id or "local-test", *_source_key(code, language, "cfg-v1"))
    return _cached_result(_CFG_CACHE, key, lambda: _control_flow_uncached(code, language))


def compare_quality(original: str, optimized: str, language: str = "python", *, owner_id: str | None = None) -> dict:
    """Score both sources using the identical deterministic analysis path."""
    from codementor.services.quality_scoring import score_analysis
    before_report = analyze_source(original, language, include_cfg=False, owner_id=owner_id)
    after_report = analyze_source(optimized, language, include_cfg=False, owner_id=owner_id)
    before = score_analysis(before_report, language)
    after = score_analysis(after_report, language)
    def finding_summary(report: dict) -> dict:
        items = (list(report.get("errors") or [])
                 + list((report.get("style") or {}).get("issues") or [])
                 + list(report.get("security") or []) + list(report.get("complexity") or []))
        return {
            "errors": sum(item.get("severity") == "error" for item in items),
            "warnings": sum(item.get("severity") == "warning" for item in items),
            "info": sum(item.get("severity") == "info" for item in items),
            "security": sum(item.get("category") == "security" and item.get("code") not in {"TOOL_MISSING", "TOOL_ERROR"} for item in items),
            "complexity": sum(item.get("category") == "complexity" and item.get("code") != "CC-ESTIMATE" for item in items),
        }
    old_score, new_score = before.get("overall_score"), after.get("overall_score")
    return {
        "algorithm_version": before["algorithm_version"],
        "original": before,
        "optimized": after,
        "change": new_score - old_score if old_score is not None and new_score is not None else None,
        "comparison_status": "available" if old_score is not None and new_score is not None else "partial",
        "original_findings": finding_summary(before_report),
        "optimized_findings": finding_summary(after_report),
    }
