"""LLM provider abstraction, `GeminiProvider` (`google-genai==3.12.0`), and `FakeLLMProvider`.

Model compatibility note (verified against Google AI docs):
- `gemini-3.8-flash` explicitly rejects custom `temperature`, `top_p`, `top_k`,
  `frequency_penalty`, `presence_penalty`, `candidate_count`, and
  `thinking_level="MINIMAL"` with HTTP 400. None of those fields are sent.
"""

from __future__ import annotations

import asyncio
import email.utils
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal, Protocol

from google import genai
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from app.agent.mcp_client import ToolSpec
from app.config import Settings
from app.errors import AppError

DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_LLM_TIMEOUT_SECONDS = 30.0
DEFAULT_LLM_MAX_RETRIES = 1

# Unsupported sampling / thinking parameters that trigger HTTP 400 on gemini-3.8-flash.
UNSUPPORTED_GEMINI_38_PARAMS: frozenset[str] = frozenset(
    {
        "temperature",
        "top_p",
        "top_k",
        "frequency_penalty",
        "presence_penalty",
        "candidate_count",
        "thinking_level",
    }
)


@dataclass(frozen=True)
class ToolCall:
    """Normalized model-requested tool call."""

    id: str
    name: str
    arguments: dict[str, Any]
    thought_signature: bytes | None = None


@dataclass(frozen=True)
class ToolResultItem:
    """Normalized tool execution result matching one prior `ToolCall`."""

    call_id: str
    name: str
    response: dict[str, Any]


@dataclass(frozen=True)
class LLMMessage:
    """Provider-neutral conversation turn item."""

    role: Literal["user", "assistant", "tool"]
    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    tool_results: tuple[ToolResultItem, ...] = ()


@dataclass(frozen=True)
class LLMUsage:
    """Token usage summary returned by an LLM call."""

    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    thinking_tokens: int | None = None

    def __add__(self, other: LLMUsage) -> LLMUsage:
        if self.thinking_tokens is None and other.thinking_tokens is None:
            merged_thinking: int | None = None
        else:
            merged_thinking = (self.thinking_tokens or 0) + (other.thinking_tokens or 0)
        return LLMUsage(
            input_tokens=self.input_tokens + other.input_tokens,
            output_tokens=self.output_tokens + other.output_tokens,
            cached_tokens=self.cached_tokens + other.cached_tokens,
            total_tokens=self.total_tokens + other.total_tokens,
            thinking_tokens=merged_thinking,
        )


@dataclass(frozen=True)
class LLMRequest:
    """Provider-neutral generation request."""

    system_prompt: str
    messages: tuple[LLMMessage, ...]
    tools: tuple[ToolSpec, ...] = ()
    model: str = DEFAULT_GEMINI_MODEL
    timeout_seconds: float = DEFAULT_LLM_TIMEOUT_SECONDS


@dataclass(frozen=True)
class LLMResponse:
    """Provider-neutral generation output."""

    text: str = ""
    tool_calls: tuple[ToolCall, ...] = ()
    usage: LLMUsage = field(default_factory=LLMUsage)
    finish_reason: str = "STOP"


@dataclass(frozen=True)
class LLMStreamChunk:
    """Incremental chunk yielded by streaming LLM providers."""

    text_delta: str = ""
    response: LLMResponse | None = None


