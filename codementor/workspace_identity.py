"""Verified anonymous workspace identity for Reflex browser sessions.

Reflex runs State handlers in its event processor, outside the ASGI request
task. Request-local ContextVars therefore cannot be used as the authority for
workspace ownership. The signed Reflex SessionToken is validated by Reflex and
is propagated into EventContext; this module persistently binds that stable,
opaque session id to a server-generated workspace id at the ASGI boundary.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from http.cookies import SimpleCookie
from pathlib import Path

from reflex_base.event.context import EventContext
from reflex_base.session import SessionToken

logger = logging.getLogger(__name__)
COOKIE_NAME = "devmentor_workspace"
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 365 * 5


class WorkspaceIdentityError(RuntimeError):
    """Raised when a protected event has no verified workspace binding."""


def _secret() -> bytes:
    value = os.environ.get("REFLEX_SECRET_KEY", "")
    if len(value) < 32:
        raise RuntimeError("REFLEX_SECRET_KEY must be configured to enable private workspaces")
    return value.encode("utf-8")


def sign_identity(owner_id: str, expires_at: int, *, secret: bytes | None = None) -> str:
    payload = f"{owner_id}.{int(expires_at)}"
    key = secret if secret is not None else _secret()
    signature = hmac.new(key, payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_identity(token: str | None, *, now: int | None = None,
                    secret: bytes | None = None) -> str | None:
    if not token:
        return None
    try:
        owner_id, exp_text, signature = token.split(".", 2)
        if len(owner_id) != 32 or any(c not in "0123456789abcdef" for c in owner_id):
            return None
        expires = int(exp_text)
        if expires <= (int(time.time()) if now is None else int(now)):
            return None
        expected = sign_identity(owner_id, expires, secret=secret).rsplit(".", 1)[1]
        return owner_id if hmac.compare_digest(signature, expected) else None
    except (ValueError, TypeError, RuntimeError):
        return None


def _identity_db_path() -> Path:
    configured = os.environ.get("DEVMENTOR_WORKSPACE_IDENTITY_DB")
    return Path(configured or "data/workspace_identity.sqlite3").expanduser().resolve()


def _session_db(*, create: bool = False) -> sqlite3.Connection:
    path = _identity_db_path()
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path, timeout=10)
    connection.execute("PRAGMA busy_timeout=10000")
    if create:
        connection.execute("""
            CREATE TABLE IF NOT EXISTS workspace_session_bindings (
                reflex_session_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                created_at INTEGER NOT NULL
            )
        """)
        connection.commit()
        try:
            os.chmod(path, 0o600)
        except OSError:
            logger.debug("Could not restrict workspace identity database permissions", exc_info=True)
    return connection


def bind_workspace_session(session_id: str, proposed_owner: str) -> str:
    """Atomically bind a verified Reflex session to the first assigned owner.

    Existing bindings are authoritative. This makes concurrent handshakes and
    recovery from a deleted/tampered workspace cookie deterministic.
    """
    if (not isinstance(session_id, str) or len(session_id) != 64
            or any(char not in "0123456789abcdef" for char in session_id)):
        raise WorkspaceIdentityError("The browser session could not be verified. Reload and retry.")
    if (not isinstance(proposed_owner, str) or len(proposed_owner) != 32
            or any(char not in "0123456789abcdef" for char in proposed_owner)):
        raise WorkspaceIdentityError("The private workspace identity is invalid. Reload and retry.")
    conn = _session_db(create=True)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT owner_id FROM workspace_session_bindings WHERE reflex_session_id=?",
            (session_id,),
        ).fetchone()
        if row:
            owner_id = row[0]
        else:
            owner_id = proposed_owner
            conn.execute(
                "INSERT INTO workspace_session_bindings(reflex_session_id, owner_id, created_at) VALUES(?,?,?)",
                (session_id, owner_id, int(time.time())),
            )
        conn.commit()
        return str(owner_id)
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def lookup_workspace_session(session_id: str) -> str | None:
    """Resolve a stable Reflex session binding without creating one."""
    path = _identity_db_path()
    if not path.exists():
        return None
    conn = _session_db()
    try:
        row = conn.execute(
            "SELECT owner_id FROM workspace_session_bindings WHERE reflex_session_id=?",
            (session_id,),
        ).fetchone()
        return str(row[0]) if row else None
    finally:
        conn.close()


def current_workspace_owner() -> str:
    """Return the owner bound to Reflex's verified event session.

    The ASGI ContextVar remains useful only for request diagnostics. It is
    deliberately not an authority here because Reflex event workers do not
    inherit the request task's context.
    """
    try:
        event_context = EventContext.get()
    except LookupError as exc:
        raise WorkspaceIdentityError(
            "Your private workspace is still initializing. Retry the action in a moment."
        ) from exc
    session = event_context.session_token
    if session is None or session is SessionToken.SYSTEM:
        raise WorkspaceIdentityError(
            "Your private workspace is still initializing. Retry the action in a moment."
        )
    session_id = getattr(session, "id", None)
    if not isinstance(session_id, str):
        raise WorkspaceIdentityError(
            "Your private workspace could not be verified. Reload the page and retry."
        )
    owner_id = lookup_workspace_session(session_id)
    if owner_id is None:
        raise WorkspaceIdentityError(
            "Your private workspace is still initializing. Reload the page and retry."
        )
    return owner_id


def _secure_cookie(scope: dict) -> bool:
    if scope.get("scheme") == "https" or os.environ.get("REFLEX_API_URL", "").lower().startswith("https://"):
        return True
    env = os.environ.get("REFLEX_ENV", os.environ.get("ENVIRONMENT", "")).lower()
    return env in {"prod", "production"}


def _cookie_value(headers: list[tuple[bytes, bytes]]) -> str | None:
    for key, value in headers:
        if key.lower() == b"cookie":
            jar = SimpleCookie()
            try:
                jar.load(value.decode("latin1"))
                return jar[COOKIE_NAME].value if COOKIE_NAME in jar else None
            except Exception:
                return None
    return None


class WorkspaceIdentityMiddleware:
    """Bind signed workspace cookies to Reflex-validated HTTP/WS sessions."""

    def __init__(self, app):
        self.app = app

    @staticmethod
    async def _read_exchange_token(scope, receive):
        """Read and replay Reflex's small, signed session-exchange request.

        Reflex's browser can establish the socket before the exchange cookie is
        available. Its one-time exchange token is signed by Reflex and is the
        supported bridge back to the same SessionToken used by that socket.
        """
        if (scope.get("type") != "http" or scope.get("method") != "POST"
                or not scope.get("path", "").rstrip("/").endswith("/_reflex/session")):
            return None, receive
        messages = []
        chunks = []
        size = 0
        while True:
            message = await receive()
            messages.append(message)
            if message.get("type") != "http.request":
                break
            chunk = message.get("body", b"")
            size += len(chunk)
            if size <= 65536:
                chunks.append(chunk)
            if not message.get("more_body", False):
                break

        async def replay_receive():
            if messages:
                return messages.pop(0)
            return await receive()

        if size > 65536:
            return None, replay_receive
        try:
            payload = json.loads(b"".join(chunks) or b"{}")
        except (ValueError, UnicodeError, RecursionError):
            return None, replay_receive
        token = payload.get("session_token") if isinstance(payload, dict) else None
        if not isinstance(token, str):
            return None, replay_receive
        try:
            from reflex.config import get_config
            from reflex.session_middleware import _trusted_origin, trusted_session_origins
            from reflex_base.session import SessionTokenManager
            from starlette.requests import Request

            config = get_config()
            # Match Reflex 0.12's own protection against session fixation:
            # only a trusted frontend Origin may exchange a socket bootstrap
            # token for a browser session.
            if not _trusted_origin(
                Request(scope), trusted_session_origins(config), config.trusted_proxy_hops
            ):
                return None, replay_receive
            manager = SessionTokenManager(
                config.app_name,
                ttl=config.session_token_ttl,
                refresh_interval=config.session_token_refresh_interval,
                max_age=config.session_token_max_age,
            )
            verified = manager.decode(token, exchange=True)
        except Exception:
            logger.debug("Reflex session exchange token could not be validated", exc_info=True)
            verified = None
        return verified, replay_receive

    async def __call__(self, scope, receive, send):
        if scope["type"] not in {"http", "websocket"}:
            return await self.app(scope, receive, send)

        secret = _secret()
        incoming_cookie_owner = verify_identity(_cookie_value(scope.get("headers", [])), secret=secret)
        owner = incoming_cookie_owner or secrets.token_hex(16)
        session = scope.get("reflex.session")
        exchange_session, receive = await self._read_exchange_token(scope, receive)
        if session is None:
            session = exchange_session
        if session is not None and session is not SessionToken.SYSTEM:
            # SessionMiddleware is outside this transformer in Reflex 0.12. It
            # has already validated/decoded this object before our middleware.
            try:
                owner = bind_workspace_session(session.id, owner)
            except sqlite3.Error:
                logger.exception("Could not initialize private workspace session binding")
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1011})
                else:
                    await send({"type": "http.response.start", "status": 503,
                                "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                    await send({"type": "http.response.body",
                                "body": b"Private workspace initialization is temporarily unavailable. Retry shortly."})
                return

        # Reissue only when the cookie is absent, expired, tampered, or no
        # longer matches the authoritative binding for this Reflex session.
        issue_cookie = incoming_cookie_owner != owner
        expires = int(time.time()) + TOKEN_TTL_SECONDS
        token = sign_identity(owner, expires, secret=secret)
        state = scope.setdefault("state", {})
        state["workspace_owner_id"] = owner  # diagnostic only; never trusted by State.
        secure = "; Secure" if _secure_cookie(scope) else ""
        cookie = (f"{COOKIE_NAME}={token}; Path=/; Max-Age={TOKEN_TTL_SECONDS}; "
                  f"HttpOnly; SameSite=Lax{secure}").encode("ascii")

        async def send_with_identity(message):
            if issue_cookie and message["type"] in {"http.response.start", "websocket.accept"}:
                message = dict(message)
                message["headers"] = list(message.get("headers", [])) + [(b"set-cookie", cookie)]
            await send(message)

        await self.app(scope, receive, send_with_identity)
