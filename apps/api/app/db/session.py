"""Asynchronous SQLAlchemy engine and session management for PostgreSQL (local & Neon TLS)."""

from collections.abc import AsyncIterator
from functools import lru_cache
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import get_settings

SUPPORTED_POSTGRES_SCHEMES: frozenset[str] = frozenset(
    {"postgres", "postgresql", "postgresql+asyncpg"}
)

_SSLMODE_TO_ASYNCPG: dict[str, str] = {
    "require": "require",
    "verify-ca": "verify-ca",
    "verify-full": "verify-full",
    "prefer": "prefer",
    "disable": "disable",
}


def is_postgres_url(database_url: str) -> bool:
    """Return True when database_url uses a supported PostgreSQL scheme."""
    if not database_url:
        return False
    return urlsplit(database_url).scheme.lower() in SUPPORTED_POSTGRES_SCHEMES


def _require_postgres_url(database_url: str) -> str:
    """Validate and normalize PostgreSQL connection URLs for asyncpg (including Neon TLS).

    Strictly rejects empty strings and non-PostgreSQL schemes (never falls back to SQLite).
    Converts libpq query params (`sslmode`, `channel_binding`) to asyncpg-compatible params.
    """
    if not database_url:
        raise RuntimeError(
            "DATABASE_URL is not configured. Copy .env.example to .env and set your "
            "PostgreSQL connection string."
        )

    parts = urlsplit(database_url)
    scheme = parts.scheme.lower()
    if scheme in SUPPORTED_POSTGRES_SCHEMES:
        async_scheme = "postgresql+asyncpg"
    else:
        raise ValueError("DATABASE_URL must use a supported PostgreSQL scheme.")

    query_pairs = parse_qsl(parts.query, keep_blank_values=True)
    normalized_params: list[tuple[str, str]] = []
    has_ssl = any(k.lower() == "ssl" for k, _ in query_pairs)
    for key, value in query_pairs:
        low_key = key.lower()
        if low_key == "channel_binding":
            # Unsupported by asyncpg; Neon TLS works via ssl=require without it.
            continue
        if low_key == "sslmode":
            if not has_ssl:
                mapped = _SSLMODE_TO_ASYNCPG.get(value.lower(), "require")
                normalized_params.append(("ssl", mapped))
                has_ssl = True
            continue
        normalized_params.append((key, value))

    rebuilt_query = urlencode(normalized_params)
    return urlunsplit((async_scheme, parts.netloc, parts.path, rebuilt_query, parts.fragment))


def _build_connect_args(normalized_url: str) -> dict[str, int]:
    """Disable asyncpg statement caching on PgBouncer transaction poolers (e.g. Neon -pooler)."""
    hostname = (urlsplit(normalized_url).hostname or "").lower()
    if "-pooler." in hostname:
        return {"statement_cache_size": 0, "prepared_statement_cache_size": 0}
    return {}


def create_engine_from_url(database_url: str | None = None) -> AsyncEngine:
    """Create a fresh async SQLAlchemy engine for PostgreSQL."""
    url = _require_postgres_url(
        database_url if database_url is not None else get_settings().database_url
    )
    connect_args = _build_connect_args(url)
    return create_async_engine(url, pool_pre_ping=True, future=True, connect_args=connect_args)


@lru_cache(maxsize=1)
def get_default_engine() -> AsyncEngine:
    """Return the shared async engine bound to the configured DATABASE_URL."""
    return create_engine_from_url()


@lru_cache(maxsize=1)
def get_default_session_factory() -> async_sessionmaker[AsyncSession]:
    """Return the shared async session factory bound to the default engine."""
    return async_sessionmaker(get_default_engine(), expire_on_commit=False, class_=AsyncSession)


def create_session_factory(
    database_url: str | None = None,
) -> async_sessionmaker[AsyncSession]:
    """Create a dedicated async session factory (used by CLI scripts and tests)."""
    engine = create_engine_from_url(database_url)
    return async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


async def get_db_session() -> AsyncIterator[AsyncSession]:
    """Yield an async database session from the shared pool."""
    async with get_default_session_factory()() as session:
        yield session
