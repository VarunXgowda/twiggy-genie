# Phase 10 — Step 4: G3 Live Order Tracking in Chat Implementation Report

**Date:** 2026-12-26  
**Scope:** G3 — Live Order Tracking in Chat (`model1.pdf` Sections 2, 10.6, 12, 16, 18)  
**Baseline:** `195 passed, 1 skipped` (backend, post-G2) · `typecheck`/`lint`/`build` green (frontend)  
**Post-G3 Verification:** **`195 passed, 1 skipped, 0 failed`** (backend + PostgreSQL 18.6) · **`5/5 passed`** (Node unit tests) · `typecheck`, `lint`, `next build` green (frontend)

> **Scope Compliance:** Implemented **G3 only**. G1 token streaming, G2 preference memory SQL summary, order simulator (`simulator.py`), MCP tool names/schemas, auth architecture, consent/high-value logic, Phase 9 eval datasets/scoring, `.env`/`.env.neon`, Render/Neon, and Git commits/pushes were **not** modified. Phase 11/12 were **not** started.

---

## 1. Initial Architecture Inspection

Inspected before modifying any file:
- **Backend:** `apps/api/app/api/orders.py` (`GET /api/orders/{order_id}/events`), `apps/api/app/services/order_service.py`, `apps/api/app/simulator.py` (sequential CAS transitions), `apps/api/tests/test_sse_events.py`, `apps/api/tests/test_orders_postgres.py`.
- **Frontend:** `apps/web/components/chat/ChatPane.tsx`, `apps/web/components/confirmation/OrderSuccessCard.tsx`, `apps/web/hooks/useOrderConfirmation.ts`, `apps/web/hooks/useOrderStatus.ts`, `apps/web/lib/sse-client.ts`, `apps/web/lib/api-client.ts`, `apps/web/app/(app)/orders/[id]/page.tsx`.

**Key findings:**
1. **Backend correctness defect in `orders.py`:** `stream_order_events()` checked only `if current.status != last_status:` and emitted a single `order_status` event with `current.status`. If multiple transitions occurred between two polls, intermediate states recorded in `OrderStatusEvent` history were skipped on the SSE stream.
2. **Backend SSE test gap:** `test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close` only asserted `statuses[0] == "PLACED"` and `statuses[-1] == "DELIVERED"`, not exact 5-state uniqueness/ordering.
3. **Frontend gaps:** Chat (`ChatPane.tsx`, `OrderSuccessCard.tsx`) did not subscribe to `GET /api/orders/{order_id}/events`, had no 5-step progress tracker or Cancel button in chat, and `api-client.ts` lacked a `cancelOrder()` helper.
4. **No simulator changes required:** `simulator.py` already advances sequentially hop-by-hop using compare-and-set and `on_conflict_do_nothing`.

---

## 2. G3 Requirement Traceability (`model1.pdf`)

| Requirement | Implementation | Verification |
|---|---|---|
| SSE stream per order (p. 6) | Reused `GET /api/orders/{order_id}/events` (`orders.py`) via `fetch()` + `ReadableStream` (`streamOrderEvents()` in `sse-client.ts`) | `test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close` |
| Each state appears in chat once, in order (p. 6, §18) | Backend emits every unseen `history` status sequentially; frontend `mergeOrderHistory()` deduplicates and orders canonically; `OrderStatusCard` displays each state once with actual backend `at` timestamp | Backend SSE test (`exact 5-state equality` + multi-step catch-up) + `order-tracking.test.mjs` |
| Five-step bar + cancel while allowed (§12, p. 37) | `OrderStatusCard` renders 5-step progress bar (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) + `Cancel order` button enabled strictly when `status ∈ {PLACED, ACCEPTED}` | `order-tracking.test.mjs` + `typecheck`/`lint`/`next build` |

---

## 3. Files Created and Modified

