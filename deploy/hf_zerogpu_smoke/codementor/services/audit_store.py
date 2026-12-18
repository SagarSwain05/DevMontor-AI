"""Persistent, local code-audit history using an additive SQLite database."""
from __future__ import annotations

from datetime import datetime, timezone
from contextlib import contextmanager
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import uuid

logger = logging.getLogger(__name__)
DEFAULT_DB = Path(os.getenv("DEVMENTOR_AUDIT_DB", "data/audit_history.sqlite3"))


def _connect(db_path: str | Path | None = None) -> sqlite3.Connection:
    path = Path(db_path) if db_path else DEFAULT_DB
    path = path.expanduser().resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA busy_timeout=10000")
    connection.execute("""
        CREATE TABLE IF NOT EXISTS code_audits (
            audit_id TEXT PRIMARY KEY,
            created_at TEXT NOT NULL,
            filename TEXT NOT NULL,
            language TEXT NOT NULL,
            code_snapshot TEXT NOT NULL,
            code_sha256 TEXT NOT NULL,
            issues_json TEXT NOT NULL,
            severity_json TEXT NOT NULL,
            style_score INTEGER NOT NULL,
            ai_summary TEXT NOT NULL DEFAULT '',
            optimization_json TEXT NOT NULL DEFAULT '{}',
            analysis_json TEXT NOT NULL DEFAULT '{}',
            quality_json TEXT NOT NULL DEFAULT '{}',
            analysis_duration_ms REAL NOT NULL DEFAULT 0,
            owner_id TEXT
        )
    """)
    # Additive migration for audit databases created by earlier app versions.
    columns = {row["name"] for row in connection.execute("PRAGMA table_info(code_audits)")}
    for name, ddl in (
        ("analysis_json", "ALTER TABLE code_audits ADD COLUMN analysis_json TEXT NOT NULL DEFAULT '{}'"),
        ("quality_json", "ALTER TABLE code_audits ADD COLUMN quality_json TEXT NOT NULL DEFAULT '{}'"),
        ("analysis_duration_ms", "ALTER TABLE code_audits ADD COLUMN analysis_duration_ms REAL NOT NULL DEFAULT 0"),
        ("owner_id", "ALTER TABLE code_audits ADD COLUMN owner_id TEXT"),
    ):
        if name not in columns:
            try:
                connection.execute(ddl)
            except sqlite3.OperationalError:
                # Another worker may have completed the same additive step.
                columns = {row["name"] for row in connection.execute("PRAGMA table_info(code_audits)")}
                if name not in columns:
                    raise
            columns.add(name)
    connection.execute("CREATE INDEX IF NOT EXISTS idx_code_audits_owner_created ON code_audits(owner_id, created_at DESC)")
    connection.execute("CREATE TABLE IF NOT EXISTS workspace_preferences (owner_id TEXT PRIMARY KEY, save_history INTEGER NOT NULL DEFAULT 1)")
    connection.commit()
    if path.exists():
        try:
            os.chmod(path, 0o600)
        except OSError:
            logger.debug("Could not restrict audit database permissions", exc_info=True)
    return connection


@contextmanager
def _database(db_path: str | Path | None = None):
    connection = _connect(db_path)
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def save_audit(*, owner_id: str, filename: str, language: str, code: str, issues: list[dict],
               style_score: int, ai_summary: str = "", audit_id: str | None = None,
               analysis_results: dict | None = None,
               quality: dict | None = None, analysis_duration_ms: float = 0,
               db_path: str | Path | None = None) -> str:
    """Insert exactly one completed audit and return its unique ID."""
    identifier = audit_id or str(uuid.uuid4())
    severity = {"error": 0, "warning": 0, "info": 0}
    for issue in issues:
        level = issue.get("severity", "info")
        severity[level] = severity.get(level, 0) + 1
    created = datetime.now(timezone.utc).isoformat()
    digest = hashlib.sha256(code.encode("utf-8")).hexdigest()
    with _database(db_path) as conn:
        conn.execute("""
            INSERT INTO code_audits
            (audit_id, created_at, filename, language, code_snapshot, code_sha256,
             issues_json, severity_json, style_score, ai_summary, optimization_json,
             analysis_json, quality_json, analysis_duration_ms, owner_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', ?, ?, ?, ?)
        """, (identifier, created, filename, language, code, digest,
              json.dumps(issues, ensure_ascii=False), json.dumps(severity),
              max(0, min(100, int(style_score))), ai_summary,
              json.dumps(analysis_results or {}, ensure_ascii=False, default=str),
              json.dumps(quality or {}, ensure_ascii=False, default=str),
              max(0.0, float(analysis_duration_ms)), owner_id))
    return identifier


def update_audit_summary(audit_id: str, *, owner_id: str, ai_summary: str | None = None,
                         optimization: dict | None = None,
                         db_path: str | Path | None = None) -> bool:
    with _database(db_path) as conn:
        row = conn.execute("SELECT optimization_json FROM code_audits WHERE audit_id=? AND owner_id=?", (audit_id, owner_id)).fetchone()
        if row is None:
            return False
        current = json.loads(row["optimization_json"] or "{}")
        if optimization is not None:
            current = optimization
        conn.execute("""
            UPDATE code_audits SET ai_summary=COALESCE(?, ai_summary), optimization_json=?
            WHERE audit_id=? AND owner_id=?
        """, (ai_summary, json.dumps(current, ensure_ascii=False), audit_id, owner_id))
    return True


