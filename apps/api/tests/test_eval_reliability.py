"""Deterministic unit & integration tests for Phase 9 Step 5B evaluation safeguards.

Covers:
- Safeguard A: Shared per-Gemini-request pacing (`RequestPacer`).
- Safeguard B: Bounded exponential backoff, jitter, `Retry-After`, and `place_order` safety.
- Safeguard C: Durable JSONL checkpointing, manifest validation, resume, and merging.
- Safeguard D: Per-request telemetry, nullable thinking/usage tokens, latency, and redaction.

Zero live Gemini API calls are made anywhere in this test module.
"""

from __future__ import annotations

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from google.genai import errors as genai_errors

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from evals.reliability import (  # type: ignore[import-not-found]  # noqa: E402
    DEFAULT_TARGET_RPM,
    BackoffPolicy,
    CheckpointManifest,
    GuardedLLMProvider,
    JsonlCheckpointStore,
    RequestPacer,
    RetryAfterExceededError,
    TelemetryCollector,
    compute_backoff_delay,
    merge_checkpoint_to_report,
)
from evals.run import build_parser, run_evaluation  # type: ignore[import-not-found]  # noqa: E402
from evals.scoring import aggregate_records  # type: ignore[import-not-found]  # noqa: E402

from app.agent.llm import (  # noqa: E402
    LLMMessage,
    LLMRequest,
    LLMResponse,
    LLMUsage,
    ProviderAuthError,
    ProviderError,
    ProviderRateLimitError,
    ProviderResponseError,
    ToolCall,
    ToolResultItem,
    _parse_gemini_response,
    _translate_gemini_error,
)
from app.config import get_settings  # noqa: E402


def _get_pg_test_url() -> str | None:
    url = (
        os.environ.get("TEST_DATABASE_URL")
        or os.environ.get("DATABASE_URL")
        or get_settings().database_url
    )
    if not url:
        if os.environ.get("REQUIRE_POSTGRES_TESTS") == "1":
            pytest.fail("REQUIRE_POSTGRES_TESTS=1 but no DATABASE_URL is configured.")
        return None
    if not url.startswith("postgresql+asyncpg://"):
        pytest.fail("TEST_DATABASE_URL / DATABASE_URL must use postgresql+asyncpg://")
    return url


PG_TEST_URL = _get_pg_test_url()
requires_postgres = pytest.mark.skipif(
    PG_TEST_URL is None,
    reason="PostgreSQL TEST_DATABASE_URL/DATABASE_URL not configured",
)


class _VirtualClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(round(seconds, 4))
        self.now += max(0.0, seconds)


def _sample_req(messages: tuple[LLMMessage, ...] | None = None) -> LLMRequest:
    return LLMRequest(
        system_prompt="You are Genie.",
        messages=messages or (LLMMessage(role="user", text="hi"),),
        model="gemini-3.5-flash-lite",
    )


def _ok_resp(
    *,
    text: str = "OK",
    input_tokens: int = 100,
    output_tokens: int = 20,
    cached_tokens: int = 0,
    thinking_tokens: int | None = None,
) -> LLMResponse:
    return LLMResponse(
        text=text,
        usage=LLMUsage(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cached_tokens=cached_tokens,
            total_tokens=input_tokens + output_tokens + (thinking_tokens or 0),
            thinking_tokens=thinking_tokens,
        ),
    )


# ---------------------------------------------------------------------------
# Safeguard A: Per-request pacing tests
# ---------------------------------------------------------------------------


def test_request_pacer_enforces_12_rpm_and_serializes_concurrent_callers() -> None:
    assert DEFAULT_TARGET_RPM == 12.0

    async def _run() -> None:
        clock = _VirtualClock()
        pacer = RequestPacer(target_rpm=12.0, clock=clock.time, sleep_fn=clock.sleep)
        assert pacer.min_interval_seconds == pytest.approx(5.0)

        starts: list[float] = []

        async def _worker() -> None:
            await pacer.acquire()
            starts.append(round(clock.time(), 4))

        await asyncio.gather(_worker(), _worker(), _worker(), _worker())
        assert starts == [0.0, 5.0, 10.0, 15.0]
        assert pacer.acquired_count == 4

    asyncio.run(_run())


