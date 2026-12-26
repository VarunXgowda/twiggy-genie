"""Unit tests for Step 4 LLM provider abstraction, `GeminiProvider`, and `FakeLLMProvider`."""

from __future__ import annotations

import asyncio
import os
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors as genai_errors
from google.genai import types as genai_types

from app.agent.llm import (
    DEFAULT_GEMINI_MODEL,
    UNSUPPORTED_GEMINI_38_PARAMS,
    FakeLLMProvider,
    GeminiProvider,
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMStreamChunk,
    LLMUsage,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ProviderTimeoutError,
    ToolCall,
    ToolResultItem,
    build_gemini_config,
    build_llm_provider,
    generate_stream_with_retry,
    generate_with_retry,
)
from app.agent.mcp_client import ToolSpec
from app.config import Settings


class _FakeGeminiModels:
    def __init__(self, outcome: Any) -> None:
        self._outcome = outcome
        self.calls: list[dict[str, Any]] = []

    async def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self._outcome, BaseException):
            raise self._outcome
        if callable(self._outcome):
            return await self._outcome(**kwargs)
        return self._outcome

    async def generate_content_stream(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)
        if isinstance(self._outcome, BaseException):
            raise self._outcome
        if callable(self._outcome):
            return await self._outcome(**kwargs)
        chunks = self._outcome if isinstance(self._outcome, list) else [self._outcome]

        async def _iter() -> Any:
            for item in chunks:
                if isinstance(item, BaseException):
                    raise item
                yield item

        return _iter()


class _FakeGeminiClient:
    def __init__(self, outcome: Any) -> None:
        self.models = _FakeGeminiModels(outcome)
        self.aio = SimpleNamespace(models=self.models)


def _sample_tool() -> ToolSpec:
    return ToolSpec(
        name="search_restaurants",
        description="Find safe restaurants.",
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}},
            "required": [],
        },
        read_only=True,
    )


def _make_response(
    *,
    text: str | None = None,
    function_call: dict[str, Any] | None = None,
    thought_signature: bytes | None = None,
    finish_reason: str = "STOP",
    prompt_tokens: int = 12,
    output_tokens: int = 8,
) -> Any:
    parts: list[Any] = []
    if text is not None:
        parts.append(SimpleNamespace(text=text, function_call=None, thought_signature=None))
    if function_call is not None:
        parts.append(
            SimpleNamespace(
                text=None,
                function_call=SimpleNamespace(
                    id=function_call.get("id"),
                    name=function_call.get("name"),
                    args=function_call.get("args"),
                ),
                thought_signature=thought_signature,
            )
        )
    return SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason=SimpleNamespace(name=finish_reason),
                content=SimpleNamespace(parts=parts),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=prompt_tokens,
            candidates_token_count=output_tokens,
            cached_content_token_count=0,
            total_token_count=prompt_tokens + output_tokens,
        ),
    )


def test_gemini_config_omits_unsupported_sampling_and_thinking_params() -> None:
    req = LLMRequest(
        system_prompt="You are Genie.",
        messages=(LLMMessage(role="user", text="hi"),),
        tools=(_sample_tool(),),
        model=DEFAULT_GEMINI_MODEL,
    )
    cfg = build_gemini_config(req)
    dumped = cfg.model_dump(exclude_none=True)

    for forbidden in UNSUPPORTED_GEMINI_38_PARAMS:
        assert forbidden not in dumped
    assert "thinking_config" not in dumped
    assert dumped["system_instruction"] == "You are Genie."
    assert cfg.tools is not None
    first_tool = cfg.tools[0]
    assert isinstance(first_tool, genai_types.Tool)
    decls = first_tool.function_declarations
    assert decls is not None and len(decls) == 1
    assert decls[0].name == "search_restaurants"
    assert decls[0].parameters_json_schema == _sample_tool().input_schema


