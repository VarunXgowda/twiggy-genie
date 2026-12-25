"""Lightweight in-memory sliding-window IP rate limiter (single-instance API)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import Request

from app.errors import AppError


class SlidingWindowRateLimiter:
    """Thread-safe sliding-window rate limiter keyed by client identifier."""

    def __init__(self, *, max_requests: int, window_seconds: float) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key: str, *, now: float | None = None) -> bool:
        """Record an attempt and return True if within the configured limit."""
        ts = time.monotonic() if now is None else now
        cutoff = ts - self.window_seconds
        with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(ts)
            return True

    def reset(self) -> None:
        """Clear recorded counters (intended for isolated tests)."""
        with self._lock:
            self._hits.clear()


def client_ip_key(request: Request) -> str:
    """Resolve client IP key without trusting arbitrary spoofed headers."""
    if request.client is not None and request.client.host:
        return request.client.host
    return "unknown"


def enforce_rate_limit(limiter: SlidingWindowRateLimiter, request: Request, *, scope: str) -> None:
    """Raise 429 RATE_LIMITED when a client exceeds the endpoint rate limit."""
    key = f"{scope}:{client_ip_key(request)}"
    if not limiter.allow(key):
        raise AppError(
            code="RATE_LIMITED",
            message="Too many requests. Please wait before retrying.",
            status_code=429,
            details={"scope": scope, "retry_after_seconds": int(limiter.window_seconds)},
            headers={"Retry-After": str(int(limiter.window_seconds))},
        )