| File | Type | Change Summary |
|---|---|---|
| [orders.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/api/orders.py) | Modified | Fixed `stream_order_events()` to track `emitted_statuses` and yield every newly recorded `OrderStatusEvent` from `current.history` in chronological order (`id ASC`), preventing skipped intermediate states while keeping single-event initial close on already-terminal orders. |
| [test_sse_events.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/tests/test_sse_events.py) | Modified | Tightened `test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close` to assert exact `["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]`, added fast multi-step catch-up no-skip test, and verified `DELIVERED` is never emitted for cancelled orders. |
| [api-client.ts](file:///Users/varungowdag/Documents/Twiggy/apps/web/lib/api-client.ts) | Modified | Added `cancelOrder(orderId, signal)` calling `POST /api/orders/{order_id}/cancel`. |
| [order-tracking.ts](file:///Users/varungowdag/Documents/Twiggy/apps/web/lib/order-tracking.ts) | Created | Pure deterministic lifecycle helpers: `ORDER_LIFECYCLE_STEPS`, `ORDER_STATUS_LABELS`, `isCancellableStatus()`, `isTerminalStatus()`, `getOrderStepIndex()`, `mergeOrderHistory()`, and `getNextReconnectDelayMs()`. |
| [useOrderStatusInChat.ts](file:///Users/varungowdag/Documents/Twiggy/apps/web/hooks/useOrderStatusInChat.ts) | Created | Per-session, multi-order live SSE subscription hook with `AbortController` map, unmount/session-switch isolation, bounded backoff reconnect (`max 3`), `GET /api/orders/{id}` reconciliation, and backend-confirmed `cancelOrder()`. |
| [OrderStatusCard.tsx](file:///Users/varungowdag/Documents/Twiggy/apps/web/components/chat/OrderStatusCard.tsx) | Created | Compact responsive 5-step progress & chronological status-update card using existing design tokens, real timestamps, Live/Reconnecting badges, `/orders/[id]` link, `Cancel order` button, and `Refresh status` fallback. |
| [OrderSuccessCard.tsx](file:///Users/varungowdag/Documents/Twiggy/apps/web/components/confirmation/OrderSuccessCard.tsx) | Modified | Added optional `liveStatus` prop so its badge tracks live SSE status instead of remaining stale at `"PLACED"`. |
| [ChatPane.tsx](file:///Users/varungowdag/Documents/Twiggy/apps/web/components/chat/ChatPane.tsx) | Modified | Wired `useOrderStatusInChat` to `confirmation.placedOrder`, `done.placed_order_id`, and `detail.last_order_id` on session hydration; rendered one independent `OrderStatusCard` per tracked order. |
| [order-tracking.test.mjs](file:///Users/varungowdag/Documents/Twiggy/apps/web/tests/order-tracking.test.mjs) | Created | 5 deterministic Node unit tests verifying canonical 5-state order, labels, cancellable/terminal guards, duplicate/replay deduplication, `CANCELLED` never followed by `DELIVERED`, and bounded exponential backoff. |

---

## 4. Backend SSE Implementation

`GET /api/orders/{order_id}/events` (`apps/api/app/api/orders.py`):
- Authenticates via `get_current_auth` and verifies ownership via `get_order()` **before** opening `StreamingResponse` (`401` unauthenticated, `404` missing/cross-user).
- Emits initial snapshot once and seeds `emitted_statuses = {ev.status for ev in initial_order.history} | {initial_order.status}`. Closes immediately if already terminal (`DELIVERED` / `CANCELLED`).
- On each poll (`ORDER_POLL_INTERVAL_SECONDS = 2.0` default), iterates `current.history` in backend DB order (`id ASC`), emits every unseen status once with `{order_id, status, history: history_up_to_ev}`, and returns immediately upon emitting `DELIVERED` or `CANCELLED`.
- Preserves `: heartbeat\n\n` every `15.0 s`, `Cache-Control: no-cache`, `X-Accel-Buffering: no`, and `request.is_disconnected()` / `CancelledError` cleanup.
- Reuses `get_order()` and existing `simulator.py` unchanged.

---

## 5. Frontend Chat Integration

- **Activation triggers:**
  1. Direct Confirm button (`confirmation.placedOrder`) → `trackOrderSnapshot(order)`.
  2. Conversational `"yes"` turn (`done.placed_order_id`) → `trackOrderById(orderId)`.
  3. Session reload (`detail.last_order_id`) → `trackOrderById(orderId)` (once per `sessionId:orderId`).
- **Transport:** Uses existing `streamOrderEvents()` (`fetch()` + `ReadableStream` with `Authorization: Bearer <token>` header; never `EventSource`).
- **Isolation:** `useOrderStatusInChat` stores separate `AbortController`, timer, reconnect attempt counter, and `TrackedOrderEntry` keyed by `orderId`, and aborts/clears all active streams immediately when `sessionId` changes or the component unmounts.
- **UI design:** Matches existing `Card`, `Badge`, `Button`, and icon primitives; preserves full chat history and responsive mobile layout.

---

## 6. Event Ordering & Deduplication Design

- **Server-side:** `emitted_statuses` set + DB `ORDER BY id ASC` ensures each state is emitted at most once in true transition order, even across multi-step poll catch-up.
- **Client-side:** `mergeOrderHistory()` deduplicates strictly by `status` (preserving the first authoritative backend timestamp), orders forward steps canonically (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`), and stops forward progression at `CANCELLED` (never appending `DELIVERED`).
- **Timestamps:** Displayed strictly from backend `OrderStatusEvent.at` — zero fabricated timestamps or transitions.

---

## 7. Reconnection & Recovery Behaviour

- Bounded exponential backoff (`1 s`, `2 s`, `4 s`; max `3` attempts via `getNextReconnectDelayMs()`).
- Before reopening SSE on reconnect, calls `GET /api/orders/{order_id}` to reconcile authoritative state and any missed transitions.
- Resets attempt counter upon receiving any healthy `order_status` event.
- Stops immediately on `401`, `404`, `DELIVERED`, `CANCELLED`, session switch, or unmount.
- After `3` failed reconnects, shows `"Live updates paused. Use Refresh status to reconcile."` with a manual `Refresh status` button.

---

## 8. Order Ownership & Security

- Bearer token sent only in `Authorization` header (never query string).
- Cross-user `order_id` or unauthenticated calls rejected before SSE opens (`404` / `401`).
- No `confirmation_id`, tokens, or PII added to SSE frames or tracker UI.
- Multiple orders and chat sessions remain strictly isolated via `activeSessionRef` guards and per-order `AbortController` maps.

---

## 9. Cancellation Handling

- Uses existing `POST /api/orders/{order_id}/cancel` (`apiClient.cancelOrder`) and existing backend compare-and-set enforcement (`PLACED` / `ACCEPTED` only).
- `Cancel order` button is rendered/enabled strictly when `status ∈ {PLACED, ACCEPTED}` and disabled while the request is in flight.
- **Never optimistic:** waits for authoritative backend response before updating status to `CANCELLED`, stopping the SSE stream immediately.
- If backend rejects cancellation (e.g. `409 NOT_CANCELLABLE` after racing with simulator), displays the real error message and reconciles current status via `GET /api/orders/{order_id}`.
- Cancelled orders never show `DELIVERED`.

---

## 10. Backend & Frontend Test Results

### Backend (`test_sse_events.py` + full suite)
- `test_order_sse_auth_isolation_progression_heartbeat_and_terminal_close`:
  - `401` unauthenticated, `404` cross-user isolation → **PASS**
  - Exact `["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]` equality (zero skips, zero duplicates) + heartbeat → **PASS**
  - Fast multi-step jump catch-up between polls still emits exact 5-state sequence once each → **PASS**
  - Cancelled order emits `CANCELLED`, closes immediately, never emits `DELIVERED` → **PASS**

### Frontend (`apps/web/tests/order-tracking.test.mjs`)
- `node --test tests/order-tracking.test.mjs` → **`5 passed, 0 failed` (`76.5 ms`)**:
  - `lifecycle steps are in exact canonical 5-state order` → **PASS**
  - `cancellable and terminal state guards match backend rules` → **PASS**
  - `mergeOrderHistory deduplicates duplicate/replayed SSE events and preserves order` → **PASS**
  - `mergeOrderHistory never displays DELIVERED after CANCELLED` → **PASS**
  - `bounded exponential backoff stops after maxAttempts` → **PASS**
- `npm run typecheck` (`tsc --noEmit`) → **PASS**
- `npm run lint` (`eslint .`) → **PASS**
- `npm run build` (`next build`, Next.js `15.5.31`) → **PASS** (`/chat/[id]` compiled cleanly at `16.7 kB`)

---

## 11. Full Regression Results

- `poetry run ruff check .` → `All checks passed!`
- `poetry run ruff format --check .` → `82 files already formatted`
- `poetry run mypy` → `Success: no issues found in 80 source files`
- `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` → **`195 passed, 1 skipped in 22.80s`** (skipped: opt-in `test_live_gemini_smoke_read_only`, `REQUIRE_LIVE_LLM!=1`)

All Phase 0–9, G1 token streaming, and G2 preference memory tests passed unchanged.

---

## 12. Migration Status

**No database migrations created or required.** Uses existing `orders` and `order_status_events` tables unchanged.

---

## 13. Performance Considerations

- One SSE stream per active non-terminal order in the open chat session; terminated immediately upon `DELIVERED`, `CANCELLED`, unmount, or session switch.
- Reuses backend's short per-poll DB session pattern (no long-held connections between polls).
- Bounded client reconnect (`<= 3` attempts) prevents unbounded retry storms.
- Zero extra polling loops in React when SSE is healthy.

---

## 14. Known Limitations

1. **No automated Playwright/browser E2E test executed in this step:** Component wiring, pure lifecycle logic, SSE transport, backend exact 5-state ordering/catch-up, TypeScript compilation, ESLint, and production Next.js build were all verified; interactive browser visual/mobile walkthrough of live transitions remains optional manual verification (note: `OrderStatusCard` uses responsive flex-wrap and 5-segment mobile-friendly progress bar).
2. **Backend polling cadence:** `GET /api/orders/{order_id}/events` polls PostgreSQL every `2.0 s` while a non-terminal order stream is open (existing architecture; no-skip emission fix ensures even fast catch-up emits all 5 states in order).
3. **`/orders/[id]` page unchanged:** Standalone `/orders/[id]` page continues streaming SSE as before; the new inline `Cancel order` button and 5-step bar were scoped to chat (`OrderStatusCard`) as requested (reusing `apiClient.cancelOrder`).
4. **Reload tracks most recent order:** On reload, `ChatPane.tsx` automatically attaches tracking to `detail.last_order_id`; multiple orders placed while the chat remains open are all tracked independently in parallel.

---

## 15. Scope Confirmation & Final Verdict

- **G1, G2, order simulator, MCP schemas, auth, consent/high-value logic, Phase 9 eval datasets/scoring, `.env`/`.env.neon`, Render/Neon, Git commits, Phase 11, Phase 12:** Not modified / not started.
- **Final G3 Verdict:** **`PASS`** (backend exact 5-state + fast catch-up SSE verified on PostgreSQL 18.6, frontend lifecycle/dedup/cancel/backoff unit tests `5/5`, `typecheck`/`lint`/`next build` green, full backend regression `195 passed, 1 skipped`; optional live browser walkthrough noted as unexecuted).

Stopped after completing G3 and writing this report. **Phase 11 and Phase 12 were not started.**
