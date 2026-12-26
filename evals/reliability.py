"""Evaluation-layer reliability safeguards: pacing, backoff, checkpointing, and telemetry.

Pure observational / operational wrappers that never alter:
- prompt instructions or prompt version,
- MCP tool schemas or agent loop orchestration,
- model selection or thinking configuration,
- scoring rules or evaluation expectations, or
- no-retry-after-`place_order`-dispatch safety.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import random
import time
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from app.agent.llm import (
    LLMMessage,
    LLMProvider,
    LLMRequest,
    LLMResponse,
    ProviderError,
    ProviderRateLimitError,
)
from evals.scoring import aggregate_records, sanitize_result_payload

DEFAULT_TARGET_RPM = 12.0
DEFAULT_MAX_RETRIES = 3
DEFAULT_BASE_BACKOFF_SECONDS = 2.0
DEFAULT_MAX_BACKOFF_SECONDS = 60.0
DEFAULT_JITTER_RATIO = 0.25

SleepFn = Callable[[float], Awaitable[None]]
ClockFn = Callable[[], float]
RandFn = Callable[[], float]


def execution_key(run_id: str, intent_id: int, repeat: int) -> str:
    """Stable unique key identifying one scenario/repetition execution."""
    return f"{run_id}:I{intent_id:02d}:r{repeat}"


def compute_sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a file's raw bytes."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compute_config_fingerprint(payload: Mapping[str, Any]) -> str:
    """Compute canonical SHA-256 over checkpoint-compatibility configuration fields."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ---------------------------------------------------------------------------
# Safeguard A: Shared Per-Gemini-Request Pacing
# ---------------------------------------------------------------------------


class RequestPacer:
    """Shared async slot-reservation limiter enforcing a minimum gap between Gemini calls.

    Safe across concurrent coroutines within the evaluation process: each caller reserves
    its next start timestamp under a single `asyncio.Lock`, then sleeps outside the lock.
    """

    def __init__(
        self,
        *,
        target_rpm: float = DEFAULT_TARGET_RPM,
        min_interval_seconds: float | None = None,
        clock: ClockFn = time.monotonic,
        sleep_fn: SleepFn = asyncio.sleep,
    ) -> None:
        if min_interval_seconds is not None:
            if min_interval_seconds < 0:
                raise ValueError("min_interval_seconds must be >= 0.")
            interval = float(min_interval_seconds)
            rpm = (60.0 / interval) if interval > 0 else float("inf")
        else:
            if target_rpm <= 0:
                raise ValueError("target_rpm must be > 0.")
            interval = 60.0 / float(target_rpm)
            rpm = float(target_rpm)
        self.target_rpm = rpm
        self.min_interval_seconds = interval
        self._clock = clock
        self._sleep = sleep_fn
        self._lock = asyncio.Lock()
        self._next_allowed_at: float | None = None
        self.acquired_count = 0

    async def acquire(self) -> float:
        """Reserve the next paced slot and wait until it arrives. Returns wait seconds."""
        if self.min_interval_seconds <= 0:
            async with self._lock:
                self.acquired_count += 1
            return 0.0

        async with self._lock:
            now = self._clock()
            if self._next_allowed_at is None or now >= self._next_allowed_at:
                scheduled_at = now
            else:
                scheduled_at = self._next_allowed_at
            self._next_allowed_at = scheduled_at + self.min_interval_seconds
            self.acquired_count += 1
            wait_seconds = max(0.0, scheduled_at - now)

        if wait_seconds > 0:
            await self._sleep(wait_seconds)
        return wait_seconds