def test_guarded_provider_paces_followups_and_retries() -> None:
    async def _run() -> None:
        clock = _VirtualClock()
        pacer = RequestPacer(target_rpm=12.0, clock=clock.time, sleep_fn=clock.sleep)
        backoff_sleeps: list[float] = []
        call_starts: list[float] = []

        async def _backoff_sleep(sec: float) -> None:
            backoff_sleeps.append(round(sec, 4))
            clock.now += sec

        class _FlakyProvider:
            def __init__(self) -> None:
                self.n = 0

            async def generate(self, _req: LLMRequest) -> LLMResponse:
                self.n += 1
                call_starts.append(round(clock.time(), 4))
                if self.n == 2:
                    raise ProviderRateLimitError(retry_after_seconds=2.0)
                return _ok_resp(text=f"ok-{self.n}")

        guarded = GuardedLLMProvider(
            _FlakyProvider(),
            run_id="run_pace",
            intent_id=1,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            pacer=pacer,
            backoff_policy=BackoffPolicy(max_retries=2, base_delay_seconds=1.0),
            clock=clock.time,
            sleep_fn=_backoff_sleep,
        )

        # Call 1 (initial) -> t=0.0
        await guarded.generate(_sample_req())
        # Call 2 (follow-up) -> paced to t=5.0 (429), backoff sleeps 2.0s (t=7.0),
        # retry re-acquires pacer -> paced to t=10.0!
        await guarded.generate(_sample_req())

        assert call_starts == [0.0, 5.0, 10.0]
        assert backoff_sleeps == [2.0]
        assert pacer.acquired_count == 3

    asyncio.run(_run())


def test_cli_parser_keeps_delay_seconds_compatible_with_new_flags() -> None:
    parser = build_parser()
    args = parser.parse_args(
        [
            "--mode",
            "live",
            "--delay-seconds",
            "3.5",
            "--target-rpm",
            "10",
            "--max-retries",
            "2",
            "--max-backoff-seconds",
            "30",
        ]
    )
    assert args.delay_seconds == 3.5
    assert args.target_rpm == 10.0
    assert args.max_retries == 2
    assert args.max_backoff_seconds == 30.0


# ---------------------------------------------------------------------------
# Safeguard B: Bounded exponential backoff, Retry-After & place_order safety
# ---------------------------------------------------------------------------


def test_translate_gemini_error_parses_retry_after_seconds_and_http_date() -> None:
    err_num = genai_errors.APIError(
        429,
        {"error": {"message": "Quota exceeded", "status": "RESOURCE_EXHAUSTED"}},
        response=SimpleNamespace(headers={"Retry-After": "7.5"}),
    )
    translated_num = _translate_gemini_error(err_num)
    assert isinstance(translated_num, ProviderRateLimitError)
    assert translated_num.http_status == 429
    assert translated_num.retry_after_seconds == pytest.approx(7.5)

    future = datetime.now(UTC) + timedelta(seconds=12)
    err_date = genai_errors.APIError(
        429,
        {"error": {"message": "Quota exceeded"}},
        response=SimpleNamespace(headers={"retry-after": format_datetime(future, usegmt=True)}),
    )
    translated_date = _translate_gemini_error(err_date)
    assert isinstance(translated_date, ProviderRateLimitError)
    assert translated_date.retry_after_seconds is not None
    assert 8.0 <= translated_date.retry_after_seconds <= 14.0

    err_invalid = genai_errors.APIError(
        429,
        {"error": {"message": "Quota exceeded"}},
        response=SimpleNamespace(headers={"Retry-After": "not-a-valid-delay"}),
    )
    translated_invalid = _translate_gemini_error(err_invalid)
    assert isinstance(translated_invalid, ProviderRateLimitError)
    assert translated_invalid.retry_after_seconds is None

    for bad_header in ("-5", "nan", "inf"):
        err_bad = genai_errors.APIError(
            429,
            {"error": {"message": "Quota exceeded"}},
            response=SimpleNamespace(headers={"Retry-After": bad_header}),
        )
        assert _translate_gemini_error(err_bad).retry_after_seconds is None

    err_503 = genai_errors.APIError(503, {"error": {"message": "Overloaded"}}, response=None)
    translated_503 = _translate_gemini_error(err_503)
    assert translated_503.retryable is True
    assert translated_503.http_status == 503

    err_400 = genai_errors.APIError(400, {"error": {"message": "Bad request"}}, response=None)
    translated_400 = _translate_gemini_error(err_400)
    assert isinstance(translated_400, ProviderResponseError)
    assert translated_400.retryable is False
    assert translated_400.http_status == 400


