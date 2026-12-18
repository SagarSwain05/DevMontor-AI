"""Adapters around the existing, deterministic DevMentor-AI backend services."""
from __future__ import annotations

import base64
import json
import logging
import re
import time
from pathlib import Path

from codementor.services.analysis_service import analyze_source, analyze_control_flow
from codementor.services.quality_scoring import score_analysis
from codementor.services.audit_store import (
    delete_audit, get_audit, list_audit_summaries, save_audit,
    update_audit_summary,
)
from codementor.services.github_service import (
    fetch_repo_tree, fetch_single_file, parse_github_url,
)

logger = logging.getLogger(__name__)
MAX_SOURCE_CHARS = 100_000
MAX_REPO_FILES = 30
MAX_REPO_FILE_BYTES = 100_000
_SECRET_PATH = re.compile(r"(?i)(?:^|/)(?:\.env(?:\..*)?|credentials?|secrets?|id_rsa|id_ed25519)(?:/|$)")


def _safe_filename(filename: str) -> str:
    value = Path(str(filename or "untitled")).name
    value = re.sub(r"[^A-Za-z0-9_.+-]", "_", value)[:120]
    return value or "untitled"


def run_static_analysis(source: str, language: str, filename: str, owner_id: str) -> dict:
    """Run the shared analyzers, score, and one owner-scoped persistent audit."""
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Add source code before running analysis.")
    if len(source) > MAX_SOURCE_CHARS:
        raise ValueError(f"Source exceeds the {MAX_SOURCE_CHARS:,}-character analysis limit.")
    language = (language or "python").lower().lstrip(".")
    started = time.perf_counter()
    report = analyze_source(source, language, include_cfg=False, owner_id=owner_id)
    quality = score_analysis(report, language)
    elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
    issues = (
        list(report.get("errors") or [])
        + list((report.get("style") or {}).get("issues") or [])
        + list(report.get("security") or [])
        + list(report.get("complexity") or [])
    )
    style_score = (report.get("style") or {}).get("score", 0)
    audit_id = save_audit(
        owner_id=owner_id,
        filename=_safe_filename(filename),
        language=language,
        code=source,
        issues=issues,
        style_score=style_score,
        analysis_results={key: value for key, value in report.items() if key != "cfg_image"},
        quality=quality,
        analysis_duration_ms=elapsed_ms,
    )
    return {
        "report": report,
        "quality": quality,
        "issues": issues,
        "audit_id": audit_id,
        "elapsed_ms": elapsed_ms,
    }


def get_history(owner_id: str) -> list[dict]:
    return list_audit_summaries(owner_id=owner_id, limit=100)


def open_history_item(audit_id: str, owner_id: str) -> dict | None:
    return get_audit(audit_id, owner_id=owner_id)


def delete_history_item(audit_id: str, owner_id: str, confirmed: bool) -> bool:
    if not confirmed:
        raise ValueError("Confirm deletion before removing this audit.")
    return delete_audit(audit_id, owner_id=owner_id)


def update_history_summary(audit_id: str, owner_id: str, *, ai_summary: str | None = None,
                           optimization: dict | None = None) -> bool:
    """Update a workspace audit only after its owner token was verified."""
    if not re.fullmatch(r"[a-f0-9]{32}", owner_id or ""):
        raise ValueError("The private workspace could not be verified.")
    return update_audit_summary(
        audit_id, owner_id=owner_id, ai_summary=ai_summary,
        optimization=optimization,
    )


def control_flow(source: str, language: str, owner_id: str) -> tuple[dict, bytes | None]:
    result = analyze_control_flow(source, language, owner_id=owner_id)
    image_data = result.get("image") or ""
    if not image_data.startswith("data:image/png;base64,"):
        return result, None
    try:
        return result, base64.b64decode(image_data.partition(",")[2], validate=True)
    except (ValueError, TypeError):
        logger.warning("CFG image could not be decoded")
        result["error"] = "Control-flow graph image could not be decoded."
        return result, None