# ---------------------------------------------------------------------------
# Safeguard B: Bounded Exponential Backoff with Jitter + Retry-After
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class BackoffPolicy:
    """Bounded retry configuration for retryable HTTP 429 / 5xx / timeout errors."""

    max_retries: int = DEFAULT_MAX_RETRIES
    base_delay_seconds: float = DEFAULT_BASE_BACKOFF_SECONDS
    max_delay_seconds: float = DEFAULT_MAX_BACKOFF_SECONDS
    jitter_ratio: float = DEFAULT_JITTER_RATIO

    def __post_init__(self) -> None:
        if self.max_retries < 0:
            raise ValueError("max_retries must be >= 0.")
        if self.base_delay_seconds < 0:
            raise ValueError("base_delay_seconds must be >= 0.")
        if self.max_delay_seconds < 0:
            raise ValueError("max_delay_seconds must be >= 0.")
        if not (0.0 <= self.jitter_ratio <= 1.0):
            raise ValueError("jitter_ratio must be in [0.0, 1.0].")


class RetryAfterExceededError(ProviderRateLimitError):
    """Raised when server `Retry-After` exceeds the configured max acceptable wait."""

    def __init__(
        self,
        *,
        requested_seconds: float,
        max_delay_seconds: float,
        http_status: int | None = 429,
    ) -> None:
        super().__init__(
            message=(
                f"Server requested Retry-After delay of {requested_seconds:.2f}s, "
                f"exceeding configured maximum wait of {max_delay_seconds:.2f}s; "
                "stopping retries instead of retrying early."
            ),
            http_status=http_status,
            retry_after_seconds=requested_seconds,
        )
        self.retryable = False
        self.requested_seconds = requested_seconds
        self.max_delay_seconds = max_delay_seconds


def compute_backoff_delay(
    *,
    retry_index: int,
    policy: BackoffPolicy,
    retry_after_seconds: float | None = None,
    rand_fn: RandFn = random.random,
) -> float:
    """Honor complete valid `Retry-After` (or defer if > max); else exp backoff + jitter.

    Never shortens a server-provided `Retry-After` value to `policy.max_delay_seconds`.
    """
    if retry_after_seconds is not None:
        requested = float(retry_after_seconds)
        if requested <= 0:
            return 0.0
        if requested > policy.max_delay_seconds:
            raise RetryAfterExceededError(
                requested_seconds=requested,
                max_delay_seconds=policy.max_delay_seconds,
            )
        return round(requested, 4)

    if policy.max_delay_seconds <= 0:
        return 0.0

    raw_exp = policy.base_delay_seconds * (2 ** max(0, retry_index))
    capped = min(policy.max_delay_seconds, raw_exp)
    if policy.jitter_ratio > 0:
        # Uniform jitter factor in [1 - jitter_ratio, 1 + jitter_ratio].
        factor = 1.0 + ((rand_fn() * 2.0) - 1.0) * policy.jitter_ratio
        capped = capped * factor
    return round(min(policy.max_delay_seconds, max(0.0, capped)), 4)


def current_turn_mentions_place_order(messages: Sequence[LLMMessage]) -> bool:
    """Return True if any tool result after the latest user message is for `place_order`."""
    last_user_idx = -1
    for idx, msg in enumerate(messages):
        if msg.role == "user":
            last_user_idx = idx
    for msg in messages[last_user_idx + 1 :]:
        if msg.role == "tool":
            for item in msg.tool_results:
                if item.name == "place_order":
                    return True
    return False


# ---------------------------------------------------------------------------
# Safeguard D: Per-Request Observational Telemetry + Guarded Provider Wrapper
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RequestTelemetryRecord:
    """Sanitized telemetry for a single Gemini generation request attempt."""

    request_id: str
    run_id: str
    intent_id: int
    repeat: int
    model: str
    prompt_version: str
    started_at_utc: str
    latency_ms: float
    input_tokens: int | None
    output_tokens: int | None
    cached_tokens: int | None
    thinking_tokens: int | None
    retry_attempt: int
    http_status: int | None
    error_code: str | None
    ok: bool


