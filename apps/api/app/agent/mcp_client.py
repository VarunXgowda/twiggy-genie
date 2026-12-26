"""Reusable Streamable HTTP MCP client adapter for `mcp==2.4.1` and `httpx2==2.18.2`.

Discovers tool schemas dynamically via `tools/list` and invokes tools via `tools/call`
using a per-user bearer token supplied transiently at construction time.
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from types import TracebackType
from typing import Any, Protocol, Self
from urllib.parse import urlsplit

import httpx2
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import ConnectionClosedError, MCPError, RequestTimeoutError
from mcp.types import CallToolResult, TextContent

from app.errors import AppError

logger = logging.getLogger("twiggy.mcp_client")

DEFAULT_CONNECT_TIMEOUT_SECONDS = 15.0
DEFAULT_READ_TIMEOUT_SECONDS = 75.0
DEFAULT_WRITE_TIMEOUT_SECONDS = 15.0
DEFAULT_POOL_TIMEOUT_SECONDS = 15.0


@dataclass(frozen=True)
class ToolSpec:
    """Tool metadata discovered dynamically from MCP `tools/list`."""

    name: str
    description: str
    input_schema: dict[str, Any]
    read_only: bool = False
    destructive: bool = False


@dataclass(frozen=True)
class McpToolOutput:
    """Normalized MCP `tools/call` result preserving text and structured content."""

    name: str
    is_error: bool
    text: str
    structured_content: dict[str, Any] | None = None
    data: dict[str, Any] = field(default_factory=dict)
    error_code: str | None = None


class McpClientError(AppError):
    """Base error raised for MCP transport, auth, or timeout failures."""


class McpAuthError(McpClientError):
    """Raised when the MCP endpoint rejects the bearer token (HTTP 401)."""

    def __init__(self, message: str = "MCP authentication failed.") -> None:
        super().__init__(code="UNAUTHENTICATED", message=message, status_code=401)


class McpTimeoutError(McpClientError):
    """Raised when connecting to or calling the MCP server times out."""

    def __init__(self, message: str = "MCP request timed out.") -> None:
        super().__init__(code="MCP_TIMEOUT", message=message, status_code=504)


class McpTransportError(McpClientError):
    """Raised on non-auth MCP transport or protocol errors."""

    def __init__(self, message: str = "MCP transport request failed.") -> None:
        super().__init__(code="MCP_TRANSPORT_ERROR", message=message, status_code=502)


class CommerceClient(Protocol):
    """Protocol implemented by `McpCommerceClient` and test fakes."""

    async def list_tools(self) -> list[ToolSpec]:
        """Discover available tool definitions dynamically."""
        ...

    async def call_tool(self, name: str, arguments: dict[str, Any] | None = None) -> McpToolOutput:
        """Invoke a tool by name and return normalized text + structured output."""
        ...


def _iter_leaf_exceptions(exc: BaseException) -> list[BaseException]:
    """Flatten Python 3.11+ `BaseExceptionGroup` trees emitted by anyio task groups."""
    if isinstance(exc, BaseExceptionGroup):
        leaves: list[BaseException] = []
        for sub in exc.exceptions:
            leaves.extend(_iter_leaf_exceptions(sub))
        return leaves
    return [exc]


def _safe_endpoint_meta(url: str) -> tuple[str, str]:
    """Return `(host, path)` only — never query params, userinfo, headers, or tokens."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    if parts.port is not None:
        host = f"{host}:{parts.port}"
    return host, parts.path or "/"


def _describe_error_types(exc: BaseException) -> list[str]:
    """Return deduplicated leaf exception class names without raw messages or secrets."""
    seen: list[str] = []
    for leaf in _iter_leaf_exceptions(exc):
        name = f"{type(leaf).__module__}.{type(leaf).__name__}"
        if name not in seen:
            seen.append(name)
    return seen


def _log_mcp_failure(
    *,
    operation: str,
    endpoint_url: str,
    exc: BaseException,
    http_status: int | None,
) -> None:
    """Emit structured, secret-free diagnostic warning for MCP client failures."""
    host, path = _safe_endpoint_meta(endpoint_url)
    logger.warning(
        "mcp_client_error",
        extra={
            "operation": operation,
            "endpoint_host": host,
            "endpoint_path": path,
            "http_status": http_status,
            "error_types": _describe_error_types(exc),
        },
    )


