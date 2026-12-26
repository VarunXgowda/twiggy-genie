"""FastAPI application entry point mounting REST API, simulator lifespan, and /mcp server."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.auth import router as auth_router
from app.api.cart import router as cart_router
from app.api.catalog import router as catalog_router
from app.api.chat import router as chat_router
from app.api.eval import router as eval_router
from app.api.orders import router as orders_router
from app.api.profile import router as profile_router
from app.config import Settings, get_settings
from app.db.session import (
    _require_postgres_url,
    create_session_factory,
    get_db_session,
    get_default_session_factory,
    is_postgres_url,
)
from app.errors import register_exception_handlers
from app.logging_config import RequestLoggingMiddleware, configure_json_logging
from app.mcp.server import build_mcp_server
from app.simulator import run_simulator_loop


class HealthResponse(BaseModel):
    """Health check response schema."""

    status: Literal["ok"]
    service: str
    version: str
    environment: str


def create_app(
    settings: Settings | None = None,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application and mounted /mcp Streamable HTTP server."""
    cfg = settings or get_settings()
    if cfg.app_env != "test":
        configure_json_logging(cfg.log_level)
    has_pg = session_factory is not None or is_postgres_url(cfg.database_url)
    if cfg.app_env == "production" and not has_pg:
        # Fail fast in production rather than silently booting without /mcp or the simulator.
        _require_postgres_url(cfg.database_url)
    elif session_factory is None and cfg.database_url and not has_pg:
        _require_postgres_url(cfg.database_url)

    active_sf: async_sessionmaker[AsyncSession] | None = session_factory
    if active_sf is None and has_pg:
        active_sf = (
            get_default_session_factory()
            if settings is None
            else create_session_factory(cfg.database_url)
        )

    mcp_server, mcp_sub_app = (
        build_mcp_server(cfg, active_sf) if active_sf is not None else (None, None)
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        stop_event = asyncio.Event()
        sim_task: asyncio.Task[None] | None = None
        if cfg.app_env != "test" and active_sf is not None:
            sim_task = asyncio.create_task(
                run_simulator_loop(
                    active_sf,
                    sim_step_seconds=cfg.sim_step_seconds,
                    stop_event=stop_event,
                )
            )
        try:
            if mcp_server is not None:
                async with mcp_server.session_manager.run():
                    yield
            else:
                yield
        finally:
            stop_event.set()
            if sim_task is not None:
                sim_task.cancel()
                with suppress(asyncio.CancelledError):
                    await sim_task

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        docs_url="/docs",
        redoc_url="/redoc",
        lifespan=lifespan,
    )

    register_exception_handlers(application)

    application.add_middleware(RequestLoggingMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.allowed_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @application.get("/health", response_model=HealthResponse, tags=["health"])
    async def health_check() -> HealthResponse:
        """Liveness endpoint returning service health status."""
        return HealthResponse(
            status="ok",
            service="twiggy-genie-api",
            version=cfg.app_version,
            environment=cfg.app_env,
        )

    application.include_router(auth_router)
    application.include_router(profile_router)
    application.include_router(eval_router)
    application.include_router(catalog_router)
    application.include_router(cart_router)
    application.include_router(orders_router)
    application.include_router(chat_router)

    if session_factory is not None:

        async def _override_db() -> AsyncIterator[AsyncSession]:
            async with session_factory() as session:
                yield session

        application.dependency_overrides[get_db_session] = _override_db

    # Mount LAST so REST routes match first and /mcp serves directly (no 307 redirect, no /mcp/mcp).
    if mcp_sub_app is not None:
        application.mount("/", mcp_sub_app)

    return application


app = create_app()
