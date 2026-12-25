"""Phase 0 tests for health endpoint and typed configuration."""

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_returns_ok() -> None:
    """GET /health returns HTTP 200 with expected payload."""
    settings = Settings(app_env="test", allowed_origins="http://localhost:3000")
    client = TestClient(create_app(settings))

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "service": "twiggy-genie-api",
        "version": "0.1.0",
        "environment": "test",
    }


def test_settings_parses_origins_and_hosts() -> None:
    """Comma-separated origins and hosts are parsed cleanly without blanks."""
    settings = Settings(
        allowed_origins="http://localhost:3000, https://example.vercel.app , ",
        allowed_hosts="localhost, 127.0.0.1, api.example.com",
    )

    assert settings.allowed_origins_list == [
        "http://localhost:3000",
        "https://example.vercel.app",
    ]
    assert settings.allowed_hosts_list == [
        "localhost",
        "127.0.0.1",
        "api.example.com",
    ]


def test_cors_allows_configured_origin_and_blocks_other() -> None:
    """CORS middleware allows explicit configured origins only."""
    settings = Settings(app_env="test", allowed_origins="http://localhost:3000")
    client = TestClient(create_app(settings))

    allowed = client.options(
        "/health",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert allowed.headers.get("access-control-allow-origin") == "http://localhost:3000"

    blocked = client.options(
        "/health",
        headers={
            "Origin": "https://evil.example.com",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert "access-control-allow-origin" not in blocked.headers
