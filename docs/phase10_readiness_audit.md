# Twiggy Genie — Phase 10, Step 1: Good-to-Have Features Readiness Audit

**Audit Date:** 2026-12-26  
**Audit Type:** Strictly READ-ONLY inspection against authoritative `model1.pdf`  
**Repository:** `/Users/varungowdag/Documents/Twiggy`  
**Baseline Commit:** `66cb1fd` (Phases 7–9 + `docs/phase9_final_evaluation_report.md` present in working tree, uncommitted)  
**Authoritative Spec:** `model1.pdf` (Sections 2, 10, 11, 12, 16, 17, 18)

> **Scope & Preservation Statement:** No Python, TypeScript, SQL, configuration, `.env`, `.env.neon`, prompt (`v1.4.0`), dataset, scoring, Render, Neon, or Git state was modified during this audit. No Gemini API calls, evaluations, migrations, or dependency changes were executed.

---

## 1. Executive Summary

Twiggy Genie has completed Phases 0–9 and is ready to plan and implement Phase 10 (Good-to-Have requirements **G1**, **G2**, **G3**). None of the three Phase 10 requirements are fully `IMPLEMENTED AND VERIFIED` yet:

| ID | Feature | Current Status | Summary |
|---|---|---|---|
| **G1** | Streaming replies and readable tool traces | **PARTIALLY IMPLEMENTED** | SSE transport, heartbeats, disconnect cleanup, allowlisted `tool_start`/`tool_end`/`preview`/`done`/`error` events, and expandable `ToolTrace` UI are implemented and verified. **Gap:** `GeminiProvider.generate()` uses non-streaming `generate_content()`, and `loop.py` emits a **single** `token` event only **after** the entire turn finishes (`_finish()`). The blueprint's *"First token shown before the turn ends"* criterion is **not** met. |
| **G2** | Preference memory from past orders | **NOT IMPLEMENTED** | `orders` and `order_items` tables exist and store `DELIVERED` / `CANCELLED` statuses, and `list_orders()` returns recent orders regardless of status. **Gap:** Zero SQL aggregation of `DELIVERED`-only orders, zero top dishes/restaurants summary, and zero preference-memory data passed into `ProfilePromptContext` or `build_system_prompt()`. |
| **G3** | Live order status in chat via SSE or WebSocket | **PARTIALLY IMPLEMENTED** | Backend `GET /api/orders/{order_id}/events` SSE endpoint and sequential CAS simulator are implemented, and `/orders/[id]` consumes it outside chat. **Gaps:** (1) Chat view (`ChatPane.tsx`, `useChatMessages.ts`, `sse-client.ts`, `OrderSuccessCard.tsx`) does **not** subscribe to order SSE or display live status transitions inside chat; (2) no five-step `OrderTracker` bar or cancel button in chat (or `/orders/[id]`); (3) backend poll loop can skip intermediate statuses if multiple steps elapse between polls, and the SSE test does not assert exact 5-state `[PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED]` equality with zero duplicates. |

**Overall Verdict:** **Ready for Phase 10 implementation** in scoped steps starting with **G1 → G2 → G3** (Section 10 documents the minor ordering nuance between `model1.pdf` Section 16 and Section 18).

---

## 2. Exact Phase 10 Requirements from `model1.pdf`

### 2.1 Requirement Traceability (Section 2, pp. 4–6)

| ID | Requirement | Category | Rubric Area | Implementation | Test | Acceptance Criterion |
|---|---|---|---|---|---|---|
| **G1** | Streaming replies, readable tool trace | UX | Agent, Engineering | SSE events for text and tools | Event-order test | First token shown before the turn ends |
| **G2** | Preference memory from past orders | Personalisation | Agent | SQL summary of delivered orders, passed as data | Seeded history test | "Usual" still passes all guardrails |
| **G3** | Live order status in chat via SSE or WebSocket | Realtime | Commerce, Agent | SSE stream per order | Lifecycle test | Each state appears in chat once, in order |

### 2.2 Supporting Specifications in `model1.pdf`