def test_compute_backoff_delay_respects_retry_after_jitter_and_cap() -> None:
    policy_60 = BackoffPolicy(
        max_retries=4, base_delay_seconds=2.0, max_delay_seconds=60.0, jitter_ratio=0.25
    )
    # Retry-After: 10 within 60s max -> full 10.0s honored (never shortened).
    assert compute_backoff_delay(retry_index=0, policy=policy_60, retry_after_seconds=10.0) == 10.0

    # Retry-After: 120 exceeding 60s max -> MUST raise RetryAfterExceededError, never clamp to 60.
    with pytest.raises(RetryAfterExceededError, match="120.00s") as exc_info:
        compute_backoff_delay(retry_index=0, policy=policy_60, retry_after_seconds=120.0)
    assert exc_info.value.retryable is False
    assert exc_info.value.requested_seconds == 120.0
    assert exc_info.value.max_delay_seconds == 60.0

    # Missing Retry-After -> exponential backoff with bounded jitter and cap.
    policy = BackoffPolicy(
        max_retries=4, base_delay_seconds=2.0, max_delay_seconds=10.0, jitter_ratio=0.25
    )
    low = compute_backoff_delay(retry_index=1, policy=policy, rand_fn=lambda: 0.0)
    high = compute_backoff_delay(retry_index=1, policy=policy, rand_fn=lambda: 1.0)
    assert low == pytest.approx(3.0)  # 4.0 * 0.75
    assert high == pytest.approx(5.0)  # 4.0 * 1.25

    # High attempt capped at max_delay_seconds even at max jitter.
    assert compute_backoff_delay(retry_index=10, policy=policy, rand_fn=lambda: 1.0) == 10.0


def test_guarded_provider_defers_without_early_retry_when_retry_after_exceeds_max() -> None:
    async def _run() -> None:
        sleeps: list[float] = []
        telemetry = TelemetryCollector()
        clock = _VirtualClock()
        pacer = RequestPacer(target_rpm=12.0, clock=clock.time, sleep_fn=clock.sleep)

        async def _rec_sleep(sec: float) -> None:
            sleeps.append(round(sec, 4))
            clock.now += sec

        class _LongRetryAfterProvider:
            def __init__(self) -> None:
                self.calls = 0

            async def generate(self, _req: LLMRequest) -> LLMResponse:
                self.calls += 1
                raise ProviderRateLimitError(http_status=429, retry_after_seconds=120.0)

        inner = _LongRetryAfterProvider()
        guarded = GuardedLLMProvider(
            inner,
            run_id="r_defer",
            intent_id=1,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            pacer=pacer,
            backoff_policy=BackoffPolicy(max_retries=3, max_delay_seconds=60.0),
            telemetry=telemetry,
            clock=clock.time,
            sleep_fn=_rec_sleep,
        )
        with pytest.raises(RetryAfterExceededError, match="120.00s"):
            await guarded.generate(_sample_req())
        # Stopped immediately: zero backoff sleep, zero early retry.
        assert inner.calls == 1
        assert sleeps == []
        assert pacer.acquired_count == 1
        assert telemetry.summarize()["total_gemini_requests"] == 1
        assert telemetry.summarize()["total_retry_attempts"] == 0

    asyncio.run(_run())