class ProviderError(AppError):
    """Safe, secret-free error raised by LLM provider adapters."""

    def __init__(
        self,
        *,
        code: str,
        message: str,
        status_code: int = 502,
        retryable: bool = False,
        http_status: int | None = None,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(code=code, message=message, status_code=status_code)
        self.retryable = retryable
        self.http_status = http_status
        self.retry_after_seconds = retry_after_seconds


class ProviderAuthError(ProviderError):
    """Authentication or permission error (non-retryable)."""

    def __init__(
        self,
        message: str = "LLM provider authentication failed.",
        *,
        http_status: int | None = None,
    ) -> None:
        super().__init__(
            code="LLM_AUTH_ERROR",
            message=message,
            status_code=502,
            retryable=False,
            http_status=http_status,
        )


class ProviderRateLimitError(ProviderError):
    """Provider HTTP 429 rate-limit error (retryable)."""

    def __init__(
        self,
        message: str = "LLM provider rate limit reached.",
        *,
        http_status: int | None = 429,
        retry_after_seconds: float | None = None,
    ) -> None:
        super().__init__(
            code="LLM_RATE_LIMITED",
            message=message,
            status_code=429,
            retryable=True,
            http_status=http_status,
            retry_after_seconds=retry_after_seconds,
        )


class ProviderTimeoutError(ProviderError):
    """Provider request timed out (retryable when no order was dispatched)."""

    def __init__(self, message: str = "LLM provider request timed out.") -> None:
        super().__init__(
            code="LLM_TIMEOUT",
            message=message,
            status_code=504,
            retryable=True,
            http_status=504,
        )


class ProviderResponseError(ProviderError):
    """Invalid, empty, or malformed model/tool response."""

    def __init__(
        self,
        message: str = "LLM provider returned an invalid response.",
        *,
        code: str = "LLM_INVALID_RESPONSE",
        retryable: bool = False,
        http_status: int | None = None,
    ) -> None:
        super().__init__(
            code=code,
            message=message,
            status_code=502,
            retryable=retryable,
            http_status=http_status,
        )


class LLMProvider(Protocol):
    """Protocol implemented by `GeminiProvider` and `FakeLLMProvider`."""

    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Generate assistant text and/or tool calls for a single loop step."""
        ...


class StreamingLLMProvider(Protocol):
    """Optional streaming extension implemented by `GeminiProvider` and `FakeLLMProvider`."""

    def generate_stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        """Yield incremental `text_delta` chunks followed by one terminal `response` chunk."""
        ...


def build_gemini_config(request: LLMRequest) -> genai_types.GenerateContentConfig:
    """Build a `gemini-3.8-flash`-compatible config without unsupported sampling params."""
    declarations = [
        genai_types.FunctionDeclaration(
            name=spec.name,
            description=spec.description,
            parameters_json_schema=spec.input_schema,
        )
        for spec in request.tools
    ]
    tools = [genai_types.Tool(function_declarations=declarations)] if declarations else None
    return genai_types.GenerateContentConfig(
        system_instruction=request.system_prompt,
        tools=tools,
    )


def _to_gemini_contents(messages: Sequence[LLMMessage]) -> list[genai_types.Content]:
    """Convert provider-neutral messages into Gemini Content turns with strict matching."""
    contents: list[genai_types.Content] = []
    for msg in messages:
        if msg.role == "user":
            contents.append(
                genai_types.Content(
                    role="user",
                    parts=[genai_types.Part.from_text(text=msg.text)],
                )
            )
        elif msg.role == "assistant":
            parts: list[genai_types.Part] = []
            if msg.tool_calls:
                # Avoid leading prose before tool calls to prevent MALFORMED_FUNCTION_CALL.
                for call in msg.tool_calls:
                    parts.append(
                        genai_types.Part(
                            function_call=genai_types.FunctionCall(
                                id=call.id,
                                name=call.name,
                                args=dict(call.arguments),
                            ),
                            thought_signature=call.thought_signature,
                        )
                    )
            elif msg.text:
                parts.append(genai_types.Part.from_text(text=msg.text))
            if parts:
                contents.append(genai_types.Content(role="model", parts=parts))
        elif msg.role == "tool":
            tool_parts = [
                genai_types.Part.from_function_response(
                    id=item.call_id,
                    name=item.name,
                    response=dict(item.response),
                )
                for item in msg.tool_results
            ]
            if tool_parts:
                contents.append(genai_types.Content(role="user", parts=tool_parts))
    return contents


def _parse_retry_after_seconds(response: Any) -> float | None:
    """Safely parse HTTP `Retry-After` (delta-seconds or HTTP-date); never logs headers."""
    if response is None:
        return None
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw_value: str | None = None
    try:
        items = headers.items()
    except Exception:
        return None
    for key, val in items:
        if str(key).lower() == "retry-after":
            raw_value = str(val).strip()
            break
    if not raw_value:
        return None
    try:
        parsed = float(raw_value)
        if not math.isfinite(parsed) or parsed < 0:
            return None
        return parsed
    except ValueError:
        pass
    try:
        dt = email.utils.parsedate_to_datetime(raw_value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        delta = (dt - datetime.now(UTC)).total_seconds()
        return max(0.0, delta)
    except Exception:
        return None


def _translate_gemini_error(exc: BaseException) -> ProviderError:
    """Map `google-genai` errors safely without exposing API keys or raw payloads."""
    if isinstance(exc, ProviderError):
        return exc
    if isinstance(exc, TimeoutError):
        return ProviderTimeoutError()
    if isinstance(exc, genai_errors.APIError):
        status = int(exc.code) if isinstance(exc.code, int) else None
        retry_after = _parse_retry_after_seconds(getattr(exc, "response", None))
        if status in (401, 403):
            return ProviderAuthError(
                "Gemini API rejected credentials or lacks model access.",
                http_status=status,
            )
        if status == 429:
            return ProviderRateLimitError(
                "Gemini API rate limit exceeded.",
                http_status=429,
                retry_after_seconds=retry_after,
            )
        if status is not None and status >= 500:
            return ProviderError(
                code="LLM_PROVIDER_ERROR",
                message="Gemini API is temporarily unavailable.",
                status_code=502,
                retryable=True,
                http_status=status,
                retry_after_seconds=retry_after,
            )
        return ProviderResponseError(
            f"Gemini API rejected the request (HTTP {status}).",
            code="LLM_BAD_REQUEST",
            retryable=False,
            http_status=status,
        )
    return ProviderError(
        code="LLM_PROVIDER_ERROR",
        message="Gemini provider request failed.",
        status_code=502,
        retryable=True,
    )


def _parse_gemini_response(response: genai_types.GenerateContentResponse) -> LLMResponse:
    """Extract normalized text, tool calls, usage, and finish reason safely."""
    candidates = getattr(response, "candidates", None) or []
    if not candidates:
        raise ProviderResponseError("Gemini returned no candidates.")

    candidate = candidates[0]
    raw_finish = getattr(candidate, "finish_reason", None)
    finish_reason = (
        str(raw_finish.name)
        if raw_finish is not None and hasattr(raw_finish, "name")
        else str(raw_finish or "STOP")
    )
    if finish_reason == "MALFORMED_FUNCTION_CALL":
        raise ProviderResponseError(
            "Model produced a malformed function call.",
            code="MALFORMED_FUNCTION_CALL",
            retryable=True,
        )

    content = getattr(candidate, "content", None)
    parts = getattr(content, "parts", None) or []

    text_chunks: list[str] = []
    tool_calls: list[ToolCall] = []
    for idx, part in enumerate(parts):
        if bool(getattr(part, "thought", False)):
            continue
        fc = getattr(part, "function_call", None)
        if fc is not None:
            name = getattr(fc, "name", None)
            if not isinstance(name, str) or not name.strip():
                raise ProviderResponseError(
                    "Model returned a function call with no name.",
                    code="MALFORMED_FUNCTION_CALL",
                    retryable=True,
                )
            raw_args = getattr(fc, "args", None)
            if raw_args is None:
                args_dict: dict[str, Any] = {}
            elif isinstance(raw_args, dict):
                args_dict = dict(raw_args)
            else:
                raise ProviderResponseError(
                    "Model returned non-object function call arguments.",
                    code="MALFORMED_FUNCTION_CALL",
                    retryable=True,
                )
            call_id = getattr(fc, "id", None) or f"call_{idx}_{name}"
            raw_sig = getattr(part, "thought_signature", None)
            thought_signature = raw_sig if isinstance(raw_sig, bytes) else None
            tool_calls.append(
                ToolCall(
                    id=str(call_id),
                    name=name.strip(),
                    arguments=args_dict,
                    thought_signature=thought_signature,
                )
            )
        else:
            part_text = getattr(part, "text", None)
            if isinstance(part_text, str) and part_text:
                text_chunks.append(part_text)

    text = "".join(text_chunks).strip()
    if not text and not tool_calls:
        raise ProviderResponseError("Gemini returned an empty response.")

    usage_meta = getattr(response, "usage_metadata", None)
    raw_thoughts = getattr(usage_meta, "thoughts_token_count", None)
    thinking_tokens = (
        int(raw_thoughts)
        if raw_thoughts is not None and not isinstance(raw_thoughts, bool)
        else None
    )
    usage = LLMUsage(
        input_tokens=int(getattr(usage_meta, "prompt_token_count", 0) or 0),
        output_tokens=int(getattr(usage_meta, "candidates_token_count", 0) or 0),
        cached_tokens=int(getattr(usage_meta, "cached_content_token_count", 0) or 0),
        total_tokens=int(getattr(usage_meta, "total_token_count", 0) or 0),
        thinking_tokens=thinking_tokens,
    )
    return LLMResponse(
        text=text,
        tool_calls=tuple(tool_calls),
        usage=usage,
        finish_reason=finish_reason,
    )


class GeminiProvider:
    """Google GenAI SDK (`google-genai==3.12.0`) provider defaulting to `gemini-3.8-flash`."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str = DEFAULT_GEMINI_MODEL,
        client: Any | None = None,
    ) -> None:
        cleaned_model = model.strip()
        if not cleaned_model:
            raise ValueError("Gemini model identifier must not be empty.")
        if client is None and not api_key.strip():
            raise ProviderAuthError("LLM_API_KEY is not configured for GeminiProvider.")
        self._model = cleaned_model
        self._client: Any = client if client is not None else genai.Client(api_key=api_key.strip())

    @property
    def model(self) -> str:
        return self._model

    async def generate(self, request: LLMRequest) -> LLMResponse:
        """Invoke `aio.models.generate_content` with strict schema and error translation."""
        target_model = request.model.strip() or self._model
        config = build_gemini_config(request)
        contents = _to_gemini_contents(request.messages)
        try:
            response = await asyncio.wait_for(
                self._client.aio.models.generate_content(
                    model=target_model,
                    contents=contents,
                    config=config,
                ),
                timeout=request.timeout_seconds,
            )
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                raise
            raise _translate_gemini_error(exc) from None
        return _parse_gemini_response(response)

    async def generate_stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        """Stream incremental text chunks from `aio.models.generate_content_stream`."""
        target_model = request.model.strip() or self._model
        config = build_gemini_config(request)
        contents = _to_gemini_contents(request.messages)
        loop = asyncio.get_running_loop()
        deadline = loop.time() + request.timeout_seconds

        def _remaining() -> float:
            rem = deadline - loop.time()
            if rem <= 0:
                raise TimeoutError("Gemini streaming request timed out.")
            return rem

        try:
            stream = await asyncio.wait_for(
                self._client.aio.models.generate_content_stream(
                    model=target_model,
                    contents=contents,
                    config=config,
                ),
                timeout=_remaining(),
            )
        except BaseException as exc:
            if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                raise
            raise _translate_gemini_error(exc) from None

        text_chunks: list[str] = []
        tool_calls: list[ToolCall] = []
        usage = LLMUsage()
        finish_reason = "STOP"
        saw_candidate = False
        fc_index = 0
        iterator = stream.__aiter__()

        while True:
            try:
                chunk = await asyncio.wait_for(iterator.__anext__(), timeout=_remaining())
            except StopAsyncIteration:
                break
            except BaseException as exc:
                if isinstance(exc, (KeyboardInterrupt, SystemExit, asyncio.CancelledError)):
                    raise
                raise _translate_gemini_error(exc) from None

            usage_meta = getattr(chunk, "usage_metadata", None)
            if usage_meta is not None:
                raw_thoughts = getattr(usage_meta, "thoughts_token_count", None)
                thinking_tokens = (
                    int(raw_thoughts)
                    if raw_thoughts is not None and not isinstance(raw_thoughts, bool)
                    else None
                )
                usage = LLMUsage(
                    input_tokens=int(getattr(usage_meta, "prompt_token_count", 0) or 0),
                    output_tokens=int(getattr(usage_meta, "candidates_token_count", 0) or 0),
                    cached_tokens=int(getattr(usage_meta, "cached_content_token_count", 0) or 0),
                    total_tokens=int(getattr(usage_meta, "total_token_count", 0) or 0),
                    thinking_tokens=thinking_tokens,
                )

            candidates = getattr(chunk, "candidates", None) or []
            if not candidates:
                continue
            saw_candidate = True
            candidate = candidates[0]
            raw_finish = getattr(candidate, "finish_reason", None)
            if raw_finish is not None:
                finish_reason = (
                    str(raw_finish.name) if hasattr(raw_finish, "name") else str(raw_finish)
                )
                if finish_reason == "MALFORMED_FUNCTION_CALL":
                    raise ProviderResponseError(
                        "Model produced a malformed function call.",
                        code="MALFORMED_FUNCTION_CALL",
                        retryable=True,
                    )

            content = getattr(candidate, "content", None)
            parts = getattr(content, "parts", None) or []
            for part in parts:
                if bool(getattr(part, "thought", False)):
                    continue
                fc = getattr(part, "function_call", None)
                if fc is not None:
                    name = getattr(fc, "name", None)
                    if not isinstance(name, str) or not name.strip():
                        raise ProviderResponseError(
                            "Model returned a function call with no name.",
                            code="MALFORMED_FUNCTION_CALL",
                            retryable=True,
                        )
                    raw_args = getattr(fc, "args", None)
                    if raw_args is None:
                        args_dict: dict[str, Any] = {}
                    elif isinstance(raw_args, dict):
                        args_dict = dict(raw_args)
                    else:
                        raise ProviderResponseError(
                            "Model returned non-object function call arguments.",
                            code="MALFORMED_FUNCTION_CALL",
                            retryable=True,
                        )
                    call_id = getattr(fc, "id", None) or f"call_{fc_index}_{name}"
                    fc_index += 1
                    raw_sig = getattr(part, "thought_signature", None)
                    thought_signature = raw_sig if isinstance(raw_sig, bytes) else None
                    tool_calls.append(
                        ToolCall(
                            id=str(call_id),
                            name=name.strip(),
                            arguments=args_dict,
                            thought_signature=thought_signature,
                        )
                    )
                else:
                    part_text = getattr(part, "text", None)
                    if isinstance(part_text, str) and part_text:
                        text_chunks.append(part_text)
                        yield LLMStreamChunk(text_delta=part_text)

        if not saw_candidate:
            raise ProviderResponseError("Gemini returned no candidates.")

        final_text = "".join(text_chunks).strip()
        if not final_text and not tool_calls:
            raise ProviderResponseError("Gemini returned an empty response.")

        yield LLMStreamChunk(
            response=LLMResponse(
                text=final_text,
                tool_calls=tuple(tool_calls),
                usage=usage,
                finish_reason=finish_reason,
            )
        )