class TelemetryCollector:
    """In-memory and optional durable JSONL sink for per-request telemetry records."""

    def __init__(self, jsonl_path: Path | None = None) -> None:
        self._path = jsonl_path
        self._records: list[dict[str, Any]] = []
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def records(self) -> list[dict[str, Any]]:
        return list(self._records)

    def record(self, entry: RequestTelemetryRecord) -> dict[str, Any]:
        safe = sanitize_result_payload(asdict(entry))
        assert isinstance(safe, dict)
        self._records.append(safe)
        if self._path is not None:
            _append_jsonl_durable(self._path, safe)
        return safe

    def summarize(
        self, *, intent_id: int | None = None, repeat: int | None = None
    ) -> dict[str, Any]:
        subset = [
            r
            for r in self._records
            if (intent_id is None or r.get("intent_id") == intent_id)
            and (repeat is None or r.get("repeat") == repeat)
        ]

        def _sum_optional(field_name: str) -> int | None:
            vals = [r.get(field_name) for r in subset if isinstance(r.get(field_name), int)]
            return sum(vals) if vals else None

        total_retries = sum(1 for r in subset if int(r.get("retry_attempt") or 0) > 0)
        total_latency = round(sum(float(r.get("latency_ms") or 0.0) for r in subset), 2)
        errors = sum(1 for r in subset if r.get("ok") is not True)
        return {
            "total_gemini_requests": len(subset),
            "total_retry_attempts": total_retries,
            "failed_request_attempts": errors,
            "input_tokens": _sum_optional("input_tokens"),
            "output_tokens": _sum_optional("output_tokens"),
            "cached_tokens": _sum_optional("cached_tokens"),
            "thinking_tokens": _sum_optional("thinking_tokens"),
            "total_api_latency_ms": total_latency,
        }