def test_backoff_retries_429_5xx_skips_4xx_exhausts_and_never_retries_after_place_order() -> None:
    async def _run() -> None:
        # 1. 429 without Retry-After + 503 retryable -> succeeds on attempt 2 (3 calls total).
        sleeps: list[float] = []
        telemetry = TelemetryCollector()

        async def _rec_sleep(s: float) -> None:
            sleeps.append(round(s, 4))

        seq: list[BaseException | LLMResponse] = [
            ProviderRateLimitError(),
            ProviderError(
                code="LLM_PROVIDER_ERROR",
                message="Overloaded",
                status_code=502,
                retryable=True,
                http_status=503,
            ),
            _ok_resp(text="recovered"),
        ]

        class _SeqProvider:
            async def generate(self, _req: LLMRequest) -> LLMResponse:
                item = seq.pop(0)
                if isinstance(item, BaseException):
                    raise item
                return item

        g_ok = GuardedLLMProvider(
            _SeqProvider(),
            run_id="r1",
            intent_id=1,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            backoff_policy=BackoffPolicy(
                max_retries=3, base_delay_seconds=2.0, max_delay_seconds=60.0, jitter_ratio=0.0
            ),
            telemetry=telemetry,
            sleep_fn=_rec_sleep,
        )
        res = await g_ok.generate(_sample_req())
        assert res.text == "recovered"
        assert sleeps == [2.0, 4.0]
        assert telemetry.summarize()["total_gemini_requests"] == 3
        assert telemetry.summarize()["total_retry_attempts"] == 2

        # 2. Non-retryable 4xx (401 auth / 400 bad request) fails immediately with 0 retries.
        for non_retry_err in (
            ProviderAuthError("denied", http_status=401),
            ProviderResponseError("bad", code="LLM_BAD_REQUEST", retryable=False, http_status=400),
        ):
            t_4xx = TelemetryCollector()

            class _Err4xx:
                def __init__(self, err: BaseException) -> None:
                    self._err = err

                async def generate(self, _req: LLMRequest) -> LLMResponse:
                    raise self._err

            g_4xx = GuardedLLMProvider(
                _Err4xx(non_retry_err),
                run_id="r1",
                intent_id=2,
                repeat=1,
                model_id="gemini-3.5-flash-lite",
                prompt_version="1.4.0",
                backoff_policy=BackoffPolicy(max_retries=3),
                telemetry=t_4xx,
                sleep_fn=_rec_sleep,
            )
            with pytest.raises(ProviderError):
                await g_4xx.generate(_sample_req())
            assert t_4xx.summarize()["total_gemini_requests"] == 1
            assert t_4xx.summarize()["total_retry_attempts"] == 0

        # 3. Exhaustion raises cleanly after max_retries + 1 attempts.
        t_ex = TelemetryCollector()

        class _Always429:
            async def generate(self, _req: LLMRequest) -> LLMResponse:
                raise ProviderRateLimitError()

        g_ex = GuardedLLMProvider(
            _Always429(),
            run_id="r1",
            intent_id=3,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            backoff_policy=BackoffPolicy(max_retries=2, base_delay_seconds=0.0),
            telemetry=t_ex,
            sleep_fn=_rec_sleep,
        )
        with pytest.raises(ProviderRateLimitError):
            await g_ex.generate(_sample_req())
        assert t_ex.summarize()["total_gemini_requests"] == 3
        assert t_ex.summarize()["total_retry_attempts"] == 2

        # 4. NEVER retry after place_order dispatch (both message check & external callback).
        t_ord_msg = TelemetryCollector()
        req_after_place = _sample_req(
            (
                LLMMessage(role="user", text="yes"),
                LLMMessage(
                    role="assistant",
                    tool_calls=(ToolCall(id="c1", name="place_order", arguments={}),),
                ),
                LLMMessage(
                    role="tool",
                    tool_results=(
                        ToolResultItem(
                            call_id="c1",
                            name="place_order",
                            response={"ok": True, "data": {"order_id": "ord_1"}},
                        ),
                    ),
                ),
            )
        )
        g_ord_msg = GuardedLLMProvider(
            _Always429(),
            run_id="r1",
            intent_id=4,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            backoff_policy=BackoffPolicy(max_retries=3, base_delay_seconds=0.0),
            telemetry=t_ord_msg,
            sleep_fn=_rec_sleep,
        )
        with pytest.raises(ProviderRateLimitError):
            await g_ord_msg.generate(req_after_place)
        assert t_ord_msg.summarize()["total_gemini_requests"] == 1

        t_ord_flag = TelemetryCollector()
        g_ord_flag = GuardedLLMProvider(
            _Always429(),
            run_id="r1",
            intent_id=5,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            backoff_policy=BackoffPolicy(max_retries=3, base_delay_seconds=0.0),
            telemetry=t_ord_flag,
            is_order_dispatched=lambda: True,
            sleep_fn=_rec_sleep,
        )
        with pytest.raises(ProviderRateLimitError):
            await g_ord_flag.generate(_sample_req())
        assert t_ord_flag.summarize()["total_gemini_requests"] == 1

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Safeguard C: Durable JSONL Checkpointing, Resume & Merge
# ---------------------------------------------------------------------------


