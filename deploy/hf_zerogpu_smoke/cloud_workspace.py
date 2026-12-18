"""Signed anonymous workspace identities for the hosted Gradio edition.

The browser holds only a bearer token; ownership is derived after HMAC
verification and is never accepted as an unsigned callback argument.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
import uuid


_SIGNING_KEY = os.environ.get("DEVMENTOR_WORKSPACE_SIGNING_KEY", "").encode()
if len(_SIGNING_KEY) < 32:
    # Hugging Face free Spaces may restart and discard this process key. This
    # keeps active runtime workspaces isolated, but makes old browser tokens
    # expire safely after a restart unless an owner-provided Space secret exists.
    _SIGNING_KEY = secrets.token_bytes(32)
TOKEN_TTL_SECONDS = 60 * 60 * 24 * 365


def issue_workspace_token(now: int | None = None) -> str:
    owner = uuid.uuid4().hex
    expires = (int(time.time()) if now is None else int(now)) + TOKEN_TTL_SECONDS
    payload = f"{owner}.{expires}"
    signature = hmac.new(_SIGNING_KEY, payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}.{signature}"


def verify_workspace_token(token: str | None, now: int | None = None) -> str | None:
    if not isinstance(token, str) or len(token) > 256:
        return None
    try:
        owner, expires_text, signature = token.split(".", 2)
        if len(owner) != 32 or any(char not in "0123456789abcdef" for char in owner):
            return None
        expires = int(expires_text)
        if expires <= (int(time.time()) if now is None else int(now)):
            return None
        payload = f"{owner}.{expires}"
        expected = hmac.new(_SIGNING_KEY, payload.encode(), hashlib.sha256).hexdigest()
        return owner if hmac.compare_digest(signature, expected) else None
    except (ValueError, TypeError):
        return None


def initialize_workspace(token: str | None) -> tuple[str, str]:
    owner = verify_workspace_token(token)
    if owner:
        return token, "Private workspace ready. Hosted processing is performed on this Space."
    return issue_workspace_token(), "A new private workspace was created for this browser."