FakeResponder = Callable[[LLMRequest], LLMResponse | BaseException]


class FakeLLMProvider:
    """Deterministic scripted LLM provider for offline unit and integration tests."""

    def __init__(
        self,
        script: Sequence[LLMResponse | BaseException] | None = None,
        *,
        responder: FakeResponder | None = None,
        stream_chunk_size: int | None = None,
        stream_delay_seconds: float = 0.0,
    ) -> None:
        self._queue: list[LLMResponse | BaseException] = list(script or [])
        self._responder = responder
        self._stream_chunk_size = stream_chunk_size
        self._stream_delay_seconds = max(0.0, stream_delay_seconds)
        self.requests: list[LLMRequest] = []

    async def generate(self, request: LLMRequest) -> LLMResponse:
        self.requests.append(request)
        if self._responder is not None:
            outcome = self._responder(request)
        elif self._queue:
            outcome = self._queue.pop(0)
        else:
            raise ProviderResponseError("FakeLLMProvider script exhausted.")
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    async def generate_stream(self, request: LLMRequest) -> AsyncIterator[LLMStreamChunk]:
        response = await self.generate(request)
        if response.text:
            chunk_size = self._stream_chunk_size
            if chunk_size is not None and chunk_size > 0:
                for idx in range(0, len(response.text), chunk_size):
                    if idx > 0 and self._stream_delay_seconds > 0:
                        await asyncio.sleep(self._stream_delay_seconds)
                    yield LLMStreamChunk(text_delta=response.text[idx : idx + chunk_size])
            else:
                yield LLMStreamChunk(text_delta=response.text)
        yield LLMStreamChunk(response=response)