- **Section 10.6 (Capabilities, p. 33):**
  - *Preferences:* "read the profile each turn. G2 adds a summary of the top delivered dishes and restaurants."
  - *Tracking:* "`track_order` ; the UI also subscribes to status events."
- **Section 12 (Frontend specification, pp. 37–38):**
  - Layout: `SidePanel → CartPanel, OrderTracker`
  - `Tool trace`: "Collapsed line per call: tool, summary, duration, success or error code; expands to JSON"
  - `Order tracker`: "Five-step bar from SSE; cancel button while allowed"
  - Streaming events listed on p. 37: `token`, `tool_start`, `tool_end`, `preview`, `order_status`, `error`, `done`
  - Transport: "Read the stream with `fetch`, since `EventSource` cannot send a bearer header. Send a heartbeat comment every 15 s."
  - Rendering note: "Render model text as sanitised Markdown with no raw HTML or remote images."
  - *Intentional security refinement already adopted in Phase 8 Step 2A:* `model1.pdf` p. 37 illustrates `confirmation_id` inside `event: preview`, whereas this repository deliberately strips `confirmation_id` from all SSE frames (`preview` and `tool_end.data`) so confirmation IDs remain strictly server-side.
- **Section 16 (Phase 10 roadmap, p. 47):**
  - Objective: "finish G1 traces, G2 memory, G3 pushed status. Needs: Phases 8–9."
  - Done: "each demonstrated live and evals re-run without regression."
  - Mistake to avoid: "memory that suggests a now-unsafe dish."
- **Section 18 (Bonus features / priority note, p. 49):**
  - Explicitly clarifies: "Preference memory and live tracking are Good-to-have (G2, G3), not bonus."
  - Priority table lists: `1. Live tracking (G3)` ("Status messages in chat"), `2. Preference memory (G2)` ('"Your usual from X?" after safety checks'), before bonus items B1–B4.

---

## 3. G1 Implementation Audit — Streaming Replies and Readable Tool Traces

**Status: `PARTIALLY IMPLEMENTED`**

### 3.1 What Already Exists

- **Backend SSE endpoint:** `POST /api/chat/sessions/{session_id}/messages/stream` in `apps/api/app/api/chat.py`.
- **Incremental event streaming pipeline:** `stream_chat_message()` in `apps/api/app/agent/service.py` pumps emitted events via `asyncio.Queue`, emits `: heartbeat\n\n` every `HEARTBEAT_INTERVAL_SECONDS = 15.0`, sets `Cache-Control: no-cache`, `Connection: keep-alive`, and `X-Accel-Buffering: no`, and cleans up the session turn guard on disconnect.
- **Strict allowlist serialization:** `apps/api/app/agent/sse.py` defines recursive allowlists for all 8 MCP tools' `tool_start.args` and `tool_end.data`, scrubs secret-like patterns (`tg_`, `cnf_`, `AIza`, `sk-`, `Bearer`, `postgres://`), and maps errors to stable user-safe messages (`_SAFE_ERROR_MESSAGES`).
- **Frontend SSE client:** `apps/web/lib/sse-client.ts` uses `fetch()` + `ReadableStream` (Bearer token in `Authorization` header only; no `EventSource`), handles arbitrary chunk splits, CRLF, multi-line `data:`, and heartbeat comments via `createSseFrameParser()`.
- **Frontend chat streaming state:** `apps/web/hooks/useChatStream.ts` and `apps/web/hooks/useChatMessages.ts` append `token` chunks progressively (`${msg.text}${chunk}`), create `tool_start` rows immediately while running, update them on `tool_end` with `durationMs`, `errorCode`, and `safeResultMeta`, and keep safe error banners without auto-retrying non-idempotent POST turns.
- **Readable Tool Trace UI:** `apps/web/components/chat/ToolTrace.tsx` displays collapsed per-call rows with spinner/check/alert icon, summary text, `errorCode` badge, and expandable JSON-like details (`tool`, `filters`, `summary`), visually distinct from assistant text bubbles in `apps/web/components/chat/MessageBubble.tsx`.
- **Safe text rendering:** `MessageBubble.tsx` renders `message.text` as plain text (`whitespace-pre-wrap break-words`), avoiding raw HTML / XSS.

