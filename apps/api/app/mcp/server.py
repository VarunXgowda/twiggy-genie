"""MCPServer factory and Streamable HTTP Starlette sub-app builder."""

from __future__ import annotations

from mcp.server.auth.settings import AuthSettings
from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.applications import Starlette

from app.config import Settings
from app.mcp.tools import register_tools
from app.mcp.verifier import TwiggyTokenVerifier


def _build_allowed_hosts(settings: Settings) -> list[str]:
    """Build DNS-rebinding host allow-list matching exact hosts and host:port pairs."""
    hosts: list[str] = []
    for raw in settings.allowed_hosts_list:
        host = raw.strip().lower().removeprefix("https://").removeprefix("http://").rstrip("/")
        if not host:
            continue
        if host not in hosts:
            hosts.append(host)
        if ":" not in host:
            wildcard_port = f"{host}:*"
            if wildcard_port not in hosts:
                hosts.append(wildcard_port)
    # Allow httpx ASGITransport default test hostname only in test env.
    if settings.app_env == "test" and "testserver" not in hosts:
        hosts.append("testserver")
    return hosts


def build_mcp_server(
    settings: Settings,
    session_factory: async_sessionmaker[AsyncSession],
) -> tuple[MCPServer, Starlette]:
    """Construct an authenticated stateless Streamable HTTP MCPServer mounted at /mcp."""
    base_url = settings.public_base_url.rstrip("/")
    verifier = TwiggyTokenVerifier(session_factory)

    server = MCPServer(
        name="Twiggy Genie",
        instructions=(
            "Twiggy Genie commerce tools. Always pass the user's stated limits (budget, ETA, "
            "spice, allergens). Show preview_order results to the user and wait for explicit "
            "agreement before calling place_order."
        ),
        version=settings.app_version,
        token_verifier=verifier,
        auth=AuthSettings(
            issuer_url=base_url,
            resource_server_url=f"{base_url}/mcp",
            validate_token_resource=False,
        ),
    )
    register_tools(server, session_factory)

    transport_security = TransportSecuritySettings(
        enable_dns_rebinding_protection=True,
        allowed_hosts=_build_allowed_hosts(settings),
        allowed_origins=settings.allowed_origins_list,
    )
    sub_app = server.streamable_http_app(
        streamable_http_path="/mcp",
        stateless_http=True,
        transport_security=transport_security,
    )
    return server, sub_app