def test_gemini_provider_success_and_strict_function_response_matching() -> None:
    fake_client = _FakeGeminiClient(
        _make_response(
            function_call={
                "id": "fc_1",
                "name": "search_restaurants",
                "args": {"query": "biryani", "limit": 3},
            }
        )
    )
    provider = GeminiProvider(api_key="", model=DEFAULT_GEMINI_MODEL, client=fake_client)
    req = LLMRequest(
        system_prompt="sys",
        messages=(
            LLMMessage(role="user", text="find biryani"),
            LLMMessage(
                role="assistant",
                tool_calls=(ToolCall(id="fc_0", name="view_cart", arguments={}),),
            ),
            LLMMessage(
                role="tool",
                tool_results=(
                    ToolResultItem(call_id="fc_0", name="view_cart", response={"total": 0}),
                ),
            ),
        ),
        tools=(_sample_tool(),),
    )
    resp = asyncio.run(provider.generate(req))
    assert resp.finish_reason == "STOP"
    assert len(resp.tool_calls) == 1
    assert resp.tool_calls[0].id == "fc_1"
    assert resp.tool_calls[0].name == "search_restaurants"
    assert resp.tool_calls[0].arguments == {"query": "biryani", "limit": 3}
    assert resp.usage == LLMUsage(input_tokens=12, output_tokens=8, total_tokens=20)

    sent_contents = fake_client.models.calls[0]["contents"]
    assert fake_client.models.calls[0]["model"] == "gemini-3.8-flash"
    assert isinstance(sent_contents[1], genai_types.Content)
    assert sent_contents[1].parts is not None
    assert sent_contents[1].parts[0].function_call is not None
    assert sent_contents[1].parts[0].function_call.id == "fc_0"
    assert sent_contents[2].parts is not None
    assert sent_contents[2].parts[0].function_response is not None
    assert sent_contents[2].parts[0].function_response.id == "fc_0"
    assert sent_contents[2].parts[0].function_response.name == "view_cart"
    assert sent_contents[1].parts[0].thought_signature is None


def test_gemini_provider_preserves_exact_thought_signature_bytes() -> None:
    sig_bytes = b"\x00\x01\x02thought-sig-exact-\xff"
    fake_client = _FakeGeminiClient(
        _make_response(
            function_call={
                "id": "fc_sig_1",
                "name": "search_restaurants",
                "args": {"query": "paneer"},
            },
            thought_signature=sig_bytes,
        )
    )
    provider = GeminiProvider(api_key="", model=DEFAULT_GEMINI_MODEL, client=fake_client)
    first_req = LLMRequest(
        system_prompt="sys",
        messages=(LLMMessage(role="user", text="find paneer"),),
        tools=(_sample_tool(),),
    )
    first_resp = asyncio.run(provider.generate(first_req))
    assert len(first_resp.tool_calls) == 1
    assert first_resp.tool_calls[0].thought_signature == sig_bytes

    # Replay the parsed ToolCall verbatim and verify exact bytes survive reconstruction.
    second_req = LLMRequest(
        system_prompt="sys",
        messages=(
            LLMMessage(role="user", text="find paneer"),
            LLMMessage(role="assistant", tool_calls=first_resp.tool_calls),
            LLMMessage(
                role="tool",
                tool_results=(
                    ToolResultItem(
                        call_id="fc_sig_1",
                        name="search_restaurants",
                        response={"ok": True, "data": {}},
                    ),
                ),
            ),
        ),
        tools=(_sample_tool(),),
    )
    asyncio.run(provider.generate(second_req))
    replayed_contents = fake_client.models.calls[1]["contents"]
    replayed_part = replayed_contents[1].parts[0]
    assert replayed_part.thought_signature == sig_bytes
    assert isinstance(replayed_part.thought_signature, bytes)
    assert replayed_part.function_call is not None
    assert replayed_part.function_call.id == "fc_sig_1"

    # Existing ToolCall construction without thought_signature stays compatible.
    legacy = ToolCall(id="fc_legacy", name="view_cart", arguments={})
    assert legacy.thought_signature is None


def test_gemini_provider_handles_malformed_empty_and_invalid_responses() -> None:
    malformed = GeminiProvider(
        api_key="",
        client=_FakeGeminiClient(_make_response(finish_reason="MALFORMED_FUNCTION_CALL")),
    )
    req = LLMRequest(system_prompt="s", messages=(LLMMessage(role="user", text="hi"),))
    with pytest.raises(ProviderResponseError) as exc_m:
        asyncio.run(malformed.generate(req))
    assert exc_m.value.code == "MALFORMED_FUNCTION_CALL"
    assert exc_m.value.retryable is True

    empty = GeminiProvider(api_key="", client=_FakeGeminiClient(_make_response()))
    with pytest.raises(ProviderResponseError) as exc_e:
        asyncio.run(empty.generate(req))
    assert exc_e.value.code == "LLM_INVALID_RESPONSE"

    bad_args = GeminiProvider(
        api_key="",
        client=_FakeGeminiClient(
            _make_response(function_call={"id": "c1", "name": "view_cart", "args": "not-a-dict"})
        ),
    )
    with pytest.raises(ProviderResponseError) as exc_b:
        asyncio.run(bad_args.generate(req))
    assert exc_b.value.code == "MALFORMED_FUNCTION_CALL"


