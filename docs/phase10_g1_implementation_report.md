# Phase 10 — Step 2: G1 True Token Streaming Implementation Report

**Date:** 2026-12-26  
**Scope:** G1 — Genuine incremental assistant-text streaming and readable tool traces (`model1.pdf` Sections 2, 10, 12, 16, 18)  
**Baseline:** `185 passed, 1 skipped` (Phase 9 Step 5E/5F)  
**Post-G1 Verification:** `192 passed, 1 skipped, 0 failed` (backend + PostgreSQL 18.6) · `typecheck`, `lint`, `build` green (frontend)

> **Scope Compliance:** G2 (preference memory) and G3 (live order tracking in chat) were **not** implemented. No database migrations, MCP tool schema changes, evaluation dataset/scoring edits, `.env`/`.env.neon` edits, Render/Neon actions, real Gemini API calls, or Git commits/pushes were performed.

---

## 1. Architecture Changes

Previously, `GeminiProvider.generate()` invoked non-streaming `aio.models.generate_content(...)` and `run_agent_turn()` emitted a single `token` SSE event containing the full reply inside `_finish()` **after** the entire turn finished.

G1 replaces that post-completion emission with genuine incremental streaming across the SSE path while leaving the non-streaming JSON endpoint (`POST /api/chat/sessions/{id}/messages`) and Phase 9 evaluation runner completely unchanged:

```mermaid
flowchart LR
  G["GeminiProvider.generate_stream() / FakeLLMProvider.generate_stream()"] -->|"LLMStreamChunk(text_delta)"| R["generate_stream_with_retry()"]
  R -->|"on_text_delta (no retry after first emitted text)"| S["StreamingTextRedactor"]
  S -->|"event: token (immediate for normal prose; tail-buffered only for split secret prefixes)"| Q["service.stream_chat_message() queue"]
  L["run_agent_turn()"] -->|"tool_start / tool_end / preview / error / done (deduped)"| Q
  Q -->|"fetch() + ReadableStream (Bearer header)"| UI["useChatStream / useChatMessages / MessageBubble / ToolTrace"]
```

Key design decisions:
- **SDK compatibility verified directly (`google-genai==3.12.0`):** `AsyncModels.generate_content_stream` is a coroutine returning an `AsyncIterator[GenerateContentResponse]` (`is_coro_fn=True`, `is_async_gen_fn=False`). It is awaited and iterated chunk-by-chunk under a strict remaining deadline (`request.timeout_seconds`).
- **Thought filtering:** Any Gemini `Part` with `thought=True` is skipped in both `generate()` and `generate_stream()`, preventing internal reasoning from ever reaching users or tool history.
- **Backward-compatible `LLMProvider` protocol:** `LLMProvider.generate()` remains unchanged; streaming is introduced via the additive `StreamingLLMProvider` protocol (`generate_stream()`). `generate_stream_with_retry()` falls back cleanly to `generate_with_retry()` for legacy non-streaming providers.
- **Zero-delay prose + split-secret redaction:** `StreamingTextRedactor` in `apps/api/app/agent/sse.py` emits normal prose chunks immediately and buffers only trailing fragments that could still grow into a known secret prefix (`tg_`, `cnf_`, `AIza`, `sk-`, `Bearer`, `postgres`), capped at `128` characters and flushed before `tool_start` and inside `_finish()`.
- **Exactly-once terminal events:** Both `loop.py` (`finished` guard in `_finish()`) and `service.py` (`saw_done` / `saw_error` guards in `stream_chat_message()`) ensure no duplicate `done` events and no missing terminal `done` event even when an exception occurs outside `run_agent_turn()`.

---

## 2. Files Modified

