"""Small process-local controls for production deployment mode."""
from __future__ import annotations

from collections import defaultdict, deque
from contextlib import contextmanager
import os
import threading
import time


def public_mode() -> bool:
    return os.getenv("DEVMENTOR_PUBLIC_DEPLOYMENT", "false").strip().lower() in {"1", "true", "yes"}


def reflex_cloud_mode() -> bool:
    """Whether this process is the separately configured Reflex Cloud build."""
    return os.getenv("DEVMENTOR_CLOUD_MODE", "false").strip().lower() in {"1", "true", "yes"}


def external_ai_allowed(consent: bool) -> bool:
    """Require explicit per-browser consent before hosted providers see user data."""
    return not reflex_cloud_mode() or bool(consent)


_rate_lock = threading.Lock()
_requests: dict[tuple[str, str], deque[float]] = defaultdict(deque)
try:
    _inference_limit = max(1, int(os.getenv("DEVMENTOR_MAX_CONCURRENT_INFERENCE", "2")))
except ValueError:
    _inference_limit = 2
_inference_slots = threading.BoundedSemaphore(_inference_limit)


def allow_action(owner_id: str, action: str, *, limit: int, window_seconds: int = 60) -> bool:
    """Bound per-workspace requests in this process; use a proxy for multi-worker limits."""
    now = time.monotonic()
    key = (owner_id, action)
    with _rate_lock:
        recent = _requests[key]
        while recent and now - recent[0] >= window_seconds:
            recent.popleft()
        if len(recent) >= limit:
            return False
        recent.append(now)
        return True


@contextmanager
def inference_slot(timeout_seconds: float = 15.0):
    """Limit local model concurrency and fail clearly under overload."""
    acquired = _inference_slots.acquire(timeout=timeout_seconds)
    if not acquired:
        raise TimeoutError("The local AI service is busy. Retry shortly.")
    try:
        yield
    finally:
        _inference_slots.release()