def test_gemini_provider_error_translation_and_secret_safety() -> None:
    req = LLMRequest(system_prompt="s", messages=(LLMMessage(role="user", text="hi"),))

    cases: list[tuple[BaseException, type[ProviderError], bool]] = [
        (
            genai_errors.APIError(401, {"error": {"message": "AIzaSecret"}}),
            ProviderAuthError,
            False,
        ),
        (genai_errors.APIError(403, {"error": {"message": "forbidden"}}), ProviderAuthError, False),
        (
            genai_errors.APIError(429, {"error": {"message": "rate limit"}}),
            ProviderRateLimitError,
            True,
        ),
        (genai_errors.APIError(503, {"error": {"message": "unavailable"}}), ProviderError, True),
        (genai_errors.APIError(400, {"error": {"message": "bad"}}), ProviderResponseError, False),
        (TimeoutError("timed out"), ProviderTimeoutError, True),
    ]
    for err, expected_type, expected_retryable in cases:
        provider = GeminiProvider(api_key="", client=_FakeGeminiClient(err))
        with pytest.raises(expected_type) as exc_info:
            asyncio.run(provider.generate(req))
        assert exc_info.value.retryable is expected_retryable
        assert "AIzaSecret" not in exc_info.value.message


def test_generate_with_retry_behavior() -> None:
    req = LLMRequest(system_prompt="s", messages=(LLMMessage(role="user", text="hi"),))

    # Retry once on transient rate limit -> succeeds.
    flaky = FakeLLMProvider(
        [
            ProviderRateLimitError("429"),
            LLMResponse(text="Recovered!"),
        ]
    )
    res = asyncio.run(generate_with_retry(flaky, req, max_retries=1, backoff_seconds=0))
    assert res.text == "Recovered!"
    assert len(flaky.requests) == 2

    # Non-retryable auth error -> never retried.
    auth_fail = FakeLLMProvider([ProviderAuthError("401")])
    with pytest.raises(ProviderAuthError):
        asyncio.run(generate_with_retry(auth_fail, req, max_retries=1, backoff_seconds=0))
    assert len(auth_fail.requests) == 1

    # allow_retry=False (used after place_order dispatch) -> never retried even on 429.
    no_retry = FakeLLMProvider([ProviderRateLimitError("429"), LLMResponse(text="late")])
    with pytest.raises(ProviderRateLimitError):
        asyncio.run(
            generate_with_retry(no_retry, req, max_retries=1, allow_retry=False, backoff_seconds=0)
        )
    assert len(no_retry.requests) == 1


def test_build_llm_provider_validates_config_without_model_substitution() -> None:
    with pytest.raises(ProviderAuthError):
        build_llm_provider(Settings(llm_provider="gemini", llm_api_key=""))

    with pytest.raises(ValueError, match="Unsupported LLM_PROVIDER"):
        build_llm_provider(Settings(llm_provider="unknown", llm_api_key="key"))

    provider = build_llm_provider(
        Settings(llm_provider="gemini", llm_model="gemini-3.8-flash", llm_api_key="fake_key_only")
    )
    assert isinstance(provider, GeminiProvider)
    assert provider.model == "gemini-3.8-flash"


@pytest.mark.skipif(
    os.environ.get("REQUIRE_LIVE_LLM") != "1",
    reason="Opt-in live Gemini check skipped (REQUIRE_LIVE_LLM!=1; LLM_API_KEY not configured).",
)
def test_live_gemini_smoke_read_only() -> None:
    """Opt-in live smoke test verifying configured LLM_API_KEY can invoke `gemini-3.8-flash`."""
    provider = build_llm_provider(Settings())
    req = LLMRequest(
        system_prompt="Reply with the single word OK.",
        messages=(LLMMessage(role="user", text="ping"),),
    )
    resp = asyncio.run(provider.generate(req))
    assert resp.text


