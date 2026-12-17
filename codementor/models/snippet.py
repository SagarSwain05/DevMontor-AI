"""Snippet model — stores code submissions."""

import reflex as rx
from sqlalchemy import Index
from typing import Optional


class Snippet(rx.Model, table=True):
    """A saved code snippet with analysis metadata."""

    title: str = "untitled.py"
    code: str = ""
    language: str = "python"
    style_score: int = 0
    error_count: int = 0
    style_issue_count: int = 0
    created_at: str = ""
    owner_id: Optional[str] = None
    __table_args__ = (Index("idx_snippet_owner", "owner_id"),)

    class Config:
        arbitrary_types_allowed = True