def _json_or(value: str | None, fallback):
    try:
        return json.loads(value) if value else fallback
    except (TypeError, ValueError):
        return fallback


def _decode(row: sqlite3.Row) -> dict:
    item = dict(row)
    item.pop("owner_id", None)
    issues = _json_or(item.pop("issues_json", "[]"), [])
    severity = _json_or(item.pop("severity_json", "{}"), {})
    optimization = _json_or(item.pop("optimization_json", "{}"), {})
    analysis = _json_or(item.pop("analysis_json", "{}"), {})
    quality = _json_or(item.pop("quality_json", "{}"), {})
    item["issues"] = issues if isinstance(issues, list) else []
    item["severity_breakdown"] = severity if isinstance(severity, dict) else {}
    item["optimization"] = optimization if isinstance(optimization, dict) else {}
    item["analysis_results"] = analysis if isinstance(analysis, dict) else {}
    item["quality"] = quality if isinstance(quality, dict) else {}
    item["filename"] = item.get("filename") or "untitled"
    item["language"] = item.get("language") or "unknown"
    item["code_snapshot"] = item.get("code_snapshot") or ""
    item["created_at"] = item.get("created_at") or ""
    item["ai_summary"] = item.get("ai_summary") or ""
    item["issues"] = [
        {"severity": str(issue.get("severity") or "info"),
         "code": str(issue.get("code") or "UNKNOWN"),
         "line": issue.get("line") or 0,
         "message": str(issue.get("message") or "No message provided."),
         **{key: value for key, value in issue.items()
            if key not in {"severity", "code", "line", "message"}}}
        for issue in item["issues"] if isinstance(issue, dict)
    ] if isinstance(item["issues"], list) else []
    return item


def list_audits(*, owner_id: str, limit: int = 100, db_path: str | Path | None = None) -> list[dict]:
    try:
        with _database(db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM code_audits WHERE owner_id=? ORDER BY created_at DESC LIMIT ?",
                (owner_id, max(1, min(int(limit), 1000))),
            ).fetchall()
        return [_decode(row) for row in rows]
    except sqlite3.Error:
        logger.exception("Could not load code audit history")
        return []


def list_audit_summaries(*, owner_id: str, limit: int = 100, raise_errors: bool = False,
                         db_path: str | Path | None = None) -> list[dict]:
    """Load history cards without sending source snapshots to the browser state."""
    try:
        with _database(db_path) as conn:
            rows = conn.execute("""
                SELECT audit_id, created_at, filename, language, severity_json,
                       style_score, ai_summary, quality_json, analysis_duration_ms
                FROM code_audits WHERE owner_id=? ORDER BY created_at DESC LIMIT ?
            """, (owner_id, max(1, min(int(limit), 1000)))).fetchall()
        summaries = []
        for row in rows:
            counts = _json_or(row["severity_json"], {})
            quality = _json_or(row["quality_json"], {})
            if not isinstance(counts, dict):
                counts = {}
            if not isinstance(quality, dict):
                quality = {}
            summaries.append({**dict(row), "error_count": counts.get("error", 0),
                              "warning_count": counts.get("warning", 0),
                              "info_count": counts.get("info", 0),
                              "date_display": row["created_at"].replace("T", " ")[:19],
                              "quality": quality})
        return summaries
    except sqlite3.Error:
        logger.exception("Could not load code audit summaries")
        if raise_errors:
            raise
        return []


def get_audit(audit_id: str, *, owner_id: str, db_path: str | Path | None = None) -> dict | None:
    try:
        with _database(db_path) as conn:
            row = conn.execute("SELECT * FROM code_audits WHERE audit_id=? AND owner_id=?", (audit_id, owner_id)).fetchone()
        return _decode(row) if row else None
    except sqlite3.Error:
        logger.exception("Could not load audit %s", audit_id)
        return None


def delete_audit(audit_id: str, *, owner_id: str, db_path: str | Path | None = None) -> bool:
    try:
        with _database(db_path) as conn:
            cursor = conn.execute("DELETE FROM code_audits WHERE audit_id=? AND owner_id=?", (audit_id, owner_id))
        return cursor.rowcount == 1
    except sqlite3.Error:
        logger.exception("Could not delete audit %s", audit_id)
        return False


def get_history_enabled(owner_id: str, *, db_path: str | Path | None = None) -> bool:
    with _database(db_path) as conn:
        row = conn.execute("SELECT save_history FROM workspace_preferences WHERE owner_id=?", (owner_id,)).fetchone()
    return bool(row[0]) if row else True


def set_history_enabled(owner_id: str, enabled: bool, *, db_path: str | Path | None = None) -> None:
    with _database(db_path) as conn:
        conn.execute("INSERT INTO workspace_preferences(owner_id,save_history) VALUES(?,?) "
                     "ON CONFLICT(owner_id) DO UPDATE SET save_history=excluded.save_history",
                     (owner_id, int(enabled)))


def clear_owner_audits(owner_id: str, *, db_path: str | Path | None = None) -> int:
    with _database(db_path) as conn:
        cursor = conn.execute("DELETE FROM code_audits WHERE owner_id=?", (owner_id,))
    return cursor.rowcount


def export_owner_audits(owner_id: str, *, db_path: str | Path | None = None) -> list[dict]:
    return list_audits(owner_id=owner_id, limit=1000, db_path=db_path)