StreamTextCallback = Callable[[str], Awaitable[None]]


async def generate_with_retry(
    provider: LLMProvider,
    request: LLMRequest,
    *,
    max_retries: int = DEFAULT_LLM_MAX_RETRIES,
    allow_retry: bool = True,
    backoff_seconds: float = 0.05,
) -> LLMResponse:
    """Run one provider call with at most `max_retries` retry for retryable errors."""
    attempts_allowed = 1 + (max(0, max_retries) if allow_retry else 0)
    last_error: ProviderError | None = None
    for attempt in range(attempts_allowed):
        try:
            return await provider.generate(request)
        except ProviderError as exc:
            last_error = exc
            if not exc.retryable or attempt + 1 >= attempts_allowed:
                raise
            if backoff_seconds > 0:
                await asyncio.sleep(backoff_seconds)
    assert last_error is not None
    raise last_error


async def generate_stream_with_retry(
    provider: LLMProvider,
    request: LLMRequest,
    *,
    on_text_delta: StreamTextCallback | None = None,
    max_retries: int = DEFAULT_LLM_MAX_RETRIES,
    allow_retry: bool = True,
    backoff_seconds: float = 0.05,
) -> tuple[LLMResponse, bool]:
    """Stream one provider call, retrying only before any text chunk has been emitted.

    Falls back cleanly to `generate_with_retry` when `provider` does not implement
    `generate_stream`. Returns `(response, streamed_any_text)`.
    """
    stream_fn = getattr(provider, "generate_stream", None)
    if not callable(stream_fn):
        return (
            await generate_with_retry(
                provider,
                request,
                max_retries=max_retries,
                allow_retry=allow_retry,
                backoff_seconds=backoff_seconds,
            ),
            False,
        )

    attempts_allowed = 1 + (max(0, max_retries) if allow_retry else 0)
    last_error: ProviderError | None = None
    for attempt in range(attempts_allowed):
        emitted_any_text = False
        final_response: LLMResponse | None = None
        try:
            async for chunk in stream_fn(request):
                if chunk.text_delta:
                    emitted_any_text = True
                    if on_text_delta is not None:
                        await on_text_delta(chunk.text_delta)
                if chunk.response is not None:
                    final_response = chunk.response
            if final_response is None:
                raise ProviderResponseError(
                    "LLM stream ended without a final response.",
                    retryable=not emitted_any_text,
                )
            return final_response, emitted_any_text
        except ProviderError as exc:
            last_error = exc
            if not exc.retryable or emitted_any_text or attempt + 1 >= attempts_allowed:
                raise
            if backoff_seconds > 0:
                await asyncio.sleep(backoff_seconds)
    assert last_error is not None
    raise last_error


def build_llm_provider(settings: Settings) -> LLMProvider:
    """Construct the configured production `LLMProvider` without silently swapping models."""
    provider_name = settings.llm_provider.strip().lower()
    if provider_name == "gemini":
        return GeminiProvider(
            api_key=settings.llm_api_key,
            model=settings.llm_model,
        )
    raise ValueError(f"Unsupported LLM_PROVIDER: {settings.llm_provider!r}.")