### 3.2 Critical Gap Blocking G1

- **No true token-by-token LLM streaming:**
  - `apps/api/app/agent/llm.py:467–479` (`GeminiProvider.generate()`) invokes `self._client.aio.models.generate_content(...)`, which awaits the full model response before returning.
  - `apps/api/app/agent/loop.py:759` emits `await _emit("token", {"text": safe_reply})` **once** inside `_finish()`, strictly **after** the entire LLM turn and message persistence complete.
  - Consequently, `tool_start`, `tool_end`, and `preview` stream incrementally during the turn, **but assistant text does not emit its first token before the turn ends.**

### 3.3 Minor Secondary Gaps

- `LLMProvider` protocol (`apps/api/app/agent/llm.py`) has no streaming method (e.g., `generate_stream()`) or `FakeLLMProvider` chunked-text support for event-order/TTFT verification.
- `MessageBubble.tsx` shows plain text rather than sanitized Markdown (optional polish; current plain text is XSS-safe).
- `useChatMessages.ts` hydrates persisted messages with `toolTraces: []` because `chat_messages` history responses do not rehydrate historical tool trace UI entries on page reload (worth documenting clearly as live-turn trace vs persisted trace).
- No live browser latency/TTFT evidence yet proving `first_token_time < turn_end_time` with Gemini.

---

## 4. G2 Implementation Audit — Preference Memory from Past Orders

**Status: `NOT IMPLEMENTED`**

### 4.1 What Already Exists

- **Database schema ready:** `orders` and `order_items` tables exist in PostgreSQL (`apps/api/app/db/models.py`), storing `user_id`, `restaurant_id`, `status` (including `DELIVERED` and `CANCELLED`), `placed_at`, `dish_id`, `name`, `unit_price`, and `quantity`.
- **History reader exists:** `list_orders()` in `apps/api/app/services/order_service.py` returns the authenticated user's recent orders newest-first (all statuses, advancing overdue states).
- **Safe prompt container exists:** `ProfilePromptContext` and `build_system_prompt()` in `apps/api/app/agent/prompt.py` serialize bounded, control-char-sanitized profile and state JSON while excluding restaurant descriptions, secrets, confirmation IDs, and historical free text.

### 4.2 What Is Completely Missing

- **Zero preference-memory SQL query:** No query aggregates `Order.status == "DELIVERED"` orders (excluding `CANCELLED` and in-flight orders) to compute top delivered dishes and restaurants with counts / recency.
- **Zero prompt integration:** `ProfilePromptContext`, `build_system_prompt()`, and `run_agent_turn()` do not accept or inject any preference-memory summary as untrusted read-only structured data.
- **Zero prompt version update or instruction for `"usual"`:** `PROMPT_VERSION` is still `"1.4.0"` with no G2 instruction describing how to use past delivered-order preferences safely (i.e., always re-checking live catalogue/open status, diet, allergens, unknown allergens, and budget via MCP tools).
- **Zero preference-memory tests:** No seeded-history unit/integration test verifies that:
  1. `CANCELLED` / non-`DELIVERED` orders are excluded,
  2. User B never sees User A's preference memory,
  3. A previously delivered dish that later violates an updated allergen/diet, closes, or exceeds budget is rejected / filtered out instead of suggested as safe or added.

---

## 5. G3 Implementation Audit — Live Order Status in Chat

**Status: `PARTIALLY IMPLEMENTED`**

### 5.1 What Already Exists

