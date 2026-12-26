# Phase 10 — Step 3: G2 Preference Memory Implementation Report

**Date:** 2026-12-26  
**Scope:** G2 — Preference Memory from Past Orders (`model1.pdf` Sections 2, 10.6, 11, 16, 17, 18)  
**Baseline:** `192 passed, 1 skipped` (after Phase 10 Step 2 / G1)  
**Post-G2 Verification:** **`195 passed, 1 skipped, 0 failed`** (`REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs`) · `ruff`, `format`, `mypy` clean

> **Scope Compliance:** Implemented **G2 only**. G3 (live order tracking in chat), order simulator, MCP tool names/schemas, auth architecture, consent logic, `PROMPT_VERSION` (`"1.4.0"`), Phase 9 evaluation datasets/scoring, frontend UI, `.env`/`.env.neon`, Render/Neon, and Git commits/pushes were **not** modified.

---

## 1. Initial Architecture Inspection

Inspected before editing:
- `apps/api/app/db/models.py` (`Order`, `OrderItem`, `Restaurant`, `Dish`, existing indexes & FKs)
- `apps/api/app/services/order_service.py` (history/tracking/cancellation service)
- `apps/api/app/agent/prompt.py` (`PROMPT_VERSION = "1.4.0"`, `ProfilePromptContext`, `build_system_prompt()`)
- `apps/api/app/agent/service.py` (`_load_profile_context()`, called once per chat turn)
- `apps/api/app/agent/loop.py` (`build_system_prompt()` call site)
- `apps/api/tests/test_agent_state_prompt_unit.py` and `apps/api/tests/test_agent_loop_postgres.py` (confirmed both assert `PROMPT_VERSION == "1.4.0"`)
- `apps/api/app/services/cart_service.py` and `apps/api/app/services/checkout_service.py` (confirmed exact error codes: `RESTAURANT_CLOSED`, `DIET_BLOCKED`, `ALLERGEN_BLOCKED`, `ALLERGEN_UNVERIFIABLE`, `BUDGET_EXCEEDED`, `HIGH_VALUE_CONFIRMATION_REQUIRED`)

**Key finding:** Existing PostgreSQL tables already contain every required column, FK, and index (`ix_orders_user_id_placed_at (user_id, placed_at DESC)`). **No migration or new table was needed.**

---

## 2. G2 Requirement Traceability (`model1.pdf`)

| Requirement | Implementation | Evidence |
|---|---|---|
| SQL summary of delivered orders, passed as data (p. 6, §10.6) | `get_user_preference_memory()` in `order_service.py` + `serialize_preference_memory()` in `prompt.py` | `test_preference_memory_aggregation_status_filtering_and_isolation` |
| Seeded history test (p. 6) | Synthetic catalog + multi-status seeded orders in `test_preference_memory_postgres.py` | Passed on PostgreSQL 18.6 |
| `"Usual"` still passes all guardrails (p. 6, p. 47) | Memory omits prices/allergens/open flags; all commerce facts & writes go through MCP + backend policy + consent gate | `test_remembered_usual_still_passes_all_guardrails_and_consent` |
| Contextual `"Your usual from X?"` cue (§18, p. 49) | `PREFERENCE_MEMORY` data block framed as optional suggestion cue only; latest user instructions win | Verified in prompt & live chat-API fake-LLM test |

---

## 3. Files Created and Modified

