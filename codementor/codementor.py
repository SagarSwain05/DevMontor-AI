"""
DevMentor-AI — main application entry point.
Registers all pages and configures the Reflex app.
"""

import reflex as rx
from starlette.responses import JSONResponse
from codementor.workspace_identity import WorkspaceIdentityMiddleware
from codementor.state import State

# Import all models so Reflex creates their tables
from codementor.models import Snippet, ChatLog  # noqa: F401

from codementor.pages.home import home
from codementor.pages.analyze import analyze
from codementor.pages.history import history
from codementor.pages.about import about
from codementor.pages.settings import settings


# ─── App Configuration ────────────────────────────────────────────────────────

app = rx.App(
    stylesheets=[
        "/styles/custom.css",
    ],
    api_transformer=WorkspaceIdentityMiddleware,
)


async def _healthz(_request):
    """Small liveness endpoint; it does not disclose configuration or data."""
    return JSONResponse({"status": "ok"})


app._api.add_route("/healthz", _healthz, methods=["GET"])


# ─── Register Pages ──────────────────────────────────────────────────────────

app.add_page(
    home,
    route="/",
    title="DevMentor-AI — Your AI-powered coding mentor.",
    description="DevMentor-AI helps you analyze Python code, understand issues, and improve your projects.",
    on_load=State.initialize_workspace,
)

app.add_page(
    analyze,
    route="/analyze",
    title="Analyze Code — DevMentor-AI",
    description="Review code and get practical, AI-powered guidance from DevMentor-AI.",
    on_load=State.initialize_workspace,
)

app.add_page(
    history,
    route="/history",
    title="History — DevMentor-AI",
    description="View saved code snippets and past DevMentor-AI analyses.",
    on_load=[State.initialize_workspace, State.load_history],
)

app.add_page(
    about,
    route="/about",
    title="About — DevMentor-AI",
    description="Learn about DevMentor-AI, its tech stack, and its modules.",
    on_load=State.initialize_workspace,
)

app.add_page(
    settings,
    route="/settings",
    title="Settings — DevMentor-AI",
    description="Configure DevMentor-AI preferences and AI providers.",
    on_load=[State.initialize_workspace, State.load_privacy_settings],
)
