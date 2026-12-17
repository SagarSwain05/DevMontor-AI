"""Safe recursive source scanner for a user-selected local project directory."""
from __future__ import annotations

import logging
import os
import re
from pathlib import Path

from pathspec import GitIgnoreSpec

from codementor.services.ast_analyzer import analyze_ast
from codementor.services.linter_service import (
    check_complexity, check_errors, check_security, check_style,
)

logger = logging.getLogger(__name__)
SOURCE_EXTENSIONS = {
    ".py": "python", ".pyi": "python", ".js": "javascript", ".jsx": "javascript",
    ".ts": "typescript", ".tsx": "typescript", ".java": "java", ".c": "c",
    ".h": "c", ".cc": "cpp", ".cpp": "cpp", ".hpp": "cpp", ".go": "go",
    ".rs": "rust", ".rb": "ruby", ".php": "php", ".swift": "swift", ".kt": "kotlin",
}
EXCLUDED_DIRS = {
    ".git", ".venv", "venv", "env", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".ruff_cache", ".tox", "node_modules", "dist", "build", ".next", ".web",
    "site-packages", "coverage", "chroma", "chroma_db", "target", "vendor",
}
SENSITIVE_NAMES = {".env", "credentials", "secrets", "id_rsa", "id_ed25519"}
SENSITIVE_SUFFIXES = {".pem", ".key", ".p12", ".pfx", ".keystore", ".secret"}


def is_sensitive_file(path: Path) -> bool:
    name = path.name.lower()
    return (
        name in SENSITIVE_NAMES or name.startswith(".env.")
        or any(part in name for part in ("credential", "secret", "private_key", "api_key"))
        or path.suffix.lower() in SENSITIVE_SUFFIXES
    )


def _ignored(relative: str, is_dir: bool, specs: list[tuple[str, GitIgnoreSpec]]) -> bool:
    ignored = False
    for base, spec in specs:
        prefix = base.rstrip("/")
        if prefix and relative != prefix and not relative.startswith(prefix + "/"):
            continue
        local = relative[len(prefix) + 1:] if prefix else relative
        candidate = local.rstrip("/") + ("/" if is_dir else "")
        result = spec.check_file(candidate)
        if result.index is not None:
            ignored = result.include
    return ignored


def _severity_counts(issues: list[dict]) -> dict[str, int]:
    return {level: sum(item.get("severity") == level for item in issues)
            for level in ("error", "warning", "info")}


def suspicious_code_checks(code: str) -> list[dict]:
    """Report a small set of high-signal risky patterns without echoing secrets."""
    patterns = (
        (re.compile(r"""(?i)\b(?:api[_-]?key|secret|token|password)\b\s*[:=]\s*(['"])[^'"\n]{8,}\1"""),
         "HARDCODED_CREDENTIAL", "Potential hardcoded credential assignment.",
         "Read secrets from environment variables or a secret manager."),
        (re.compile(r"\beval\s*\("),
         "DYNAMIC_EVAL", "Dynamic eval() call can execute untrusted input.",
         "Avoid eval; parse expected data or use an explicit dispatch table."),
        (re.compile(r"\binnerHTML\s*="),
         "UNSAFE_HTML", "Direct innerHTML assignment can introduce script injection.",
         "Use textContent or sanitize trusted HTML before insertion."),
        (re.compile(r"\bverify\s*=\s*False\b"),
         "TLS_VERIFY_DISABLED", "TLS certificate verification is disabled.",
         "Keep certificate verification enabled and fix the trust configuration."),
    )
    findings = []
    for line_number, line in enumerate(code.splitlines(), 1):
        for pattern, code_id, message, recommendation in patterns:
            match = pattern.search(line)
            if match:
                findings.append({
                    "line": line_number, "col": match.start() + 1, "code": code_id,
                    "message": message, "severity": "warning", "category": "security",
                    "recommendation": recommendation,
                })
    return findings


def _issue_recommendation(issue: dict) -> str:
    code = issue.get("code", "")
    known = {
        "SyntaxError": "Correct the reported syntax before relying on deeper analysis.",
        "UnusedImport": "Remove the import if it is no longer needed.",
        "UnusedVariable": "Remove the assignment or use the value intentionally.",
        "UndefinedName": "Define or import this name before use.",
        "E501": "Wrap the statement across multiple lines.",
        "W291": "Remove trailing whitespace.",
        "NO_VAR": "Use const for bindings that do not change, otherwise let.",
        "LOOSE_EQ": "Use strict equality after confirming the type behavior.",
        "HARDCODED_CREDENTIAL": "Move the value to an environment variable or secret manager; do not commit it.",
        "DYNAMIC_EVAL": "Replace dynamic evaluation with a safe parser or explicit operation map.",
        "UNSAFE_HTML": "Use textContent or sanitize markup before displaying it.",
        "TLS_VERIFY_DISABLED": "Enable certificate verification and repair the trust configuration.",
    }
    return known.get(code, f"Review the finding and update the code: {issue.get('message', 'see location')}.")


