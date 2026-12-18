import os
import sys
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# Granian's native macOS worker is responsible for repeated SIGABRT crashes
# recorded under Python 3.14 (tokio-rt-worker frames in _granian.cpython-314).
# Reflex supports Uvicorn for development; it is already installed with this
# project. Keep Granian available as an explicit opt-in, but use Uvicorn by
# default for this affected local runtime. Set REFLEX_USE_GRANIAN=true to opt in.
if sys.platform == "darwin" and sys.version_info >= (3, 14):
    os.environ.setdefault("REFLEX_USE_GRANIAN", "false")

import reflex as rx
from reflex.plugins.sitemap import SitemapPlugin

# Local audit/RAG stores are mutable runtime data. Reflex's dev watcher watches
# every top-level project directory by default, so SQLite commits can restart
# the backend in the middle of an Analyze request. Keep any user-specified
# exclusions and add the app's data directory without requiring a special
# command-line launch.
_project_root = Path(__file__).resolve().parent
_reload_excluded_paths = (
    _project_root / "data",
    _project_root / "evaluation",
    _project_root / "docs",
    _project_root / "tests",
    _project_root / "alembic",
)
_reload_exclusions = [
    path for path in os.environ.get("REFLEX_HOT_RELOAD_EXCLUDE_PATHS", "").split(os.pathsep)
    if path
]
for _excluded_path in _reload_excluded_paths:
    if _excluded_path.exists():
        _excluded_path_resolved = str(_excluded_path.resolve())
        if _excluded_path_resolved not in {str(Path(path).expanduser().resolve()) for path in _reload_exclusions}:
            _reload_exclusions.append(_excluded_path_resolved)
os.environ["REFLEX_HOT_RELOAD_EXCLUDE_PATHS"] = os.pathsep.join(_reload_exclusions)

# Only use DATABASE_URL if it looks like a real URL (not the placeholder)
_db_url = os.environ.get("DATABASE_URL", "")
if not _db_url or "user:password@host" in _db_url or _db_url == "sqlite:///codementor.db":
    _db_url = "sqlite:///codementor.db"

_public_mode = os.environ.get("DEVMENTOR_PUBLIC_DEPLOYMENT", "false").strip().lower() in {"1", "true", "yes"}
_reflex_cloud = os.environ.get("REFLEX_IS_REFLEX_CLOUD", "false").strip().lower() in {"1", "true", "yes"}
_reflex_cloud_deployment = os.environ.get("DEVMENTOR_CLOUD_MODE", "false").strip().lower() in {"1", "true", "yes"}
_deploy_url = os.environ.get("REFLEX_DEPLOY_URL", "").strip()
_api_url = os.environ.get("REFLEX_API_URL", "").strip()
_allowed_origins = [origin.strip() for origin in os.environ.get("REFLEX_CORS_ALLOWED_ORIGINS", "").split(",") if origin.strip()]
if _public_mode:
    if len(os.environ.get("REFLEX_SECRET_KEY", "").encode()) < 32:
        raise RuntimeError("Public deployment requires a persistent REFLEX_SECRET_KEY of at least 32 bytes.")
    if not (_reflex_cloud and _reflex_cloud_deployment):
        if not _deploy_url.startswith("https://") or not _api_url.startswith("https://"):
            raise RuntimeError("Public deployment requires HTTPS REFLEX_DEPLOY_URL and REFLEX_API_URL.")
        if not _allowed_origins or any(not origin.startswith("https://") for origin in _allowed_origins):
            raise RuntimeError("Set REFLEX_CORS_ALLOWED_ORIGINS to the HTTPS frontend origin(s).")

config = rx.Config(
    app_name="codementor",
    db_url=_db_url,
    tailwind=None,
    plugins=[
        rx.plugins.RadixThemesPlugin(
            theme=rx.theme(
                appearance="dark",
                accent_color="blue",
                gray_color="slate",
                radius="medium",
                scaling="95%",
            ),
        ),
    ],
    disable_plugins=[SitemapPlugin],
    # Use the local backend for local runs; deployments can set this explicitly.
    # Reflex Cloud's proxy supplies the public API host and Reflex rewrites
    # the default localhost endpoint to the page host. Keep explicit URLs for
    # self-hosted/public deployments; avoid baking a developer's loopback IP.
    api_url=_api_url or "http://localhost:8000",
    deploy_url=_deploy_url or None,
    cors_allowed_origins=_allowed_origins or (["*"] if _reflex_cloud else ([ _deploy_url ] if _deploy_url else [])),
    is_reflex_cloud=_reflex_cloud,
    trusted_proxy_hops=int(os.environ.get("REFLEX_TRUSTED_PROXY_HOPS", "0")),
    frontend_port=int(os.environ.get("REFLEX_FRONTEND_PORT", "3000")),
    backend_port=int(os.environ.get("REFLEX_BACKEND_PORT", "8000" if _reflex_cloud else ("3000" if _public_mode else "8000"))),
    backend_host=os.environ.get("REFLEX_BACKEND_HOST", "0.0.0.0" if _public_mode else "127.0.0.1"),
)
