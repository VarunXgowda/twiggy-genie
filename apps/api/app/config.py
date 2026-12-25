"""Typed application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings conforming to blueprint Section 14.1."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # Core runtime
    app_name: str = "Twiggy Genie API"
    app_version: str = "0.1.0"
    app_env: Literal["development", "test", "staging", "production"] = "development"
    log_level: str = "info"

    # Database (configured in Phase 1; placeholder in Phase 0)
    database_url: str = Field(
        default="",
        description="PostgreSQL connection string (used starting Phase 1).",
    )

    # Networking / CORS / MCP host allow-list
    public_base_url: str = "http://localhost:8000"
    allowed_origins: str = "http://localhost:3000"
    allowed_hosts: str = "localhost,127.0.0.1"
    mcp_internal_url: str = "http://127.0.0.1:8000/mcp"

    # LLM provider placeholders (used starting Phase 7)
    llm_provider: str = "gemini"
    llm_model: str = "gemini-3.8-flash"
    llm_api_key: str = ""

    # Policy / auth / simulation defaults (used starting Phases 2-4)
    token_ttl_days: int = Field(default=90, ge=1)
    confirmation_ttl_seconds: int = Field(default=600, ge=30)
    sim_step_seconds: int = Field(default=30, ge=1)
    travel_speed_kmh: float = Field(default=20.0, gt=0)
    enforce_open_hours: bool = False

    @property
    def allowed_origins_list(self) -> list[str]:
        """Return explicit, trimmed CORS origins (never implicit wildcard)."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def allowed_hosts_list(self) -> list[str]:
        """Return explicit, trimmed allowed hostnames."""
        return [host.strip() for host in self.allowed_hosts.split(",") if host.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