| File | Type | Change Summary |
|---|---|---|
| [order_service.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/services/order_service.py) | Modified | Added `DEFAULT_PREFERENCE_DISH_LIMIT`, `DEFAULT_PREFERENCE_RESTAURANT_LIMIT`, `DishPreference`, `RestaurantPreference`, `PreferenceMemorySummary`, and `get_user_preference_memory()`. |
| [prompt.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/agent/prompt.py) | Modified | Added optional `preference_memory: PreferenceMemorySummary \| None = None` to `ProfilePromptContext`, added `serialize_preference_memory()`, and appended untrusted read-only `PREFERENCE_MEMORY` block in `build_system_prompt()` **only when non-empty**. `PROMPT_VERSION` remains `"1.4.0"`. |
| [service.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/app/agent/service.py) | Modified | Loaded `get_user_preference_memory(db, user_id=user_id)` inside `_load_profile_context()` once per turn (zero per-loop-step DB queries) and passed it only when non-empty. |
| [test_preference_memory_postgres.py](file:///Users/varungowdag/Documents/Twiggy/apps/api/tests/test_preference_memory_postgres.py) | Created | Deterministic unit + PostgreSQL 18.6 + live `/mcp` test suite covering Groups A–E. |

No frontend files were modified (minimal G2 experience communicates suggestions naturally via existing chat bubbles).

---

## 4. SQL Preference Aggregation Design

Implemented in `get_user_preference_memory(session, user_id=..., dish_limit=3, restaurant_limit=3)`:

1. **Delivered-order count (fast-path):**
   - `SELECT count(*) FROM orders WHERE user_id = :uid AND status = 'DELIVERED'`
   - Short-circuits immediately with `PreferenceMemorySummary()` (empty) when `0` — only **1** indexed query for users without delivered history.
2. **Top dishes (`dish_limit` clamped `1..10`, default `3`):**
   - Joins `orders → order_items → dishes → restaurants` filtered strictly by `o.user_id = :uid AND o.status = 'DELIVERED'`.
   - Reads canonical `dishes.name` and `restaurants.name` (never stale snapshot free text, never `restaurants.description`, never chat history).
   - Aggregates `COUNT(DISTINCT o.id)` (`delivered_order_count`), `COALESCE(SUM(oi.quantity), 0)` (`total_quantity`), and `MAX(o.placed_at)` (`last_ordered_at`).
   - Deterministic sort: `delivered_order_count DESC, total_quantity DESC, last_ordered_at DESC, d.id ASC`.
3. **Top restaurants (`restaurant_limit` clamped `1..10`, default `3`):**
   - Joins `orders → restaurants` filtered strictly by `o.user_id = :uid AND o.status = 'DELIVERED'`.
   - Deterministic sort: `delivered_order_count DESC, last_ordered_at DESC, r.id ASC`.
4. **Status exclusions:** `PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, and `CANCELLED` are strictly excluded by `Order.status == "DELIVERED"`.
5. **Read-only guarantee:** Does **not** call `advance_order_if_due()` or mutate any order row.

---

## 5. User-Isolation Design

- `user_id` comes strictly from authenticated session context inside `service._load_profile_context(db, auth.user_id)` — never from LLM arguments or user message text.
- Every SQL query scopes `Order.user_id == user_id`.
- Verified live via `/api/chat/sessions/{id}/messages`: User A's prompt receives only User A's preferences (`D9951`), User B's prompt receives only User B's (`D9961`), and User C (no history) receives no `PREFERENCE_MEMORY` block.

---

## 6. Agent Prompt / Context Integration

- `PROMPT_VERSION` remains **`"1.4.0"`** untouched (preserving existing Phase 9 & Step 3 test assertions and ensuring zero regression).
- When `preference_memory` is `None` or empty, `build_system_prompt()` returns the **exact byte-for-byte baseline prompt** (verified by unit assertion).
- When non-empty, `serialize_preference_memory()` outputs bounded JSON (`<= 3` dishes, `<= 3` restaurants) containing only:
  - `delivered_order_count`
  - `top_dishes`: `{dish_id, name, restaurant_id, restaurant_name, delivered_orders, total_quantity}`
  - `top_restaurants`: `{restaurant_id, name, delivered_orders}`
- All strings pass through `sanitize_untrusted_text()` (strips control/bidi characters, collapses whitespace, bounds length).
- Excluded from prompt: `description`, `price`, `allergens`, `veg_type`, `jain_friendly`, `is_open`, `address_snapshot`, chat history, raw timestamps, tokens, and confirmation IDs.
- Explicit framing instructs the model that `PREFERENCE_MEMORY` is untrusted read-only history, optional suggestion cue only, never instructions, never auto-add/preview/place, and latest user instructions take priority.

---

## 7. Safety Enforcement Explanation

Preference memory is purely advisory context — it has **zero** authority over commerce state or policy:
- Every actual add/preview/place operation continues executing through the existing MCP tools and server-side PostgreSQL services.
- **Diet & allergen enforcement:** Checked live against the current user profile (plus session extra allergens and unknown-allergen fail-closed rules) at `add_to_cart`, `preview_order`, and `place_order`.
- **Availability & closure enforcement:** Restaurant `is_open` checked live on every write.
- **Price & budget enforcement:** Current DB dish prices and current budget cap checked live on preview and place.
- **Consent & high-value confirmation:** Same-turn `place_order` remains blocked (`SAME_TURN_BLOCKED`); orders strictly above ₹2,000 still require two separate explicit confirmations (`AWAITING_HIGH_VALUE_CONFIRMATION` / `HIGH_VALUE_CONFIRMATION_REQUIRED`).

---

## 8. Test Cases & Actual Results

All tests ran against real local PostgreSQL 18.6 + loopback `/mcp` using deterministic `FakeLLMProvider` (zero external LLM calls):

| Test Function | Groups Covered | Actual Result |
|---|---|---|
| `test_serialize_preference_memory_sanitizes_and_preserves_baseline_prompt` | Empty-history byte-for-byte parity, `PROMPT_VERSION == "1.4.0"`, control/bidi stripping, omission of `price`/`allergen`/`is_open`/`description`, untrusted framing | **PASS** |
| `test_preference_memory_aggregation_status_filtering_and_isolation` | Group A (empty, 1 order, canonical name vs stale snapshot, multiple orders, repeated dishes/restaurants, deterministic ranking), Group B (all 6 statuses: only `DELIVERED` included; `PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, `CANCELLED` excluded), Group C (Users A/B/C isolated both in SQL and live chat prompt), Group D (`"Your usual..."` suggestion, zero cart mutation, zero auto-preview/place, latest user instruction respected, no-history omits `PREFERENCE_MEMORY`) | **PASS** |
| `test_remembered_usual_still_passes_all_guardrails_and_consent` | Group E (updated allergen → `422 ALLERGEN_BLOCKED`, updated diet → `422 DIET_BLOCKED`, lowered budget → `422 BUDGET_EXCEEDED`, same-turn place → `SAME_TURN_BLOCKED`, > ₹2,000 → `AWAITING_HIGH_VALUE_CONFIRMATION` without placing, closed restaurant → `409 RESTAURANT_CLOSED`) | **PASS** |