| File | Change Summary |
|---|---|
| [llm.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/agent/llm.py) | Added `LLMStreamChunk`, `StreamingLLMProvider`, `StreamTextCallback`, `GeminiProvider.generate_stream()`, `FakeLLMProvider.generate_stream()` (with optional `stream_chunk_size` / `stream_delay_seconds`), `generate_stream_with_retry()`. Filtered `part.thought == True` in both streaming and non-streaming parsing. Re-raised `asyncio.CancelledError` cleanly in both methods. |
| [sse.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/agent/sse.py) | Added `StreamingTextRedactor`, `_SECRET_PREFIX_TAIL_RE`, `_SECRET_PREFIX_TARGETS`, and `_could_start_secret()` for incremental chunk-boundary secret scrubbing without delaying normal prose. All existing allowlists and `format_sse_event()` unchanged. |
| [loop.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/agent/loop.py) | Wired streaming path (`on_event is not None`) through `generate_stream_with_retry()` with `StreamingTextRedactor`, tool-interleaving separator (`\n\n` between pre-tool and post-tool prose), `finished` idempotency guard, single fallback `token` emission when `not streamed_any_text`, and persisted assistant text matching concatenated streamed tokens. Non-streaming path (`on_event is None`) unchanged. |
| [service.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/agent/service.py) | Added `saw_done` / `saw_error` guards in `stream_chat_message()` to deduplicate `done` and guarantee a terminal `done` frame after exceptional `error` frames. |
| [ChatErrorState.tsx](file:///Users/varungowdag/Documents/Twiggy/apps/web/components/chat/ChatErrorState.tsx) | Added optional `onSyncHistory` action (`Sync history` button) so users can refresh authoritative history after a dropped stream without auto-replaying non-idempotent POST turns. |
| [ChatPane.tsx](file:///Users/varungowdag/Documents/Twiggy/apps/web/components/chat/ChatPane.tsx) | Added `handleSyncHistory()` calling `reload()` and replacing messages directly via `hydrateFromHistory(fresh.messages)` (zero stale-state race, zero duplicate bubbles). |
| [useChatMessages.ts](file:///Users/varungowdag/Documents/Twiggy/apps/web/hooks/useChatMessages.ts) | Marked any still-`running` `toolTraces` as `completed` inside `finalizeIfStillStreaming()` if a stream terminates without a final `done` frame. |
| [test_agent_llm_unit.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/tests/test_agent_llm_unit.py) | Added 4 unit tests covering multi-chunk Gemini streaming, thought filtering, `function_call` + `thought_signature` preservation, empty/malformed/error/cancellation streaming, and `generate_stream_with_retry` partial-output & `place_order` no-retry safeguards. |
| [test_sse_events.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/tests/test_sse_events.py) | Added 3 tests covering `StreamingTextRedactor` split-secret catching, live HTTP SSE multi-chunk streaming with TTFT-before-done timing proof, tool interleaving, empty stream fallback, mid-stream error preservation, disconnect cleanup, and `stream_chat_message()` duplicate/missing `done` guarantees. |

---

## 3. SSE Event Contract (Backward Compatible)

Existing event names and allowlisted fields are strictly preserved (`confirmation_id` remains stripped from all SSE frames):

| Event | Payload Fields | Ordering Guarantee |
|---|---|---|
| `token` | `{"text": "<chunk>"}` | Emitted incrementally as non-thought text chunks arrive; concatenated chunks equal persisted assistant text. |
| `tool_start` | `{"id": "...", "name": "...", "args": {...}}` | Emitted after any pre-tool streamed text finishes and redactor flushes, before MCP execution. |
| `tool_end` | `{"id": "...", "ok": bool, "ms": float, "data": {...}, "error_code"?: "..."}` | Emitted after MCP execution using strict tool-specific allowlist (`name` stripped on wire). |
| `preview` | `{"total", "expires_at", "high_value", "asked_twice", "cart_version"}` | Emitted after a successful `preview_order` `tool_end` (zero `confirmation_id`). |
| `error` | `{"code": "...", "message": "<safe_message>"}` | Emitted on failure without raw provider/exception text; prior streamed tokens are preserved. |
| `done` | `{"usage": {...}, "consent_state", "awaiting", "stopped_reason", "placed_order_id"}` | Terminal event guaranteed **at most once** and **always present** on server-handled completion or error. |
| `: heartbeat` | SSE comment line | Emitted every `15 s` (`HEARTBEAT_INTERVAL_SECONDS`) while idle. |

---

## 4. Test Cases & Actual Results

### 4.1 New G1 Tests Added (7 tests)

| # | Test | Covers | Result |
|---|---|---|---|
| 1 | `test_gemini_provider_stream_multiple_chunks_and_filters_thoughts` | Multiple chunks, `usage_metadata` (incl. `thinking_tokens`), `thought=True` hidden-reasoning filtering | PASS |
| 2 | `test_gemini_provider_stream_preserves_function_call_and_thought_signature` | Tool-call args + exact `thought_signature` bytes preserved in streaming mode | PASS |
| 3 | `test_gemini_provider_stream_empty_errors_and_cancellation` | Thought-only/empty response (`LLM_INVALID_RESPONSE`), `MALFORMED_FUNCTION_CALL`, secret-safe mid-stream `APIError(503)`, `asyncio.CancelledError` propagation | PASS |
| 4 | `test_generate_stream_with_retry_protects_partial_output_and_order_dispatch` | Retry once before text, **no retry** after partial text emitted, **no retry** when `allow_retry=False` (`place_order` dispatch), legacy non-streaming fallback | PASS |
| 5 | `test_streaming_text_redactor_catches_split_secrets` | Immediate prose emission + split `cnf_`, `tg_`, `Bearer `, `postgres://`, `AIza` redaction across chunk boundaries | PASS |
| 6 | `test_chat_sse_true_incremental_streaming_tool_interleaving_errors_and_no_dup_done` | Real HTTP SSE timing (`done_at - first_token_at >= 0.25 s`), `token → tool_start → tool_end → token… → done`, split-secret redaction, persisted DB parity, empty fallback, mid-stream error preservation, disconnect releasing turn guard | PASS |
| 7 | `test_stream_chat_message_deduplicates_done_and_guarantees_terminal_event` | Duplicate `done` dropped; terminal `done` emitted after `AppError` raised outside `run_agent_turn` | PASS |

### 4.2 Full Verification Commands & Output

- **Backend Lint:** `poetry run ruff check .` → `All checks passed!`
- **Backend Format:** `poetry run ruff format --check .` → `81 files already formatted`
- **Backend Type Check:** `poetry run mypy` → `Success: no issues found in 79 source files`
- **Backend Full Suite (PostgreSQL 18.6):** `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` → **`192 passed, 1 skipped in 21.51s`** (skipped: opt-in `test_live_gemini_smoke_read_only`, `REQUIRE_LIVE_LLM!=1`)
- **Frontend Type Check:** `npm run typecheck` (`tsc --noEmit`) → **PASS** (exit 0)
- **Frontend Lint:** `npm run lint` (`eslint .`) → **PASS** (exit 0)
- **Frontend Build:** `npm run build` (`next build`, Next.js `15.5.31`) → **PASS** (all routes compiled cleanly, exit 0)

---

## 5. Frontend Verification

- Incremental rendering: `useChatMessages.ts` appends each incoming `token` chunk directly (`${msg.text}${chunk}`) while `MessageBubble.tsx` shows the streamed text immediately alongside `<TypingIndicator label="Streaming…" />` until `done`.
- Safe rendering preserved: `MessageBubble.tsx` renders plain text (`whitespace-pre-wrap break-words`) with zero `dangerouslySetInnerHTML`, zero raw HTML, and zero remote images (no Markdown parser dependency added; existing XSS-safe rendering behavior preserved).
- Readable tool traces: `ToolTrace.tsx` keeps collapsed per-call rows with spinner/check/alert state, duration, `errorCode` badge, and expandable allowlisted JSON details, visually separate from assistant text.
- Reconnect / interruption safety: POST chat turns are never auto-retried; mid-stream errors retain partial text, show `errorCode`, and offer `Sync history` (`handleSyncHistory()`) which fetches fresh session history and calls `hydrateFromHistory(fresh.messages)` cleanly without duplicating assistant messages.
- Lingering trace cleanup: `finalizeIfStillStreaming()` transitions any still-`running` trace to `completed` if a stream closes without `done`.

---

## 6. Regression Protection Confirmation

All existing Phase 0–9 regression tests passed unchanged (`192 passed, 1 skipped`):
- All 8 MCP tools and schemas remain unchanged and verified.
- Agent tool-call limit (`8`), repair limit (`1`), and turn timeout (`60 s`) remain unchanged.
- Preview, confirmation, single-use replay protection, high-value (> ₹2,000) second confirmation, and no-premature-order safeguards all passed.
- Allergen (including unknown allergen), diet, open-restaurant, and budget restrictions all passed.
- Existing SSE allowlist and ordering contract tests passed verbatim.
- Phase 9 evaluation artifacts, dataset, scoring, and `PROMPT_VERSION = "1.4.0"` remain untouched.

---

## 7. Known Limitations

- **No live Gemini streaming run yet:** Per instruction, no real Gemini API calls were executed during Step 2; live streaming was verified via deterministic `FakeLLMProvider` and fake-SDK unit tests matching the inspected `google-genai==3.12.0` `AsyncModels.generate_content_stream` signature. A single opt-in live TTFT check can be run when authorized.
- **Plain-text chat bubbles:** `MessageBubble.tsx` intentionally uses plain-text rendering rather than a Markdown parser (preserves existing behavior and avoids new dependencies/XSS risk).
- **Historical tool traces:** Persisted `chat_messages` responses do not rehydrate past turns' `ToolTrace` UI rows across page reloads; traces display live during streaming turns.
- **G2 and G3 still pending:** Intentionally excluded from this step.

---

## 8. G1 Acceptance Verdict

**Verdict: `PASS` (verified offline & over real local HTTP SSE + PostgreSQL 18.6; optional live Gemini TTFT check pending user approval).**

- Genuine incremental text streaming implemented end-to-end (`generate_content_stream` → `StreamingTextRedactor` → `token` SSE → incremental React rendering).
- First token verified to arrive strictly before turn completion (`done_at - first_token_at >= 0.25 s` over real HTTP SSE).
- Tool calls, sanitized results, previews, errors, and deduplicated terminal `done` events preserve exact ordering.
- Backend (`192 passed, 1 skipped`), `ruff`, `mypy`, and frontend (`typecheck`, `lint`, `next build`) all green.

Stopped after completing G1. Ready for review before starting **G2**.