def _translate_error(exc: BaseException, *, last_http_status: int | None = None) -> McpClientError:
    """Map `mcp==2.4.1` / `httpx2` exceptions to safe errors without leaking secrets."""
    if last_http_status == 401:
        return McpAuthError("MCP server rejected the bearer token (HTTP 401).")
    for leaf in _iter_leaf_exceptions(exc):
        if isinstance(leaf, McpClientError):
            return leaf
        if isinstance(leaf, httpx2.HTTPStatusError):
            if leaf.response.status_code == 401:
                return McpAuthError("MCP server rejected the bearer token (HTTP 401).")
            return McpTransportError(
                f"MCP server returned unexpected HTTP status {leaf.response.status_code}."
            )
        if isinstance(leaf, (httpx2.TimeoutException, TimeoutError, RequestTimeoutError)):
            return McpTimeoutError("MCP server request timed out.")
        if isinstance(leaf, MCPError):
            msg = str(leaf).lower()
            if "401" in msg or "unauthorized" in msg or "invalid_token" in msg:
                return McpAuthError("MCP server rejected the bearer token.")
            if last_http_status is not None and last_http_status >= 400:
                return McpTransportError(f"MCP server returned HTTP {last_http_status}.")
            return McpTransportError("MCP protocol request failed.")
        if isinstance(leaf, (httpx2.RequestError, ConnectionClosedError)):
            return McpTransportError("Could not reach the MCP server.")
    if last_http_status is not None and last_http_status >= 400:
        return McpTransportError(f"MCP server returned HTTP {last_http_status}.")
    return McpTransportError("MCP client operation failed.")


def _extract_json_from_text(text: str) -> dict[str, Any] | None:
    """Best-effort parse of JSON payload stored directly or on the second line of text."""
    stripped = text.strip()
    if not stripped:
        return None
    candidates = [stripped]
    if "\n" in stripped:
        candidates.append(stripped.split("\n", 1)[1].strip())
    for candidate in candidates:
        if not candidate.startswith("{"):
            continue
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def normalize_call_tool_result(name: str, result: CallToolResult) -> McpToolOutput:
    """Preserve both text and structured content from an `mcp==2.4.1` CallToolResult."""
    text_parts = [block.text for block in result.content if isinstance(block, TextContent)]
    text = "\n".join(text_parts)
    structured = (
        dict(result.structured_content) if isinstance(result.structured_content, dict) else None
    )
    data = structured if structured is not None else (_extract_json_from_text(text) or {})
    error_code = str(data["code"]) if result.is_error and "code" in data else None
    return McpToolOutput(
        name=name,
        is_error=bool(result.is_error),
        text=text,
        structured_content=structured,
        data=data,
        error_code=error_code,
    )


def build_timeout(
    *,
    connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
    read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS,
    write_timeout: float = DEFAULT_WRITE_TIMEOUT_SECONDS,
    pool_timeout: float = DEFAULT_POOL_TIMEOUT_SECONDS,
) -> httpx2.Timeout:
    """Build explicit `httpx2.Timeout` suited for Render cold starts and streaming calls."""
    return httpx2.Timeout(
        connect=connect_timeout,
        read=read_timeout,
        write=write_timeout,
        pool=pool_timeout,
    )