- **Backend SSE endpoint:** `GET /api/orders/{order_id}/events` in `apps/api/app/api/orders.py`:
  - Authenticates and verifies ownership (`401` unauthenticated, `404` missing/cross-user) **before** opening the SSE stream.
  - Emits initial `order_status` event immediately with `{order_id, status, history}`.
  - Closes immediately if initial status is terminal (`DELIVERED` or `CANCELLED`).
  - Polls `get_order()` every `ORDER_POLL_INTERVAL_SECONDS = 2.0` (`apps/api/app/agent/sse.py:19`) using a fresh short-lived DB session per poll.
  - Advances overdue states sequentially hop-by-hop via compare-and-set in `apps/api/app/simulator.py` (`NEXT_ORDER_STATUS`, `advance_order_if_due()`, `on_conflict_do_nothing` on `(order_id, status)`).
  - Emits `order_status` whenever `current.status != last_status`, emits `: heartbeat\n\n` every `HEARTBEAT_INTERVAL_SECONDS = 15.0` (`apps/api/app/agent/sse.py:18`), and closes on terminal status.
- **Standalone order tracking page:** `apps/web/app/(app)/orders/[id]/page.tsx` uses `apps/web/hooks/useOrderStatus.ts` and `streamOrderEvents()` in `apps/web/lib/sse-client.ts:319–425` to stream live updates outside chat.

### 5.2 Gaps Blocking G3

1. **Not wired into chat:**
   - `KNOWN_SSE_EVENTS` in `apps/web/lib/sse-client.ts:17–24` contains only `token`, `tool_start`, `tool_end`, `preview`, `error`, `done` — it excludes `order_status`.
   - `apps/web/lib/sse-types.ts`, `apps/web/hooks/useChatMessages.ts`, and `apps/web/components/chat/ChatPane.tsx` contain zero handling for live `order_status` events or in-chat lifecycle messages (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`).
   - `apps/web/components/confirmation/OrderSuccessCard.tsx` shows only a static `order.status` badge and a `<Link href="/orders/[id]">` button (`Track order`).
2. **Missing five-step `OrderTracker` & cancel action:**
   - `apps/web/components/shell/AppShell.tsx` mounts `CartPanel` directly (note `apps/web/components/shell/SidePanel.tsx` is an unused Phase 8 Step 3 stub). There is no `OrderTracker` five-step progress bar in `/chat/[id]`.
   - Neither `/chat/[id]` nor `apps/web/app/(app)/orders/[id]/page.tsx` renders a five-step progress bar or a Cancel button while status is `PLACED` or `ACCEPTED`.
3. **Backend intermediate-state skip edge case:**
   - `apps/api/app/api/orders.py:178–182` only checks `if current.status != last_status:` and yields a single `order_status` frame with `current.status`. If `sim_step_seconds` is shorter than `poll_seconds` or a poll experiences lag/DB wakeup delay, intermediate transitions written to `history` by `advance_order_if_due()` are skipped in the emitted SSE event sequence. (The frontend can either deduplicate/replay from `history` in order, or the backend can emit each newly appended `history` state in order — preferably both for strong guarantees.)
4. **No SSE reconnect on transient drop:**
   - `useOrderStatus.ts` catches stream errors silently and falls back to the last verified state with a manual `Refresh` button (`reload()`). For a read-only `GET /api/orders/{id}/events` SSE stream, bounded reconnection with backoff and duplicate suppression is safe and desirable.
5. **Incomplete SSE lifecycle test assertion:**
   - `apps/api/tests/test_sse_events.py:576` (`test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close`) only asserts `statuses[0] == "PLACED"` and `statuses[-1] == "DELIVERED"`, **not** exact equality `statuses == ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]` with zero duplicates.
   - Note: `apps/api/tests/test_orders_postgres.py:488` (`test_order_lifecycle_cancellation_isolation_and_race`) does assert all 5 states in order on `view.history`, but at the service layer rather than over SSE or in chat UI.

---

## 6. Existing Tests and Evidence

From the latest verified repository baseline (Phase 9 Step 5E/5F; **not re-run during this read-only audit**):

- **Full backend test suite:** `185 passed, 1 skipped, 0 failed` (`REQUIRE_POSTGRES_TESTS=1 poetry run pytest`), Ruff clean, `85` files formatted, strict `mypy` clean (`81` source files).
- **Phase 9 live evaluation baseline (Step 5 + Step 5F):**
  - Step 5 (`eval_live_20261226T090533Z_7f466c`, `gemini-3.5-flash-lite`, prompt `v1.4.0`): `115/120` automated (`95.83%`), `118/120` offline re-scored after Step 5D (`98.33%`), `0` safety/consent violations.
  - Step 5F (`eval_live_20261226T095609Z_b71bda`, `I11, I18, I25, I32, I39 × 3`): `15/15` (`100%`).
  - Documented in `docs/phase9_final_evaluation_report.md`.
- **Directly relevant existing tests inspected in this audit:**
  - `apps/api/tests/test_sse_events.py`:
    - `test_sse_allowlist_for_all_eight_tools_and_unknown_fields` (line 202) — verifies strict allowlist redaction for all 8 tools and unknown field stripping.
    - `test_chat_sse_auth_isolation_events_ordering_error_heartbeat_and_redaction` (line 423) — verifies `401`/`404`, exact event sequence `["tool_start", "tool_end", "tool_start", "tool_end", "preview", "token", "done"]`, no `cnf_`/`confirmation_id`/token leakage, error event, heartbeat, and disconnect cleanup. **Does not test multi-chunk `token` streaming before turn completion.**
    - `test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close` (line 576) — verifies `401`/`404`, heartbeat, `PLACED` first, `DELIVERED` last, and immediate `CANCELLED` close. **Does not assert exact 5-state sequence with zero duplicates.**
  - `apps/api/tests/test_orders_postgres.py`:
    - `test_order_lifecycle_cancellation_isolation_and_race` (line 488) — verifies exact 5-state `view.history` (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`), cancellation rules, isolation, and cancel-vs-simulator CAS race.