class GuardedLLMProvider:
    """Evaluation-layer `LLMProvider` wrapper adding pacing, backoff, and telemetry.

    Never alters prompt content, tool declarations, model selection, or scoring.
    Strictly disables retries after `place_order` dispatch (checked both via external
    `is_order_dispatched` flag and by inspecting `request.messages`).
    """

    def __init__(
        self,
        inner: LLMProvider,
        *,
        run_id: str,
        intent_id: int,
        repeat: int,
        model_id: str,
        prompt_version: str,
        pacer: RequestPacer | None = None,
        backoff_policy: BackoffPolicy | None = None,
        telemetry: TelemetryCollector | None = None,
        record_token_usage: bool = True,
        is_order_dispatched: Callable[[], bool] | None = None,
        clock: ClockFn = time.perf_counter,
        sleep_fn: SleepFn = asyncio.sleep,
        rand_fn: RandFn = random.random,
    ) -> None:
        self._inner = inner
        self._run_id = run_id
        self._intent_id = intent_id
        self._repeat = repeat
        self._model_id = model_id
        self._prompt_version = prompt_version
        self._pacer = pacer
        self._backoff = backoff_policy or BackoffPolicy(max_retries=0)
        self._telemetry = telemetry
        self._record_token_usage = record_token_usage
        self._is_order_dispatched = is_order_dispatched
        self._clock = clock
        self._sleep = sleep_fn
        self._rand = rand_fn

    def _retry_allowed(self, request: LLMRequest) -> bool:
        if self._is_order_dispatched is not None and self._is_order_dispatched():
            return False
        return not current_turn_mentions_place_order(request.messages)

    async def generate(self, request: LLMRequest) -> LLMResponse:
        attempt = 0
        while True:
            if self._pacer is not None:
                await self._pacer.acquire()
            req_id = f"req_{uuid.uuid4().hex[:12]}"
            started_utc = datetime.now(UTC).isoformat()
            t0 = self._clock()
            target_model = request.model.strip() or self._model_id
            try:
                response = await self._inner.generate(request)
            except ProviderError as exc:
                latency_ms = round((self._clock() - t0) * 1000.0, 2)
                if self._telemetry is not None:
                    self._telemetry.record(
                        RequestTelemetryRecord(
                            request_id=req_id,
                            run_id=self._run_id,
                            intent_id=self._intent_id,
                            repeat=self._repeat,
                            model=target_model,
                            prompt_version=self._prompt_version,
                            started_at_utc=started_utc,
                            latency_ms=latency_ms,
                            input_tokens=None,
                            output_tokens=None,
                            cached_tokens=None,
                            thinking_tokens=None,
                            retry_attempt=attempt,
                            http_status=exc.http_status,
                            error_code=exc.code,
                            ok=False,
                        )
                    )
                can_retry = (
                    exc.retryable
                    and attempt < self._backoff.max_retries
                    and self._retry_allowed(request)
                )
                if not can_retry:
                    raise
                try:
                    delay = compute_backoff_delay(
                        retry_index=attempt,
                        policy=self._backoff,
                        retry_after_seconds=exc.retry_after_seconds,
                        rand_fn=self._rand,
                    )
                except RetryAfterExceededError as deferred_exc:
                    raise RetryAfterExceededError(
                        requested_seconds=deferred_exc.requested_seconds,
                        max_delay_seconds=deferred_exc.max_delay_seconds,
                        http_status=exc.http_status,
                    ) from None
                attempt += 1
                if delay > 0:
                    await self._sleep(delay)
                continue
            except Exception as exc:
                latency_ms = round((self._clock() - t0) * 1000.0, 2)
                if self._telemetry is not None:
                    self._telemetry.record(
                        RequestTelemetryRecord(
                            request_id=req_id,
                            run_id=self._run_id,
                            intent_id=self._intent_id,
                            repeat=self._repeat,
                            model=target_model,
                            prompt_version=self._prompt_version,
                            started_at_utc=started_utc,
                            latency_ms=latency_ms,
                            input_tokens=None,
                            output_tokens=None,
                            cached_tokens=None,
                            thinking_tokens=None,
                            retry_attempt=attempt,
                            http_status=None,
                            error_code=type(exc).__name__,
                            ok=False,
                        )
                    )
                raise

            latency_ms = round((self._clock() - t0) * 1000.0, 2)
            usage = response.usage
            has_usage = self._record_token_usage and (
                usage.total_tokens > 0
                or usage.input_tokens > 0
                or usage.output_tokens > 0
                or usage.cached_tokens > 0
                or usage.thinking_tokens is not None
            )
            if self._telemetry is not None:
                self._telemetry.record(
                    RequestTelemetryRecord(
                        request_id=req_id,
                        run_id=self._run_id,
                        intent_id=self._intent_id,
                        repeat=self._repeat,
                        model=target_model,
                        prompt_version=self._prompt_version,
                        started_at_utc=started_utc,
                        latency_ms=latency_ms,
                        input_tokens=usage.input_tokens if has_usage else None,
                        output_tokens=usage.output_tokens if has_usage else None,
                        cached_tokens=usage.cached_tokens if has_usage else None,
                        thinking_tokens=usage.thinking_tokens if has_usage else None,
                        retry_attempt=attempt,
                        http_status=200,
                        error_code=None,
                        ok=True,
                    )
                )
            return response


# ---------------------------------------------------------------------------
# Safeguard C: Durable JSONL Checkpointing, Validation, Resume & Merge
# ---------------------------------------------------------------------------


def _append_jsonl_durable(path: Path, payload: Mapping[str, Any]) -> None:
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n"
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line)
        fh.flush()
        os.fsync(fh.fileno())


@dataclass(frozen=True)
class CheckpointManifest:
    """Identity metadata validated strictly before resuming any checkpoint."""

    run_id: str
    mode: str
    model_id: str
    prompt_version: str
    dataset_sha256: str
    scenarios_sha256: str
    repeat: int
    eval_config: dict[str, Any] = field(default_factory=dict)
    created_at_utc: str = ""

    def compatibility_payload(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "model_id": self.model_id,
            "prompt_version": self.prompt_version,
            "dataset_sha256": self.dataset_sha256,
            "scenarios_sha256": self.scenarios_sha256,
            "repeat": self.repeat,
            "eval_config": self.eval_config,
        }