def scan_project_directory(root: str | Path, *, max_files: int = 300,
                            max_file_bytes: int = 256_000) -> dict:
    """Analyze source files only; never imports or executes project code."""
    project = Path(root).expanduser().resolve(strict=True)
    if not project.is_dir():
        raise NotADirectoryError(f"Not a project directory: {project}")
    max_files = max(1, min(int(max_files), 1000))
    matches: list[tuple[str, Path]] = []
    specs: list[tuple[str, GitIgnoreSpec]] = []
    skipped_oversize = 0

    for current, dirs, filenames in os.walk(project, followlinks=False):
        current_path = Path(current)
        relative_dir = current_path.relative_to(project).as_posix()
        base = "" if relative_dir == "." else relative_dir
        ignore_file = current_path / ".gitignore"
        if ignore_file.is_file():
            try:
                specs.append((base, GitIgnoreSpec.from_lines(
                    ignore_file.read_text(encoding="utf-8").splitlines()
                )))
            except (OSError, UnicodeError):
                logger.warning("Could not read .gitignore under %s", base or ".")

        retained = []
        for dirname in sorted(dirs):
            child_rel = f"{base}/{dirname}" if base else dirname
            if (dirname.lower() in EXCLUDED_DIRS
                    or _ignored(child_rel, True, specs)
                    or (current_path / dirname).is_symlink()):
                continue
            retained.append(dirname)
        dirs[:] = retained

        for filename in sorted(filenames):
            path = current_path / filename
            relative = path.relative_to(project).as_posix()
            language = SOURCE_EXTENSIONS.get(path.suffix.lower())
            if (not language or is_sensitive_file(path) or path.is_symlink()
                    or _ignored(relative, False, specs)):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                continue
            if size > max_file_bytes:
                skipped_oversize += 1
                continue
            matches.append((relative, path))
            if len(matches) > max_files:
                break
        if len(matches) > max_files:
            break

    truncated = len(matches) > max_files
    matches = matches[:max_files]
    results = []
    for relative, path in matches:
        language = SOURCE_EXTENSIONS[path.suffix.lower()]
        try:
            code = path.read_text(encoding="utf-8")
        except (OSError, UnicodeError) as exc:
            results.append({"path": relative, "filename": path.name, "language": language,
                            "issues": [], "style_score": 0, "complexity": 0,
                            "fetch_error": f"Unable to read source ({type(exc).__name__})."})
            continue
        try:
            style = check_style(code, language)
            issues = check_errors(code, language) + style["issues"]
            complexity = 0
            if language == "python":
                ast_info = analyze_ast(code)
                if (not ast_info["syntax_ok"]
                        and not any(item.get("code") == "SyntaxError" for item in issues)):
                    err = ast_info["syntax_error"]
                    issues.append({"line": err.get("lineno") or 0, "col": err.get("offset") or 0,
                                   "code": "SyntaxError", "message": err["message"],
                                   "severity": "error", "category": "error"})
                complexity_issues = check_complexity(code)
                complexity = ast_info.get("complexity", 0)
                issues.extend(complexity_issues)
                issues.extend(check_security(code))
            issues.extend(suspicious_code_checks(code))
            issues = [{**issue, "recommendation": _issue_recommendation(issue)} for issue in issues]
        except Exception as exc:
            logger.exception("Static scan failed for %s", relative)
            issues = [{"line": 0, "col": 0, "code": "SCAN_ERROR",
                       "message": f"Static analysis failed ({type(exc).__name__}).",
                       "severity": "error", "category": "tool",
                       "recommendation": "Check analyzer installation and source syntax."}]
            style, complexity = {"score": 0}, 0
        if len(issues) > 50:
            issues = issues[:50]
        severity = _severity_counts(issues)
        results.append({
            "path": relative, "filename": path.name, "language": language,
            "issues": issues, "severity_breakdown": severity,
            "error_count": severity["error"], "style_score": style["score"],
            "complexity": complexity,
            "flagged": severity["error"] > 0 or severity["warning"] > 0,
            "fetch_error": "",
        })
    return {
        "root": str(project), "files": results, "truncated": truncated,
        "skipped_oversize": skipped_oversize,
        "summary": {"files_scanned": len(results),
                    "files_flagged": sum(row.get("flagged", False) for row in results),
                    "files_with_errors": sum(row.get("error_count", 0) > 0 for row in results)},
    }