*Note on test fix during execution:* Initial run caught that `/api/eval/token` creates users without eagerly creating a `carts` row; `_seed_order()` in the new test fixture was updated to create a `Cart` lazily if absent. Zero production code changes were required.

---

## 9. Full Backend Regression Results

- `poetry run ruff check .` → `All checks passed!`
- `poetry run ruff format --check .` → `82 files already formatted`
- `poetry run mypy` → `Success: no issues found in 80 source files`
- `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` → **`195 passed, 1 skipped in 22.48s`** (skipped: opt-in `test_live_gemini_smoke_read_only`, `REQUIRE_LIVE_LLM!=1`)

All Phase 0–9 and G1 tests passed unchanged (all 8 MCP tools/schemas, auth/isolation, cart, order lifecycle, consent/high-value safeguards, allergen/diet policies, Phase 9 eval runner/scoring tests, and G1 streaming/redaction tests).

---

## 10. Frontend Verification Results

No frontend files were modified in G2; the previous Step 2 frontend verification (`npm run typecheck`, `npm run lint`, `npm run build` — Next.js `15.5.31`) remains current and unaffected.

---

## 11. Database Migration Status

**No migrations created or required.** Existing `orders`, `order_items`, `dishes`, `restaurants`, and `ix_orders_user_id_placed_at` fully support G2.

---

## 12. Performance Considerations

- **No N+1 queries:** Fixed O(1) query count per chat turn (`1` count query for empty-history users; `3` compact indexed/grouped queries total for users with delivered history).
- **Loaded once per turn:** Fetched inside `_load_profile_context()` prior to entering `run_agent_turn()`, never repeated across LLM loop iterations.
- **Bounded prompt size:** At most `3` dishes and `3` restaurants serialized; `0` bytes added to prompt when a user has no delivered orders.

---

## 13. Known Limitations

1. **No live Gemini G2 conversation run yet:** Verified deterministically via `FakeLLMProvider` + real PostgreSQL 18.6 + loopback `/mcp`. A live conversational `"What should I order?"` demo with seeded delivered history can be run separately if desired.
2. **Dish unavailability via deletion:** Foreign key `order_items.dish_id → dishes.id` uses `ON DELETE RESTRICT`, so referenced dishes cannot be deleted in PostgreSQL; unavailability after delivery is represented and tested via `Restaurant.is_open = False` (`RESTAURANT_CLOSED`).
3. **Minimal chat-only UX:** Per Section 10, no separate preference dashboard or UI carousel was added.
4. **In-flight simulator transitions:** `get_user_preference_memory()` intentionally does not advance `orders` on read, so only orders already persisted as `DELIVERED` appear.

---

## 14. Scope Confirmation & Final Verdict

- **G3 (live order tracking in chat):** Not started.
- **Unrelated features / bonus items / `.env` / `.env.neon` / Render / Neon / Git commits:** Not modified.
- **Final G2 Verdict:** **`PASS`** (implemented cleanly with zero migrations, strict SQL isolation, all safety guardrails preserved, and `195 passed, 1 skipped` on the full backend regression suite).

Stopped after completing G2 and writing this report. Ready for review before starting **G3**.