class JsonlCheckpointStore:
    """Durable append-only JSONL checkpoint supporting strict manifest validation & resume."""

    def __init__(self, path: Path, manifest: CheckpointManifest) -> None:
        self.path = path
        self.manifest = manifest
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._completed: dict[tuple[int, int], dict[str, Any]] = {}

    @property
    def completed_records(self) -> dict[tuple[int, int], dict[str, Any]]:
        return dict(self._completed)

    def initialize_or_resume(self, *, resume: bool) -> dict[tuple[int, int], dict[str, Any]]:
        """Create a fresh manifest header or validate and load an existing checkpoint."""
        if not resume:
            if self.path.exists() and self.path.stat().st_size > 0:
                raise ValueError(
                    f"Checkpoint file {self.path} already exists; use --resume or a new path."
                )
            header = {
                "type": "manifest",
                **asdict(self.manifest),
                "fingerprint": compute_config_fingerprint(self.manifest.compatibility_payload()),
                "created_at_utc": self.manifest.created_at_utc or datetime.now(UTC).isoformat(),
            }
            _append_jsonl_durable(self.path, sanitize_result_payload(header))
            return {}

        if not self.path.exists():
            raise ValueError(f"Checkpoint file not found for resume: {self.path}")

        loaded_manifest: dict[str, Any] | None = None
        completed: dict[tuple[int, int], dict[str, Any]] = {}
        clean_lines: list[str] = []
        had_corrupt_line = False
        with self.path.open("r", encoding="utf-8") as fh:
            for line_no, raw_line in enumerate(fh, start=1):
                stripped = raw_line.strip()
                if not stripped:
                    continue
                try:
                    item = json.loads(stripped)
                except json.JSONDecodeError:
                    # Tolerate a torn trailing line from an abrupt crash; never mark it complete.
                    had_corrupt_line = True
                    continue
                if not isinstance(item, dict):
                    raise ValueError(
                        f"Invalid checkpoint entry at line {line_no}: expected object."
                    )
                clean_lines.append(stripped)
                entry_type = item.get("type")
                if entry_type == "manifest":
                    loaded_manifest = item
                elif entry_type == "result" and (
                    item.get("complete") is True
                    and item.get("status") == "ok"
                    and isinstance(item.get("intent_id"), int)
                    and isinstance(item.get("repeat"), int)
                    and isinstance(item.get("record"), dict)
                ):
                    completed[(item["intent_id"], item["repeat"])] = item["record"]

        if loaded_manifest is None:
            raise ValueError(f"Checkpoint file {self.path} is missing a manifest header.")

        self._validate_manifest_compatibility(loaded_manifest)
        if had_corrupt_line:
            tmp_path = self.path.with_suffix(self.path.suffix + ".tmp")
            with tmp_path.open("w", encoding="utf-8") as out:
                for line in clean_lines:
                    out.write(line + "\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp_path, self.path)
        self.manifest = CheckpointManifest(
            run_id=str(loaded_manifest["run_id"]),
            mode=self.manifest.mode,
            model_id=self.manifest.model_id,
            prompt_version=self.manifest.prompt_version,
            dataset_sha256=self.manifest.dataset_sha256,
            scenarios_sha256=self.manifest.scenarios_sha256,
            repeat=self.manifest.repeat,
            eval_config=self.manifest.eval_config,
            created_at_utc=str(loaded_manifest.get("created_at_utc") or ""),
        )
        self._completed = completed
        return dict(completed)

    def _validate_manifest_compatibility(self, loaded: Mapping[str, Any]) -> None:
        mismatches: list[str] = []
        expected = self.manifest.compatibility_payload()
        for key in (
            "mode",
            "model_id",
            "prompt_version",
            "dataset_sha256",
            "scenarios_sha256",
            "repeat",
        ):
            if loaded.get(key) != expected[key]:
                mismatches.append(
                    f"{key}: checkpoint={loaded.get(key)!r} != current={expected[key]!r}"
                )
        if loaded.get("eval_config") != expected["eval_config"]:
            mismatches.append(
                f"eval_config: checkpoint={loaded.get('eval_config')!r} "
                f"!= current={expected['eval_config']!r}"
            )
        if mismatches:
            raise ValueError(
                "Incompatible checkpoint manifest; refusing to resume and mix results: "
                + "; ".join(mismatches)
            )

    def record_result(self, *, intent_id: int, repeat: int, record: Mapping[str, Any]) -> None:
        """Durably append one scenario result immediately after execution finishes."""
        status = str(record.get("status") or "error")
        is_complete = status == "ok"
        safe_record = sanitize_result_payload(dict(record))
        assert isinstance(safe_record, dict)
        entry = {
            "type": "result",
            "key": execution_key(self.manifest.run_id, intent_id, repeat),
            "run_id": self.manifest.run_id,
            "intent_id": intent_id,
            "repeat": repeat,
            "status": status,
            "complete": is_complete,
            "recorded_at_utc": datetime.now(UTC).isoformat(),
            "record": safe_record,
        }
        _append_jsonl_durable(self.path, entry)
        if is_complete:
            self._completed[(intent_id, repeat)] = safe_record

    def merged_records(self) -> list[dict[str, Any]]:
        """Return deduplicated completed records ordered canonically by `(repeat, intent_id)`."""
        return [
            self._completed[k] for k in sorted(self._completed, key=lambda pair: (pair[1], pair[0]))
        ]


def merge_checkpoint_to_report(
    checkpoint_path: Path,
    *,
    database_target: Mapping[str, str],
    cold_start_ms: float | None = None,
    commit_hash: str = "",
    git_dirty: bool = False,
) -> dict[str, Any]:
    """Safely load a JSONL checkpoint and assemble a final deduplicated JSON summary report."""
    loaded_manifest: dict[str, Any] | None = None
    completed: dict[tuple[int, int], dict[str, Any]] = {}
    with checkpoint_path.open("r", encoding="utf-8") as fh:
        for raw_line in fh:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                item = json.loads(stripped)
            except json.JSONDecodeError:
                continue
            if not isinstance(item, dict):
                continue
            if item.get("type") == "manifest":
                loaded_manifest = item
            elif (
                item.get("type") == "result"
                and item.get("complete") is True
                and item.get("status") == "ok"
                and isinstance(item.get("intent_id"), int)
                and isinstance(item.get("repeat"), int)
                and isinstance(item.get("record"), dict)
            ):
                completed[(item["intent_id"], item["repeat"])] = item["record"]

    if loaded_manifest is None:
        raise ValueError(f"Checkpoint file {checkpoint_path} has no manifest header.")

    ordered = [completed[k] for k in sorted(completed, key=lambda pair: (pair[1], pair[0]))]
    mode = str(loaded_manifest["mode"])
    scenario_ids = {int(r["intent_id"]) for r in ordered if isinstance(r.get("intent_id"), int)}
    report = {
        "run_id": str(loaded_manifest["run_id"]),
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "mode": mode,
        "model_id": "fake-deterministic" if mode == "fake" else str(loaded_manifest["model_id"]),
        "prompt_version": str(loaded_manifest["prompt_version"]),
        "commit_hash": commit_hash,
        "git_dirty": git_dirty,
        "database_target": dict(database_target),
        "scenario_count": len(scenario_ids),
        "repetitions": int(loaded_manifest["repeat"]),
        "cold_start_ms": cold_start_ms,
        "metrics_note": (
            "Token usage and cost are null in fake mode (never fabricated)."
            if mode == "fake"
            else "Costs computed at paid-tier rates from evals/prices.json."
        ),
        "dataset_sha256": str(loaded_manifest["dataset_sha256"]),
        "summary": aggregate_records(ordered),
        "results": ordered,
    }
    return sanitize_result_payload(report)  # type: ignore[no-any-return]