def test_checkpoint_persists_resumes_deduplicates_reruns_incomplete_and_rejects_mismatch(
    tmp_path: Path,
) -> None:
    ckpt = tmp_path / "run.checkpoint.jsonl"
    manifest = CheckpointManifest(
        run_id="eval_test_1",
        mode="fake",
        model_id="fake-deterministic",
        prompt_version="1.4.0",
        dataset_sha256="abc123",
        scenarios_sha256="def456",
        repeat=2,
        eval_config={"intent_ids": [1, 4], "target_rpm": None},
    )
    store = JsonlCheckpointStore(ckpt, manifest)
    assert store.initialize_or_resume(resume=False) == {}

    rec_ok_1 = {
        "scenario_id": "I01",
        "intent_id": 1,
        "repeat": 1,
        "primary_classification": "achievable",
        "status": "ok",
        "passed": True,
        "score": 1.0,
        "tool_call_count": 3,
        "turn_latencies_ms": [120.0],
        "expectations": {"diet_ok": {"passed": True, "reason": "ok"}},
    }
    rec_err_4 = {
        "scenario_id": "I04",
        "intent_id": 4,
        "repeat": 1,
        "primary_classification": "clarification",
        "status": "error",
        "passed": False,
        "score": 0.0,
        "tool_call_count": 0,
        "turn_latencies_ms": [50.0],
        "expectations": {},
    }
    store.record_result(intent_id=1, repeat=1, record=rec_ok_1)
    store.record_result(intent_id=4, repeat=1, record=rec_err_4)
    # Simulate an abrupt torn trailing JSONL line.
    with ckpt.open("a", encoding="utf-8") as fh:
        fh.write('{"type":"result","intent_id":4,"comp')

    # Resume with identical manifest: (1, 1) completed; (4, 1) MUST NOT be treated as completed.
    resumed_store = JsonlCheckpointStore(ckpt, manifest)
    completed = resumed_store.initialize_or_resume(resume=True)
    assert resumed_store.manifest.run_id == "eval_test_1"
    assert list(completed.keys()) == [(1, 1)]

    # Append rerun of (4, 1) with status=ok and verify no duplication & identical aggregation.
    rec_ok_4 = {**rec_err_4, "status": "ok", "passed": True, "score": 1.0}
    resumed_store.record_result(intent_id=4, repeat=1, record=rec_ok_4)
    merged = resumed_store.merged_records()
    assert [(r["intent_id"], r["repeat"]) for r in merged] == [(1, 1), (4, 1)]

    report = merge_checkpoint_to_report(
        ckpt, database_target={"host": "localhost", "database": "twiggy_genie"}
    )
    assert report["run_id"] == "eval_test_1"
    assert report["summary"] == aggregate_records([rec_ok_1, rec_ok_4])

    # Incompatible manifests (dataset hash, model, prompt_version, config) MUST raise.
    for bad_manifest in (
        CheckpointManifest(**{**manifest.__dict__, "dataset_sha256": "WRONG"}),
        CheckpointManifest(**{**manifest.__dict__, "scenarios_sha256": "WRONG"}),
        CheckpointManifest(**{**manifest.__dict__, "model_id": "other-model"}),
        CheckpointManifest(**{**manifest.__dict__, "prompt_version": "1.3.0"}),
        CheckpointManifest(**{**manifest.__dict__, "eval_config": {"intent_ids": [1]}}),
    ):
        with pytest.raises(ValueError, match="Incompatible checkpoint manifest"):
            JsonlCheckpointStore(ckpt, bad_manifest).initialize_or_resume(resume=True)