---

## 7. Missing Functionality

### G1 Missing Work
1. Streaming method on `LLMProvider` (`generate_stream()`) and `GeminiProvider` using `aio.models.generate_content_stream(...)` (emitting text chunks safely as they arrive while still collecting tool calls, usage metadata, finish reason, and `thought_signature` bytes).
2. `FakeLLMProvider` chunked streaming support for deterministic multi-token tests.
3. Update `apps/api/app/agent/loop.py` to emit incremental `token` events during final-answer generation (never streaming tool-call JSON fragments as user text, and never committing unsafe/unredacted partial secrets).
4. Add unit/integration tests proving: (a) multiple `token` events arrive **before** `done`, (b) first token timestamp precedes turn completion, (c) concatenated streamed text matches persisted assistant message text, (d) tool-call turns still obey strict ordering (`tool_start → tool_end → preview → token… → done`), and (e) secret scrubbing works across chunk boundaries (or buffers minimally where needed).
5. Optional UX polish: persist/rehydrate safe summary metadata for tool traces on reload (if desired), and confirm whether sanitized Markdown rendering is worth adding without weakening CSP/XSS guarantees.

### G2 Missing Work
1. Backend service query (e.g., `get_user_preference_memory(session, user_id=...)` in `order_service.py` or a dedicated module) aggregating strictly `Order.status == "DELIVERED"` orders (e.g., top 3–5 delivered dishes and top 3 restaurants, with order counts and `last_ordered_at`), bounded length, zero restaurant descriptions, zero free text beyond sanitized dish/restaurant names.
2. Add optional `preference_memory` field to `ProfilePromptContext` / `build_system_prompt()` in `apps/api/app/agent/prompt.py` (with `PROMPT_VERSION` bump, e.g., `1.5.0`) marked strictly as untrusted read-only preference data.
3. Pass computed preference summary from `apps/api/app/agent/service.py` (and chat endpoint orchestration) into `run_agent_turn()`.
4. Keep every `"usual"` recommendation and add/preview/place flow going through live MCP tools (`search_restaurants` / `get_menu` / `add_to_cart` / `preview_order` / `place_order`) and existing policy + consent gates.
5. Add seeded-history PostgreSQL tests verifying: delivered-only inclusion, cancelled/pending exclusion, two-user isolation, updated-allergen blocking, closed-restaurant blocking, budget-cap blocking, and prompt sanitization/injection safety.
6. Re-run Phase 9 evaluation suite (or targeted regression) after bumping `PROMPT_VERSION` to verify zero regression.

