"""Unit tests for Phase 6 deployment helpers: Neon TLS URL normalization and JSON logging."""

from __future__ import annotations

import json
import logging

import pytest

from app.db.session import _require_postgres_url
from app.logging_config import JsonLineFormatter


def test_neon_tls_url_normalization() -> None:
    """Converts postgres/postgresql + sslmode/channel_binding cleanly for asyncpg."""
    neon_url = (
        "postgresql://user:p%40ss@ep-cool-pooler.ap-southeast-1.aws.neon.tech/neondb"
        "?sslmode=require&channel_binding=require"
    )
    normalized = _require_postgres_url(neon_url)
    assert normalized.startswith("postgresql+asyncpg://user:p%40ss@")
    assert "ssl=require" in normalized
    assert "sslmode=" not in normalized
    assert "channel_binding" not in normalized

    # postgres:// alias also normalizes cleanly
    alias = _require_postgres_url("postgres://u:p@host/db?sslmode=verify-full")
    assert alias == "postgresql+asyncpg://u:p@host/db?ssl=verify-full"

    # Non-Postgres URLs remain strictly rejected.
    with pytest.raises(ValueError, match="postgresql\\+asyncpg"):
        _require_postgres_url("sqlite:///tmp/nope.db")


def test_json_line_formatter_outputs_safe_structured_fields() -> None:
    """Emits valid JSON-line log records with request metadata and no secret keys."""
    formatter = JsonLineFormatter()
    record = logging.LogRecord(
        name="twiggy.http",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="http_request",
        args=(),
        exc_info=None,
    )
    record.request_id = "req123"
    record.method = "GET"
    record.path = "/health"
    record.status = 200
    record.outcome = "ok"
    record.latency_ms = 1.25
    # Even if a caller accidentally passes a sensitive extra, formatter must not emit it.
    record.token = "tg_secret_should_never_log"

    parsed = json.loads(formatter.format(record))
    assert parsed["request_id"] == "req123"
    assert parsed["status"] == 200
    assert parsed["latency_ms"] == 1.25
    assert "token" not in parsed
    assert "tg_secret_should_never_log" not in json.dumps(parsed)