class McpCommerceClient:
    """Async context-managed Streamable HTTP client for the Twiggy Genie `/mcp` server.

    Never stores, logs, or formats the raw bearer token into exceptions.
    """

    def __init__(
        self,
        endpoint_url: str,
        bearer_token: str,
        *,
        connect_timeout: float = DEFAULT_CONNECT_TIMEOUT_SECONDS,
        read_timeout: float = DEFAULT_READ_TIMEOUT_SECONDS,
        write_timeout: float = DEFAULT_WRITE_TIMEOUT_SECONDS,
        pool_timeout: float = DEFAULT_POOL_TIMEOUT_SECONDS,
        terminate_on_close: bool = False,
        http_client: httpx2.AsyncClient | None = None,
    ) -> None:
        cleaned_url = endpoint_url.strip()
        if not cleaned_url:
            raise ValueError("MCP endpoint_url must not be empty.")
        raw_token = bearer_token.strip()
        if raw_token.lower().startswith("bearer "):
            raw_token = raw_token[7:].strip()
        if not raw_token:
            raise McpAuthError("Missing bearer token for MCP client.")

        self._endpoint_url = cleaned_url
        self._bearer_token = raw_token
        self._timeout = build_timeout(
            connect_timeout=connect_timeout,
            read_timeout=read_timeout,
            write_timeout=write_timeout,
            pool_timeout=pool_timeout,
        )
        self._read_timeout = read_timeout
        self._terminate_on_close = terminate_on_close
        self._injected_http_client = http_client
        self._http_client: httpx2.AsyncClient | None = None
        self._owns_http_client = False
        self._last_http_status: int | None = None
        self._session: ClientSession | None = None
        self._exit_stack: AsyncExitStack | None = None

    async def _record_response_status(self, response: httpx2.Response) -> None:
        # mcp==2.4.1 collapses HTTP 401 into generic MCPError; track status via event hook.
        if response.status_code >= 400:
            self._last_http_status = response.status_code

    @property
    def is_connected(self) -> bool:
        """Return True while the MCP session is active."""
        return self._session is not None

    @property
    def http_client_closed(self) -> bool:
        """Return True if the managed HTTP client has been closed or not created."""
        return self._http_client is None or self._http_client.is_closed

    async def __aenter__(self) -> Self:
        await self.connect()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        await self.close()

    async def connect(self) -> None:
        """Open HTTP + Streamable HTTP transport and run MCP `initialize`."""
        if self._session is not None:
            return

        stack = AsyncExitStack()
        self._exit_stack = stack
        self._last_http_status = None
        current_task = asyncio.current_task()
        cancelling_before = current_task.cancelling() if current_task is not None else 0
        try:
            headers = {"Authorization": f"Bearer {self._bearer_token}"}
            if self._injected_http_client is not None:
                client = self._injected_http_client
                self._owns_http_client = False
            else:
                client = httpx2.AsyncClient(
                    headers=headers,
                    timeout=self._timeout,
                    event_hooks={"response": [self._record_response_status]},
                )
                self._owns_http_client = True
                await stack.enter_async_context(client)
            self._http_client = client

            read_stream, write_stream = await stack.enter_async_context(
                streamable_http_client(
                    self._endpoint_url,
                    http_client=client,
                    terminate_on_close=self._terminate_on_close,
                )
            )
            session = await stack.enter_async_context(
                ClientSession(
                    read_stream,
                    write_stream,
                    read_timeout_seconds=self._read_timeout,
                )
            )
            await session.initialize()
            self._session = session
        except BaseException as exc:
            status = self._last_http_status
            close_exc = await self._close_returning_error()
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                raise
            # Distinguish genuine caller cancellation (`task.cancel()`) from internal
            # anyio TaskGroup cancellation triggered by a background transport error
            # (e.g., httpx2.ConnectError) surfacing during `stack.aclose()`.
            # After `stack.aclose()` exits the inner cancel scopes, `cancelling()`
            # drops back to `cancelling_before` for internal TaskGroup cancellations
            # but remains elevated for an external caller cancellation.
            externally_cancelled = (
                isinstance(exc, asyncio.CancelledError)
                and current_task is not None
                and current_task.cancelling() > cancelling_before
            )
            only_cancelled_close = close_exc is None or all(
                isinstance(leaf, asyncio.CancelledError)
                for leaf in _iter_leaf_exceptions(close_exc)
            )
            if isinstance(exc, asyncio.CancelledError) and (
                externally_cancelled or only_cancelled_close
            ):
                raise
            effective_exc = (
                close_exc
                if isinstance(exc, asyncio.CancelledError) and close_exc is not None
                else exc
            )
            _log_mcp_failure(
                operation="connect",
                endpoint_url=self._endpoint_url,
                exc=effective_exc,
                http_status=status,
            )
            raise _translate_error(effective_exc, last_http_status=status) from None

    async def _close_returning_error(self) -> BaseException | None:
        """Close MCP session, transport streams, and owned HTTP client, returning any error."""
        stack = self._exit_stack
        self._session = None
        self._exit_stack = None
        close_error: BaseException | None = None
        if stack is not None:
            try:
                await stack.aclose()
            except BaseException as exc:
                if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                    raise
                close_error = exc
        if (
            self._owns_http_client
            and self._http_client is not None
            and not self._http_client.is_closed
        ):
            await self._http_client.aclose()
        return close_error

    async def close(self, *, suppress_errors: bool = False) -> None:
        """Close MCP session, transport streams, and owned HTTP client safely."""
        close_error = await self._close_returning_error()
        if close_error is not None and not suppress_errors:
            _log_mcp_failure(
                operation="close",
                endpoint_url=self._endpoint_url,
                exc=close_error,
                http_status=self._last_http_status,
            )
            raise _translate_error(close_error, last_http_status=self._last_http_status) from None

    def _require_session(self) -> ClientSession:
        if self._session is None:
            raise McpTransportError("MCP client is not connected.")
        return self._session

    async def list_tools(self) -> list[ToolSpec]:
        """Discover tools and schemas dynamically via MCP `tools/list`."""
        session = self._require_session()
        self._last_http_status = None
        try:
            result = await session.list_tools()
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                raise
            _log_mcp_failure(
                operation="list_tools",
                endpoint_url=self._endpoint_url,
                exc=exc,
                http_status=self._last_http_status,
            )
            raise _translate_error(exc, last_http_status=self._last_http_status) from None

        specs: list[ToolSpec] = []
        for tool in result.tools:
            annotations = tool.annotations
            specs.append(
                ToolSpec(
                    name=tool.name,
                    description=tool.description or "",
                    input_schema=dict(tool.input_schema),
                    read_only=bool(annotations.read_only_hint) if annotations else False,
                    destructive=bool(annotations.destructive_hint) if annotations else False,
                )
            )
        return specs

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
    ) -> McpToolOutput:
        """Invoke an MCP tool via `tools/call`, preserving text and structured output."""
        session = self._require_session()
        self._last_http_status = None
        try:
            result = await session.call_tool(
                name,
                arguments or {},
                read_timeout_seconds=self._read_timeout,
            )
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                raise
            _log_mcp_failure(
                operation="call_tool",
                endpoint_url=self._endpoint_url,
                exc=exc,
                http_status=self._last_http_status,
            )
            raise _translate_error(exc, last_http_status=self._last_http_status) from None

        if not isinstance(result, CallToolResult):
            raise McpTransportError("MCP tool returned an unsupported response type.")
        return normalize_call_tool_result(name, result)
