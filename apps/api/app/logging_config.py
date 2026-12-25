"""Structured JSON-line logging with request correlation and secret safety (Section 14.4)."""

from __future__ import annotations

import json
import logging
import sys
import time
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

_SENSITIVE_FIELDS = frozenset(
    {
        "authorization",
        "password",
        "password_hash",
        "token",
        "raw_token",
        "api_key",
        "llm_api_key",
        "database_url",
        "confirmation_id",
        "secret",
    }
)


class JsonLineFormatter(logging.Formatter):
    """Emit structured single-line JSON logs without exposing sensitive fields."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        for key in ("request_id", "user_id", "tool", "method", "path", "status", "outcome"):
            value = getattr(record, key, None)
            if value is not None and key.lower() not in _SENSITIVE_FIELDS:
                payload[key] = value
        latency_ms = getattr(record, "latency_ms", None)
        if latency_ms is not None:
            payload["latency_ms"] = latency_ms
        if record.exc_info:
            payload["exc_type"] = record.exc_info[0].__name__ if record.exc_info[0] else "Exception"
        return json.dumps(payload, separators=(",", ":"))


def configure_json_logging(level: str = "info") -> None:
    """Configure root stdout handler for JSON-line logs (safe for Render log drains)."""
    root = logging.getLogger()
    numeric = getattr(logging, level.upper(), logging.INFO)
    root.setLevel(numeric)

    # Avoid duplicating handlers if create_app() is invoked multiple times (e.g. tests).
    if any(isinstance(h.formatter, JsonLineFormatter) for h in root.handlers):
        return

    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonLineFormatter())
    root.addHandler(handler)


class RequestLoggingMiddleware(BaseHTTPMiddleware):
    """Log every HTTP request with correlation ID, path, status, and latency (no secrets)."""

    def __init__(self, app: Any) -> None:
        super().__init__(app)
        self._logger = logging.getLogger("twiggy.http")

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        start = time.perf_counter()
        outcome = "ok"
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            outcome = "error" if status_code >= 500 else "ok"
            response.headers["X-Request-ID"] = request_id
            return response
        except Exception:
            outcome = "error"
            raise
        finally:
            latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            self._logger.info(
                "http_request",
                extra={
                    "request_id": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": status_code,
                    "outcome": outcome,
                    "latency_ms": latency_ms,
                },
            )