### G3 Missing Work
1. Backend `stream_order_events()` improvement (`apps/api/app/api/orders.py`): track emitted statuses in order and yield every newly appended status from `view.history` (not just `current.status`), preventing skipped intermediate states if multiple transitions occur between polls.
2. Tighten `test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close` to assert exact `["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]` equality with zero duplicates (and verify cancellation stops further transitions cleanly).
3. Frontend in-chat live tracking:
   - Add `order_status` event support where appropriate (keeping chat SSE allowlist separate from order SSE stream so tokens/concerns stay clean, OR using `streamOrderEvents()` keyed by placed `order_id`).
   - Subscribe in chat (`ChatPane.tsx` / dedicated hook) whenever an order is placed (`confirmation.placedOrder` or `done.placed_order_id`, and optionally active non-terminal order on reload) and append each distinct lifecycle transition **once, in order** as a status message/card inside the chat thread.
   - Deduplicate strictly by `(order_id, status)` so reconnects never produce duplicate chat status entries.
   - Add bounded auto-reconnect with backoff on transient drop for read-only `GET /api/orders/{id}/events` (stop on `401`, `404`, `DELIVERED`, or `CANCELLED`).
4. Add a compact five-step `OrderTracker` bar (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) plus Cancel button (enabled strictly when `status ∈ {PLACED, ACCEPTED}` and calling `POST /api/orders/{id}/cancel` with proper error/race handling) in chat and/or `/orders/[id]`.
5. Clean up or clearly mark unused legacy `apps/web/components/shell/SidePanel.tsx` if replaced by `OrderTracker` inside the right rail or chat.
6. Add frontend/E2E lifecycle test verifying each of the 5 states appears in chat once, in order, and cancellation halts updates.

---

## 8. Security and Safety Implications

- **G1 (Token Streaming):**
  - *Chunk-boundary secret redaction:* Regex redaction applied chunk-by-chunk can miss secrets split across chunks (e.g., `cnf_` + `abc123`). Use a small rolling tail buffer or redact structured values server-side; continue stripping `confirmation_id` from all SSE payloads.
  - *Tool calls vs prose:* Do not emit partial function-call payloads as `token` text; emit `tool_start`/`tool_end` only via existing allowlist serializers.
  - *Error & provider safety:* Keep `place_order` strictly no-auto-retry; do not retry a streaming call after partial tokens or a tool dispatch has already occurred without explicit safe boundaries.
  - *XSS/CSP:* If sanitized Markdown is ever added, enforce no raw HTML, no remote images, and maintain existing Next.js CSP.
- **G2 (Preference Memory):**
  - *Prompt injection:* Past dish/restaurant names must be passed through `sanitize_untrusted_text()`, bounded in count and length, placed in a structured data block, and exclude `description` and historical free text.
  - *Stale/unsafe "usual" trap (`model1.pdf` p. 47):* Never trust a past delivered order as proof a dish is currently safe, open, or affordable. Profile diet, allergens (including unknown allergens), restaurant `is_open`, and budget may have changed since delivery. All policy checks remain strictly server-side at `add_to_cart`, `preview_order`, and `place_order`.
  - *Cross-user isolation:* Query must filter strictly `Order.user_id == auth.user_id` and `Order.status == "DELIVERED"`; never leak another user's history or cancelled orders.
  - *Consent gate:* `"Get me my usual"` must never bypass `preview_order` + explicit user consent (or second confirmation > ₹2,000).
