"""
Database CRUD operations using Reflex's built-in SQLModel session.
Abstracts all DB calls away from the State layer.
"""

import reflex as rx
import logging
from threading import RLock
from sqlalchemy import text
from datetime import datetime, timezone

logger = logging.getLogger(__name__)
_migration_lock = RLock()
_migration_done = False


def _public_snippet(snippet) -> dict:
    result = snippet.model_dump()
    result.pop("owner_id", None)
    return result


def _ensure_model_tables() -> None:
    """Create missing Reflex model tables without dropping or rewriting data."""
    global _migration_done
    with _migration_lock:
        if _migration_done:
            return
        from codementor.models import ChatLog, Snippet  # noqa: F401
        rx.Model.create_all()
        # Additive migration: historical rows remain NULL-owned and hidden.
        with rx.session() as session:
            for table in ("snippet", "chatlog"):
                columns = {row[1] for row in session.exec(text(f"PRAGMA table_info({table})")).all()}
                if columns and "owner_id" not in columns:
                    try:
                        session.exec(text(f"ALTER TABLE {table} ADD COLUMN owner_id VARCHAR"))
                    except Exception:
                        # A sibling Reflex worker may have won the race to add it.
                        columns = {row[1] for row in session.exec(text(f"PRAGMA table_info({table})")).all()}
                        if "owner_id" not in columns:
                            raise
                if columns:
                    session.exec(text(f"CREATE INDEX IF NOT EXISTS idx_{table}_owner ON {table}(owner_id)"))
            session.commit()
        _migration_done = True


# ─── Snippet CRUD ─────────────────────────────────────────────────────────────

def save_snippet(data: dict, *, owner_id: str) -> dict | None:
    """Insert or return a new snippet. Returns the saved record as dict."""
    from codementor.models.snippet import Snippet

    try:
        _ensure_model_tables()
        with rx.session() as session:
            snippet = Snippet(
                title=data.get("title", "untitled.py"),
                code=data.get("code", ""),
                language=data.get("language", "python"),
                style_score=data.get("style_score", 0),
                error_count=data.get("error_count", 0),
                style_issue_count=data.get("style_issue_count", 0),
                created_at=datetime.now(timezone.utc).isoformat(),
                owner_id=owner_id,
            )
            session.add(snippet)
            session.commit()
            session.refresh(snippet)
            return _public_snippet(snippet)
    except Exception as e:
        logger.warning("Snippet save failed (%s)", type(e).__name__)
        return None


def get_snippets(*, owner_id: str, limit: int = 50) -> list[dict]:
    """Return recent snippets ordered by creation time desc."""
    from codementor.models.snippet import Snippet
    from sqlmodel import select

    try:
        _ensure_model_tables()
        with rx.session() as session:
            results = session.exec(
                select(Snippet).where(Snippet.owner_id == owner_id).order_by(Snippet.id.desc()).limit(limit)
            ).all()
            return [_public_snippet(s) for s in results]
    except Exception:
        logger.exception("Could not load saved snippets")
        raise


def get_snippet_by_id(snippet_id: int, *, owner_id: str) -> dict | None:
    """Fetch a single snippet by ID."""
    from codementor.models.snippet import Snippet

    try:
        _ensure_model_tables()
        with rx.session() as session:
            from sqlmodel import select
            snippet = session.exec(select(Snippet).where(
                Snippet.id == snippet_id, Snippet.owner_id == owner_id
            )).first()
            return _public_snippet(snippet) if snippet else None
    except Exception as e:
        logger.warning("Snippet lookup failed (%s)", type(e).__name__)
        return None


def delete_snippet(snippet_id: int, *, owner_id: str) -> bool:
    """Delete a snippet and cascade to related records."""
    from codementor.models.snippet import Snippet
    from codementor.models.chat_log import ChatLog

    try:
        _ensure_model_tables()
        with rx.session() as session:
            from sqlmodel import select, delete
            snippet = session.exec(select(Snippet).where(
                Snippet.id == snippet_id, Snippet.owner_id == owner_id
            )).first()
            if snippet:
                session.exec(delete(ChatLog).where(
                    ChatLog.snippet_id == snippet_id, ChatLog.owner_id == owner_id
                ))
                session.delete(snippet)
                session.commit()
                return True
        return False
    except Exception as e:
        logger.warning("Snippet deletion failed (%s)", type(e).__name__)
        return False


# ─── Chat Log CRUD ────────────────────────────────────────────────────────────

def save_chat_message(snippet_id: int, role: str, content: str, *, owner_id: str) -> bool:
    """Append a chat message to the log."""
    from codementor.models.chat_log import ChatLog
    from codementor.models.snippet import Snippet
    from sqlmodel import select

    try:
        _ensure_model_tables()
        with rx.session() as session:
            owned = session.exec(select(Snippet.id).where(
                Snippet.id == snippet_id, Snippet.owner_id == owner_id
            )).first()
            if owned is None:
                return False
            log = ChatLog(
                snippet_id=snippet_id,
                role=role,
                content=content,
                timestamp=datetime.now(timezone.utc).isoformat(),
                owner_id=owner_id,
            )
            session.add(log)
            session.commit()
            return True
    except Exception as e:
        logger.warning("Chat persistence failed (%s)", type(e).__name__)
        return False


def get_chat_history(snippet_id: int, *, owner_id: str) -> list[dict]:
    """Get all chat messages for a snippet."""
    from codementor.models.chat_log import ChatLog
    from codementor.models.snippet import Snippet
    from sqlmodel import select

    try:
        _ensure_model_tables()
        with rx.session() as session:
            results = session.exec(
                select(ChatLog)
                .join(Snippet, ChatLog.snippet_id == Snippet.id)
                .where(ChatLog.snippet_id == snippet_id)
                .where(ChatLog.owner_id == owner_id)
                .where(Snippet.owner_id == owner_id)
                .order_by(ChatLog.id)
            ).all()
            rows = [c.model_dump() for c in results]
            for row in rows:
                row.pop("owner_id", None)
            return rows
    except Exception as e:
        logger.warning("Chat history lookup failed (%s)", type(e).__name__)
        return []


def clear_owner_records(*, owner_id: str) -> dict[str, int]:
    """Clear only snippets and chat rows owned by one verified workspace."""
    from codementor.models.snippet import Snippet
    from codementor.models.chat_log import ChatLog
    from sqlmodel import delete
    _ensure_model_tables()
    with rx.session() as session:
        chats = session.exec(delete(ChatLog).where(ChatLog.owner_id == owner_id)).rowcount or 0
        snippets = session.exec(delete(Snippet).where(Snippet.owner_id == owner_id)).rowcount or 0
        session.commit()
    return {"snippets": snippets, "chat_messages": chats}