def test_gemini_provider_stream_multiple_chunks_and_filters_thoughts() -> None:
    chunks = [
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason=None,
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="internal reasoning must not leak",
                                thought=True,
                                function_call=None,
                                thought_signature=None,
                            ),
                            SimpleNamespace(
                                text="Hello ",
                                thought=False,
                                function_call=None,
                                thought_signature=None,
                            ),
                        ]
                    ),
                )
            ],
            usage_metadata=None,
        ),
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason=SimpleNamespace(name="STOP"),
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="world!",
                                thought=False,
                                function_call=None,
                                thought_signature=None,
                            )
                        ]
                    ),
                )
            ],
            usage_metadata=SimpleNamespace(
                prompt_token_count=15,
                candidates_token_count=5,
                cached_content_token_count=2,
                total_token_count=20,
                thoughts_token_count=7,
            ),
        ),
    ]
    provider = GeminiProvider(api_key="", client=_FakeGeminiClient(chunks))
    req = LLMRequest(system_prompt="sys", messages=(LLMMessage(role="user", text="hi"),))

    async def _collect() -> tuple[list[str], LLMResponse]:
        deltas: list[str] = []
        final: LLMResponse | None = None
        async for chunk in provider.generate_stream(req):
            if chunk.text_delta:
                deltas.append(chunk.text_delta)
            if chunk.response is not None:
                final = chunk.response
        assert final is not None
        return deltas, final

    deltas, final = asyncio.run(_collect())
    assert deltas == ["Hello ", "world!"]
    assert final.text == "Hello world!"
    assert "internal reasoning" not in final.text
    assert final.finish_reason == "STOP"
    assert final.usage == LLMUsage(
        input_tokens=15,
        output_tokens=5,
        cached_tokens=2,
        total_tokens=20,
        thinking_tokens=7,
    )


def test_gemini_provider_stream_preserves_function_call_and_thought_signature() -> None:
    sig_bytes = b"\xde\xad\xbe\xef-stream-sig"
    chunks = [
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason=None,
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="Let me check.",
                                thought=False,
                                function_call=None,
                                thought_signature=None,
                            )
                        ]
                    ),
                )
            ],
            usage_metadata=None,
        ),
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason=SimpleNamespace(name="STOP"),
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text=None,
                                thought=False,
                                function_call=SimpleNamespace(
                                    id="fc_stream_1",
                                    name="search_restaurants",
                                    args={"query": "dosa", "limit": 2},
                                ),
                                thought_signature=sig_bytes,
                            )
                        ]
                    ),
                )
            ],
            usage_metadata=SimpleNamespace(
                prompt_token_count=20,
                candidates_token_count=10,
                cached_content_token_count=0,
                total_token_count=30,
            ),
        ),
    ]
    provider = GeminiProvider(api_key="", client=_FakeGeminiClient(chunks))
    req = LLMRequest(
        system_prompt="sys",
        messages=(LLMMessage(role="user", text="find dosa"),),
        tools=(_sample_tool(),),
    )

    async def _collect() -> tuple[list[str], LLMResponse]:
        deltas: list[str] = []
        final: LLMResponse | None = None
        async for chunk in provider.generate_stream(req):
            if chunk.text_delta:
                deltas.append(chunk.text_delta)
            if chunk.response is not None:
                final = chunk.response
        assert final is not None
        return deltas, final

    deltas, final = asyncio.run(_collect())
    assert deltas == ["Let me check."]
    assert len(final.tool_calls) == 1
    assert final.tool_calls[0].id == "fc_stream_1"
    assert final.tool_calls[0].name == "search_restaurants"
    assert final.tool_calls[0].arguments == {"query": "dosa", "limit": 2}
    assert final.tool_calls[0].thought_signature == sig_bytes