- **G3 (Live Order Tracking):**
  - *Auth & IDOR:* Keep `401` unauth and `404` cross-user checks **before** opening `StreamingResponse`. Continue using `fetch()` + `ReadableStream` with Bearer header (never put tokens in query strings for `EventSource`).
  - *Terminal/cancel safety:* Cancellation must remain CAS-enforced (`PLACED` / `ACCEPTED` only) in `order_service.cancel_order()`, never assumed solely from UI state.
  - *Proxy buffering:* Keep `X-Accel-Buffering: no`, `Cache-Control: no-cache`, and 15 s heartbeats so Render/reverse proxies do not buffer or kill idle streams.
  - *Database load on Neon free tier:* Remember `GET /api/orders/{id}/events` polls PostgreSQL every 2 s per active stream; cap/clean up abandoned connections promptly via `request.is_disconnected()` and `AbortController` on unmount.

---

## 9. Dependencies and Implementation Risks

| Risk / Dependency | Affected | Impact | Mitigation |
|---|---|---|---|
| `google-genai==3.12.0` async streaming API (`generate_content_stream`) behavior with `function_call`, `thought_signature`, and `usage_metadata` | G1 | High | Inspect installed SDK signature before coding; preserve exact `thought_signature` bytes and handle mixed text+tool-call chunks safely; keep non-streaming fallback only if explicitly documented (do not silently drop streaming). |
| Chunk-boundary redaction & streaming tests vs existing `test_chat_sse_*` exact-order assertion | G1 | Medium | Test both single-chunk and multi-chunk `token` streams; ensure `tool_start`/`tool_end`/`preview` ordering remains intact. |
| Gemini prompt regression after bumping `PROMPT_VERSION` to `1.5.0` | G2 | Medium | Keep G2 instructions minimal and data-only; omit `preference_memory` field when user has no delivered orders (zero token overhead for new/eval users); re-run Phase 9 eval check after change. |
| Live Gemini API quota / latency variability (`gemini-3.8-flash` vs `gemini-3.5-flash-lite`) | G1, G2 | Medium | Use `FakeLLMProvider` for deterministic CI tests; run targeted live verification with `gemini-3.5-flash-lite` override while keeping `.env` default `gemini-3.8-flash` unchanged. |
| Render cold starts / proxy buffering / Neon pooled connection churn under 2 s SSE polling | G3 | Medium | Keep short per-poll sessions, 15 s heartbeats, `X-Accel-Buffering: no`, and bounded client reconnects with terminal close. |
| Duplicate status messages on reconnect or missed intermediate statuses when `sim_step_seconds` is small | G3 | Low–Medium | Emit every new `history` row in order on backend **and** deduplicate by `(order_id, status)` in chat UI. |
| Uncommitted local working tree (`66cb1fd` → Phases 7–9) | All | Low | Consider committing/checkpointing Phases 7–9 before or separately from Phase 10 edits (only when user explicitly approves). |

---

## 10. Recommended Implementation Order

Following the requested Phase 10 roadmap sequence (**`G1 → G2 → G3`**):

1. **G1 — True Token Streaming & Readable Tool Traces** (backend `llm.py` + `loop.py` streaming + unit/integration tests + live TTFT check).
   - *Why first:* Completes the core chat SSE contract before adding G2 prompt data or G3 chat lifecycle messages; establishes exact multi-chunk event ordering and redaction tests.
2. **G2 — Delivered-Order Preference Memory** (SQL aggregation + `ProfilePromptContext` + `prompt.py` `v1.5.0` + seeded-history guardrail tests + eval regression check).
   - *Why second:* Small, isolated backend + prompt enhancement with zero schema migration; re-running Phase 9 evals right after G2 verifies no regression in clarification, refusal, or consent behavior.
3. **G3 — Live Order Tracking in Chat** (backend no-skip history emission + exact 5-state SSE test + frontend in-chat `order_status` subscription + deduplication + reconnect + 5-step `OrderTracker` & cancel button + E2E lifecycle check).
   - *Why third:* Purely additive UI/SSE wiring on top of stable chat streaming and order services; easy to demo end-to-end as the capstone Phase 10 live verification.