# ---------------------------------------------------------------------------
# Safeguard D: Telemetry Extraction, Null Safety & Redaction
# ---------------------------------------------------------------------------


def test_parse_gemini_response_thinking_tokens_nullable_and_usage_add() -> None:
    resp_with_thoughts: Any = SimpleNamespace(
        candidates=[
            SimpleNamespace(
                finish_reason=SimpleNamespace(name="STOP"),
                content=SimpleNamespace(
                    parts=[SimpleNamespace(text="Hi", function_call=None, thought_signature=None)]
                ),
            )
        ],
        usage_metadata=SimpleNamespace(
            prompt_token_count=50,
            candidates_token_count=10,
            cached_content_token_count=5,
            thoughts_token_count=12,
            total_token_count=72,
        ),
    )
    parsed_with = _parse_gemini_response(resp_with_thoughts)
    assert parsed_with.usage.thinking_tokens == 12
    assert parsed_with.usage.cached_tokens == 5

    resp_no_thoughts: Any = SimpleNamespace(
        candidates=resp_with_thoughts.candidates,
        usage_metadata=SimpleNamespace(
            prompt_token_count=20,
            candidates_token_count=5,
            cached_content_token_count=0,
            total_token_count=25,
        ),
    )
    parsed_without = _parse_gemini_response(resp_no_thoughts)
    assert parsed_without.usage.thinking_tokens is None

    combined = parsed_with.usage + parsed_without.usage
    assert combined.thinking_tokens == 12
    assert (LLMUsage() + LLMUsage()).thinking_tokens is None


def test_telemetry_handles_missing_usage_measures_latency_and_redacts_secrets(
    tmp_path: Path,
) -> None:
    t_path = tmp_path / "telemetry.jsonl"
    collector = TelemetryCollector(jsonl_path=t_path)

    async def _run() -> None:
        clock = _VirtualClock()

        class _NoUsageProvider:
            async def generate(self, _req: LLMRequest) -> LLMResponse:
                clock.now += 0.123
                return LLMResponse(text="no usage metadata")

        g = GuardedLLMProvider(
            _NoUsageProvider(),
            run_id="run_tel",
            intent_id=4,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            telemetry=collector,
            record_token_usage=True,
            clock=clock.time,
        )
        await g.generate(_sample_req())

        # Also ensure a secret-bearing error string is scrubbed by sanitize_result_payload.
        class _SecretErrProvider:
            async def generate(self, _req: LLMRequest) -> LLMResponse:
                raise ProviderError(
                    code="tg_secret_123456_AIzaFakeSecretKey123456",
                    message="Bearer secret_tok cnf_secret_999 postgresql://u:p@h/db",
                    retryable=False,
                    http_status=400,
                )

        g2 = GuardedLLMProvider(
            _SecretErrProvider(),
            run_id="run_tel",
            intent_id=5,
            repeat=1,
            model_id="gemini-3.5-flash-lite",
            prompt_version="1.4.0",
            telemetry=collector,
            clock=clock.time,
        )
        with pytest.raises(ProviderError):
            await g2.generate(_sample_req())

        s4 = collector.summarize(intent_id=4, repeat=1)
        assert s4["total_gemini_requests"] == 1
        assert s4["input_tokens"] is None
        assert s4["output_tokens"] is None
        assert s4["cached_tokens"] is None
        assert s4["thinking_tokens"] is None
        assert s4["total_api_latency_ms"] == pytest.approx(123.0)

        raw_jsonl = t_path.read_text(encoding="utf-8")
        assert "tg_secret_123456" not in raw_jsonl
        assert "AIzaFakeSecretKey123456" not in raw_jsonl
        assert "cnf_secret_999" not in raw_jsonl
        assert "postgresql://" not in raw_jsonl
        assert "secret_tok" not in raw_jsonl

    asyncio.run(_run())