def test_gemini_provider_stream_empty_errors_and_cancellation() -> None:
    req = LLMRequest(system_prompt="s", messages=(LLMMessage(role="user", text="hi"),))

    # Empty stream (only thought part, no visible text or tool calls) -> invalid response.
    thought_only = [
        SimpleNamespace(
            candidates=[
                SimpleNamespace(
                    finish_reason=SimpleNamespace(name="STOP"),
                    content=SimpleNamespace(
                        parts=[
                            SimpleNamespace(
                                text="hidden only",
                                thought=True,
                                function_call=None,
                                thought_signature=None,
                            )
                        ]
                    ),
                )
            ],
            usage_metadata=None,
        )
    ]

    async def _drain(prov: GeminiProvider) -> None:
        async for _chunk in prov.generate_stream(req):
            pass

    with pytest.raises(ProviderResponseError) as exc_empty:
        asyncio.run(_drain(GeminiProvider(api_key="", client=_FakeGeminiClient(thought_only))))
    assert exc_empty.value.code == "LLM_INVALID_RESPONSE"

    # Malformed function call during stream.
    malformed_stream = [_make_response(finish_reason="MALFORMED_FUNCTION_CALL")]
    with pytest.raises(ProviderResponseError) as exc_m:
        asyncio.run(_drain(GeminiProvider(api_key="", client=_FakeGeminiClient(malformed_stream))))
    assert exc_m.value.code == "MALFORMED_FUNCTION_CALL"
    assert exc_m.value.retryable is True

    # Mid-stream API error translation without exposing secrets.
    err_stream = [
        _make_response(text="partial"),
        genai_errors.APIError(503, {"error": {"message": "AIzaSecretLeak"}}),
    ]
    with pytest.raises(ProviderError) as exc_p:
        asyncio.run(_drain(GeminiProvider(api_key="", client=_FakeGeminiClient(err_stream))))
    assert exc_p.value.retryable is True
    assert "AIzaSecretLeak" not in exc_p.value.message

    # asyncio.CancelledError propagates directly (never swallowed as ProviderError).
    cancel_stream = [asyncio.CancelledError()]
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(_drain(GeminiProvider(api_key="", client=_FakeGeminiClient(cancel_stream))))


def test_generate_stream_with_retry_protects_partial_output_and_order_dispatch() -> None:
    req = LLMRequest(system_prompt="s", messages=(LLMMessage(role="user", text="hi"),))

    class _PartialFailStream:
        def __init__(self) -> None:
            self.calls = 0

        async def generate(self, _req: LLMRequest) -> LLMResponse:
            raise AssertionError("generate() should not be used when streaming")

        async def generate_stream(self, _req: LLMRequest) -> Any:
            self.calls += 1
            yield LLMStreamChunk(text_delta="Part 1 ")
            raise ProviderRateLimitError("429 mid-stream")

    partial_prov = _PartialFailStream()
    seen: list[str] = []

    async def _collect_delta(delta: str) -> None:
        seen.append(delta)

    with pytest.raises(ProviderRateLimitError):
        asyncio.run(
            generate_stream_with_retry(
                partial_prov,
                req,
                on_text_delta=_collect_delta,
                max_retries=2,
                allow_retry=True,
                backoff_seconds=0,
            )
        )
    assert partial_prov.calls == 1
    assert seen == ["Part 1 "]

    # Error before any text chunk IS retried once when allow_retry=True.
    flaky = FakeLLMProvider(
        [ProviderRateLimitError("429"), LLMResponse(text="Hello stream!")],
        stream_chunk_size=6,
    )
    flaky_deltas: list[str] = []

    async def _collect_flaky(delta: str) -> None:
        flaky_deltas.append(delta)

    res, streamed = asyncio.run(
        generate_stream_with_retry(
            flaky,
            req,
            on_text_delta=_collect_flaky,
            max_retries=1,
            allow_retry=True,
            backoff_seconds=0,
        )
    )
    assert streamed is True
    assert res.text == "Hello stream!"
    assert "".join(flaky_deltas) == "Hello stream!"
    assert len(flaky_deltas) == 3
    assert len(flaky.requests) == 2

    # allow_retry=False (after place_order dispatch) never retries even before text.
    no_retry = FakeLLMProvider([ProviderRateLimitError("429"), LLMResponse(text="late")])
    with pytest.raises(ProviderRateLimitError):
        asyncio.run(
            generate_stream_with_retry(
                no_retry,
                req,
                max_retries=1,
                allow_retry=False,
                backoff_seconds=0,
            )
        )
    assert len(no_retry.requests) == 1

    # Non-streaming fallback provider (no generate_stream method).
    class _LegacyOnlyProvider:
        async def generate(self, _req: LLMRequest) -> LLMResponse:
            return LLMResponse(text="Legacy reply")

    fallback_res, fallback_streamed = asyncio.run(
        generate_stream_with_retry(_LegacyOnlyProvider(), req)
    )
    assert fallback_streamed is False
    assert fallback_res.text == "Legacy reply"