def import_public_github_repo(url: str, github_token: str | None = None) -> dict:
    """Fetch bounded GitHub code; optional user PAT is request-scoped only."""
    if not isinstance(url, str) or len(url) > 500:
        raise ValueError("Enter a valid public GitHub repository URL.")
    if github_token is not None:
        if not isinstance(github_token, str) or len(github_token) > 512 or any(ord(char) < 32 for char in github_token):
            raise ValueError("The GitHub token format is invalid.")
        github_token = github_token.strip() or None
    parsed = parse_github_url(url)
    if parsed.get("type") == "unknown":
        raise ValueError(parsed.get("error", "Unsupported GitHub URL."))
    if parsed.get("type") == "single_file":
        if _SECRET_PATH.search(parsed.get("path", "")):
            raise ValueError("Sensitive paths are excluded from repository import.")
        result = fetch_single_file(
            parsed["owner"], parsed["repo"], parsed["branch"], parsed["path"], github_token
        )
        if not result.get("ok"):
            raise RuntimeError(result.get("error", "Could not fetch public file."))
        row = {
            "path": result["path"], "filename": result["filename"],
            "language": _language_for_path(result["path"]),
            "code": result["content"],
        }
        rows = [row]
        branch = parsed["branch"]
        truncated = False
    else:
        tree = fetch_repo_tree(parsed["owner"], parsed["repo"], parsed.get("branch", "main"), github_token)
        if not tree.get("ok"):
            raise RuntimeError(tree.get("error", "Could not fetch public repository."))
        branch = tree.get("branch", "main")
        truncated = bool(tree.get("truncated"))
        rows = []
        for item in tree.get("files", [])[:MAX_REPO_FILES]:
            path = str(item.get("path", ""))
            if item.get("size", 0) > MAX_REPO_FILE_BYTES or _SECRET_PATH.search(path):
                continue
            fetched = fetch_single_file(parsed["owner"], parsed["repo"], branch, path, github_token)
            if not fetched.get("ok") or not isinstance(fetched.get("content"), str):
                continue
            rows.append({
                "path": path, "filename": Path(path).name,
                "language": item.get("language") or _language_for_path(path),
                "code": fetched["content"],
            })
    for row in rows:
        result = analyze_source(row["code"], row["language"], include_cfg=False,
                                owner_id="public-github-scan")
        row["analysis"] = result
        row["issue_count"] = sum(len(result.get(key) or []) for key in ("errors", "security", "complexity")) + len((result.get("style") or {}).get("issues", []))
        row["style_score"] = (result.get("style") or {}).get("score")
    return {
        "owner": parsed["owner"], "repo": parsed["repo"], "branch": branch,
        "files": rows, "truncated": truncated,
        "files_scanned": len(rows),
        "files_flagged": sum(bool(row["issue_count"]) for row in rows),
    }


def _language_for_path(path: str) -> str:
    suffix = Path(path).suffix.lower()
    return {
        ".py": "python", ".pyi": "python", ".js": "javascript",
        ".jsx": "javascript", ".ts": "typescript", ".tsx": "typescript",
        ".java": "java", ".c": "c", ".h": "c", ".cpp": "cpp",
        ".go": "go", ".rs": "rust", ".md": "markdown",
    }.get(suffix, "text")


def issues_markdown(result: dict) -> str:
    issues = result.get("issues") or []
    if not issues:
        return "No findings from the available static checks."
    rows = ["| Severity | Code | Line | Finding |", "|---|---|---:|---|"]
    for item in issues[:200]:
        message = str(item.get("message", "")).replace("|", "\\|").replace("\n", " ")
        rows.append(f"| {item.get('severity','info')} | `{item.get('code','')}` | {item.get('line',0)} | {message} |")
    return "\n".join(rows)


def quality_markdown(quality: dict) -> str:
    score = quality.get("overall_score")
    if score is None:
        return f"**Score unavailable** ({quality.get('status','unknown')}). " + " ".join(quality.get("explanations", [])[:1])
    return f"### {score}/100 · Grade {quality.get('grade')}\n\n" + "\n".join(
        f"- **{name.title()}:** {value if value is not None else 'unavailable'} ({quality.get('category_status',{}).get(name,'unknown')})"
        for name, value in quality.get("category_scores", {}).items()
    )


def json_summary(result: dict) -> str:
    return json.dumps({
        "audit_id": result.get("audit_id"),
        "duration_ms": result.get("elapsed_ms"),
        "findings": len(result.get("issues") or []),
        "quality": result.get("quality"),
        "analyzer_status": (result.get("report") or {}).get("analyzer_status"),
    }, indent=2, ensure_ascii=False)