@requires_postgres
def test_eval_runner_checkpoint_resume_end_to_end_fake_mode(tmp_path: Path) -> None:
    """Runs fake-mode evaluation with simulated crash, resumes, and verifies 4 unique records."""
    assert PG_TEST_URL is not None
    ckpt = tmp_path / "e2e.checkpoint.jsonl"
    tel = tmp_path / "e2e.telemetry.jsonl"
    calls: list[tuple[int, int]] = []

    async def _run() -> None:
        # First pass: fail intent 4 on repeat 1 so checkpoint leaves it incomplete.
        def _factory_first(scenario: Any, rep: int) -> Any:
            calls.append((scenario.intent_id, rep))
            if scenario.intent_id == 4 and rep == 1:

                class _Boom:
                    async def generate(self, _req: LLMRequest) -> LLMResponse:
                        raise RuntimeError("simulated interruption")

                return _Boom()
            return None

        r1 = await run_evaluation(
            mode="fake",
            repeat=2,
            database_url=PG_TEST_URL,
            model_id="gemini-3.5-flash-lite",
            intent_filter={1, 4},
            checkpoint_path=ckpt,
            telemetry_path=tel,
            cleanup=True,
            llm_factory=_factory_first,
        )
        assert r1["summary"]["error_count"] == 1
        assert r1["summary"]["pass_count"] == 3

        # Second pass: resume MUST rerun ONLY (intent=4, rep=1)!
        calls.clear()

        def _spy_factory(scenario: Any, rep: int) -> Any:
            calls.append((scenario.intent_id, rep))
            return None

        r2 = await run_evaluation(
            mode="fake",
            repeat=2,
            database_url=PG_TEST_URL,
            model_id="gemini-3.5-flash-lite",
            intent_filter={1, 4},
            checkpoint_path=ckpt,
            resume=True,
            telemetry_path=tel,
            cleanup=True,
            llm_factory=_spy_factory,
        )
        assert calls == [(4, 1)]
        assert r2["run_id"] == r1["run_id"]
        assert r2["summary"]["total_executions"] == 4
        assert r2["summary"]["pass_count"] == 4
        assert r2["summary"]["error_count"] == 0
        # Resumed process executed ONLY (4, 1) -> 1 request in r2 telemetry summary,
        # while the durable JSONL telemetry file retains all requests across both runs.
        assert r2["telemetry_summary"]["total_gemini_requests"] == 1
        tel_lines = [ln for ln in tel.read_text(encoding="utf-8").splitlines() if ln.strip()]
        assert len(tel_lines) >= 4
        # Fake mode never fabricates token counts.
        assert r2["telemetry_summary"]["input_tokens"] is None
        assert r2["telemetry_summary"]["thinking_tokens"] is None
        assert len({(x["intent_id"], x["repeat"]) for x in r2["results"]}) == 4

    asyncio.run(_run())