> **Blueprint Ordering Note:** `model1.pdf` Section 16 (p. 47) and this audit follow `G1 → G2 → G3`. Note that `model1.pdf` Section 18's priority table (p. 49) lists `1. Live tracking (G3)` ahead of `2. Preference memory (G2)` when maximizing bonus/demo credit under time pressure (assuming G1 is already finished). If demo schedule becomes tight after G1, swapping `G3` ahead of `G2` is safe because G2 and G3 are independent.

---

## 11. Acceptance Criteria for Each Feature

### G1 Acceptance Criteria
- `GeminiProvider` streams assistant text chunks incrementally via `generate_content_stream` while preserving `function_call`, `thought_signature` bytes, and `usage_metadata`.
- First `token` SSE event is emitted **before** the turn ends (`done` event), verified by automated event-order + timing tests and one live streaming check.
- Concatenated streamed `token` chunks match the persisted `chat_messages` assistant text.
- Tool-call traces remain readable, collapsed-by-default expandable rows (`ToolTrace`), visually distinct from prose, using strict allowlists with zero secret or `confirmation_id` leakage (including across chunk boundaries).
- Existing `POST /api/chat/sessions/{id}/messages` JSON endpoint continues working unchanged.
- All existing SSE tests, auth/isolation tests, and Phase 9 evals pass without regression.

### G2 Acceptance Criteria
- SQL summary reads **only** `Order.status == "DELIVERED"` rows scoped to `auth.user_id` (excludes `CANCELLED`, in-flight, and other users' orders).
- Summary contains bounded top delivered dishes and restaurants (no descriptions, no secrets, no raw IDs beyond safe catalog references, control-char sanitized) and is injected into `build_system_prompt()` strictly as data.
- Users with zero delivered orders receive an empty/omitted memory summary (zero extra prompt noise).
- Seeded-history tests prove that a previously delivered dish which now violates updated allergens (including unknown allergens), diet, restaurant closure, or budget is **blocked/re-filtered** by server-side policy and never auto-added or placed without explicit consent.
- Two-user isolation test confirms User B never sees User A's preference memory.
- Targeted/full eval re-run confirms zero regression vs Phase 9 baseline.

### G3 Acceptance Criteria
- `GET /api/orders/{order_id}/events` emits each lifecycle state (`PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `DELIVERED`) in exact sequential order without skipping intermediates or duplicating states, and closes on `DELIVERED` or `CANCELLED`.
- Placing an order from chat subscribes the chat UI to `GET /api/orders/{order_id}/events` (Bearer header via `fetch()`; never query params) and appends each status transition **once, in order** in the chat thread.
- A five-step progress bar (`OrderTracker`) reflects live status, and a Cancel button is shown/enabled only while status is `PLACED` or `ACCEPTED` (calling `POST /api/orders/{id}/cancel` with authoritative error handling).
- Transient stream drops reconnect cleanly with bounded backoff and `(order_id, status)` deduplication; `401`/`404` and terminal states stop reconnecting.
- Automated SSE lifecycle test asserts exact `["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]` equality with zero duplicates, plus `CANCELLED` termination and cross-user `404` isolation.

---

## 12. Final Readiness Verdict

**Verdict: READY FOR PHASE 10 IMPLEMENTATION (`NOT YET COMPLETE`)**

- **G1:** `PARTIALLY IMPLEMENTED` — core SSE & `ToolTrace` foundation exists; true incremental LLM token streaming is missing.
- **G2:** `NOT IMPLEMENTED` — DB tables exist; delivered-order SQL summary, prompt data injection, and safety tests are missing.
- **G3:** `PARTIALLY IMPLEMENTED` — backend order SSE & standalone `/orders/[id]` stream exist; in-chat live tracking, 5-step `OrderTracker`, cancel UI, no-skip history emission, reconnect handling, and exact 5-state SSE test assertion are missing.

**Database/Migration Impact:** **None expected** — all three features build cleanly on existing PostgreSQL tables (`orders`, `order_items`, `order_status_events`, `chat_sessions`, `chat_messages`).  
**Recommended Next Step:** Approve implementation plan and start with **Phase 10, Step 2 (G1 — True Token Streaming & Verification)**.
