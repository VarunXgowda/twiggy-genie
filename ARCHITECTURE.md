# Twiggy Genie — Architecture

> **Status:** Phases 0–10 and the Warm Bazaar Editorial frontend redesign are **deployed live in Production** (main commit `f34def6`): Vercel frontend (`https://twiggy-genie-steel-pi.vercel.app`, `dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`), Render API + mounted `/mcp` server (`https://twiggy-genie-api-i8q9.onrender.com`, `dep-dcociquk1f9s73bab25g`), and Neon PostgreSQL `18.7`. Latest verified tests: `199 passed, 1 skipped` backend pytest, `27/27` frontend Node unit tests, Next.js `15.5.31` build green, GitHub Actions CI run `52079188649` (`success`).

---

## 1. System Context Diagram

```mermaid
flowchart LR
    U[User Browser] --> W["Next.js Web App (apps/web)"]
    X["External MCP Clients\n(Inspector, Cursor, Claude, Antigravity)"] -->|Streamable HTTP + Bearer| M
    subgraph API["FastAPI Service (apps/api)"]
        R["REST & Order SSE (/api/*)"]
        G["Genie Agent & Chat SSE (/api/chat/*)"]
        M["MCP Server (/mcp)"]
        S["Services & Pure Policy Layer"]
        K["Order Lifecycle Simulator"]
    end
    W -->|"REST + Order SSE (fetch)"| R
    W -->|"Chat SSE (fetch)"| G
    G -->|"McpCommerceClient + User Bearer Token"| M
    G -->|"google-genai (streamGenerateContent)"| L[Gemini API]
    R --> S
    M --> S
    K --> S
    S --> D[(PostgreSQL 18)]
```

---

## 2. Component Architecture & Dependency Rule

Strict one-way dependency rule:

```text
api, mcp  -->  services  -->  policy, db
agent     -->  mcp (via Streamable HTTP with the authenticated user's bearer token)
web       -->  api (/api/* REST, /api/chat/* SSE, /api/orders/{id}/events SSE)
```

### Backend (`apps/api/app/`)

| Package / Module | Responsibility |
|---|---|
| `app/main.py` | App factory, CORS, `BearerAuthBackend`, `AuthContextMiddleware`, single lifespan (MCP session manager + simulator), PostgreSQL URL scheme detection & production startup guard, final `/` MCP mount |
| `app/config.py` | Typed `pydantic-settings` configuration (`Settings`) |
| `app/logging_config.py` | Single-line JSON stdout logging (no headers, tokens, passwords, DB URLs) |
| `app/auth/` | Argon2id hashing, 256-bit CSPRNG `tg_` tokens (SHA-256 stored), sliding-window rate limiter, `get_current_auth` |
| `app/policy/` | Pure zero-I/O food-safety policy (`rules.py`) and Haversine ETA calculator (`eta.py`) |
| `app/services/` | Auth, profile (`profile_rules.py`), catalog discovery/search, row-locked cart, checkout (`preview_order`, atomic `place_order`), order history/tracking/cancel + G2 `get_user_preference_memory()` |
| `app/simulator.py` | Sequential compare-and-set order lifecycle simulator (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) |
| `app/mcp/` | Official `mcp 2.4.1` server (`stateless_http=True`, `streamable_http_path="/mcp"`), `TwiggyTokenVerifier`, 8 typed tools, structured `{code, message, details, next_step}` errors |
| `app/agent/mcp_client.py` | Streamable HTTP client adapter (`mcp 2.4.1` + `httpx2 2.18.2`), dynamic `tools/list`, bounded timeouts |
| `app/agent/llm.py` | `LLMProvider` + `StreamingLLMProvider` protocols, `GeminiProvider` (`generate` & `generate_stream`, `thought=True` filtering, `thought_signature` preservation), `FakeLLMProvider`, `generate_stream_with_retry()` |
| `app/agent/loop.py` | Bounded agent loop (`max_tool_calls=8`, `max_arg_repairs=1`, `60 s` timeout), `_REFERENTLESS_QTY_RE` guard, streaming token emission, direct Confirm bypass, dual no-retry after `place_order` |
| `app/agent/consent.py` | Formal consent state machine (`IDLE → AWAITING_CONFIRMATION → AWAITING_HIGH_VALUE_CONFIRMATION → PLACED / EXPIRED / INVALIDATED`) with row-locked claim |
| `app/agent/state.py` | Persistent `chat_sessions.state` (constraints tighten-only, `last_results`, consent record; never copies cart) + `chat_messages` persistence |
| `app/agent/prompt.py` | Versioned prompt builder (`PROMPT_VERSION = "1.4.0"`), control/bidi sanitization, optional untrusted read-only `PREFERENCE_MEMORY` (G2) |
| `app/agent/sse.py` | Strict per-tool SSE allowlists, `StreamingTextRedactor` (split-secret scrubbing, G1), safe error messaging |
| `app/agent/audit.py` | Redacted `audit_events` persistence |
| `app/agent/service.py` | Session orchestration, `SessionTurnGuard`, once-per-turn profile + G2 preference loading, `stream_chat_message()` queue with heartbeat & exactly-once `done` |
| `app/api/` | Thin FastAPI routers (`auth`, `profile`, `eval`, `catalog`, `cart`, `orders`, `chat`) |

### Frontend (`apps/web/` — Warm Bazaar Editorial)

- **Routes:** `/`, `/signup`, `/login`, `/discover`, `/restaurants/[id]`, `/chat`, `/chat/[id]`, `/orders`, `/orders/[id]`, `/profile`.
- **Shell & State:** `AppShell` (64px desktop topbar, route-aware right Cart rail, mobile 4-tab bottom bar + floating View Cart bar), `SessionSidebar` (scoped to `/chat*`), `CartPanel`, `CartDrawer`, `PreviewModal` (direct Cart-to-Genie handoff), `RestaurantConflictModal`, `AuthContext`, `CartContext`, `PreviewContext`.
- **Discovery, Menus & Orders:** `/discover` and `/restaurants/[id]` backed by existing catalog APIs (`useRestaurants`, `useRestaurantMenu`, `restaurant-cache.ts`), FSSAI `VegMark`, locally bundled SVG artwork (`public/images/`, zero remote images/fonts), 5-stage `OrderStepper`, `CancelOrderModal`, and safety-revalidated `Order Again` (`lib/order-again.ts`).
- **Chat & Realtime:** `ChatPane`, `MessageList`, `MessageBubble` (`SafeMarkdown` XSS-safe AST renderer, zero `dangerouslySetInnerHTML`), `ToolTrace` (expandable allowlisted trace rows), `OrderSuccessCard`, `OrderStatusCard` (5-step progress bar + cancel while allowed, G3), orphan trailing user-turn recovery banner, `ChatErrorState` (`Sync history` safe recovery).
- **Hooks & Clients:** `useChatSession`, `useChatStream`, `useChatMessages`, `useOrderConfirmation`, `useOrderStatus`, `useOrderStatusInChat`, `api-client.ts`, `sse-client.ts` (`fetch()` + `ReadableStream`, Bearer header only), `order-tracking.ts` (pure canonical merge/dedup/backoff helpers).
- **Hardening:** System font stack (no Google Fonts build dependency), per-request nonce CSP in `middleware.ts` (`export const dynamic = "force-dynamic"` in `app/layout.tsx`), `sessionStorage` token storage (never in query strings), `confirmation_id` stripped before entering React state/DOM.

---

## 3. Data Model (14 PostgreSQL Tables, `0001_initial_schema`)

No schema migrations were added after `0001_initial_schema`:

| Domain | Tables | Key Constraints & Indexes |
|---|---|---|
| Auth & Profile | `users`, `profiles`, `api_tokens` | Unique email, Argon2id hash, `token_hash` PK (SHA-256), `ix_api_tokens_user_id`, `allergens` text array (persists unknown allergens per D5) |
| Catalogue | `restaurants`, `dishes` | Original IDs (`R001–R120`, `D0001–D3000`); `CHECK (spice_level BETWEEN 0 AND 5)` (`F7`); GIN index on `dishes.allergens`; no unique constraint on `(restaurant_id, name)` (`882` extra duplicates); raw `description` isolated in DB |
| Cart | `carts`, `cart_items` | One cart per user (`UNIQUE user_id`), optimistic/locked `version`, `quantity BETWEEN 1 AND 20` |
| Orders & Checkout | `confirmations`, `orders`, `order_items`, `order_status_events` | `UNIQUE confirmation_id`, `ix_orders_user_id_placed_at (user_id, placed_at DESC)`, `ix_orders_next_transition_at`, `UNIQUE (order_id, status)` append-only lifecycle events |
| Genie Agent | `chat_sessions`, `chat_messages`, `audit_events` | `state` JSONB (never copies cart), `ix_chat_messages_session_id_id`, `ix_audit_events_user_id_at` |

---

## 4. Authentication & Token Lifecycle

1. **Signup / Login:** Argon2id password verification (`Type.ID`).
2. **Token Minting:** 256-bit CSPRNG opaque token prefixed `tg_`; only SHA-256 hex digest is stored in `api_tokens` (`expires_at = now + 90 days`). `POST /api/eval/token` (`C1`) creates a fresh `is_eval=true` user + profile + token per call (rate-limited).
3. **Request Verification:** `BearerAuthBackend` (REST/SSE) and `TwiggyTokenVerifier` (`/mcp`) both validate SHA-256 hash, expiry, and `revoked_at IS NULL`. Invalid/missing/expired/revoked → HTTP `401`.
4. **Logout:** Revokes only the presented token (`revoked_at = now`).
5. **Browser SSE Transport:** Both chat SSE and order SSE use `fetch()` + `ReadableStream` so bearer tokens stay in `Authorization` headers (never `EventSource` query strings).

---

## 5. Cart, Order Preview & Confirmation Sequence

```mermaid
sequenceDiagram
    participant U as User (Web / Chat)
    participant G as Genie Agent / API
    participant C as Consent Gate (DB Lock)
    participant M as MCP /mcp
    participant O as Checkout & Simulator
    participant D as PostgreSQL

    U->>G: "Order spicy veg under ₹300"
    G->>M: search_restaurants -> add_to_cart -> preview_order
    M->>O: Validate policy, open status, budget; freeze snapshot
    O->>D: Insert confirmations (cnf_..., 10m TTL)
    M-->>G: Preview (confirmation_id stripped from LLM & SSE!)
    G-->>U: Show preview + ask explicit yes (AWAITING_CONFIRMATION)

    U->>G: "Yes" (or Confirm button bypasses LLM)
    G->>C: Row-locked claim (turn > preview_turn, affirmative text)
    C->>M: place_order(confirmation_id from trusted state)
    M->>O: Lock confirmation -> lock cart -> re-check open/policy/price/budget
    alt Total > ₹2,000 and confirm_high_value=false
        O-->>M: HIGH_VALUE_CONFIRMATION_REQUIRED (ID NOT consumed!)
        G-->>U: Ask second confirmation (AWAITING_HIGH_VALUE_CONFIRMATION)
    else Valid & authorized
        O->>D: Insert order, items, PLACED event; mark used_at; clear cart; commit
        O-->>U: PLACED (201) -> OrderStatusCard subscribes to /api/orders/{id}/events
    end
```

- **Attack protections:** Missing/random/foreign `confirmation_id`, expired TTL, cart/profile edit, price change, closed restaurant (`COMMIT` invalidation before returning error), single-use replay (20 concurrent placements → exactly 1 order), and high-value `1999`/`2000`/`2001` boundary checks.
- **External MCP client limitation:** Backend confirmation IDs prove server-side transaction integrity, **not** that an external MCP client displayed a preview to a human.

---

## 6. MCP Architecture (`/mcp`)

- **SDK:** Official `mcp 2.4.1` (`MCPServer`, `TokenVerifier`, `AuthSettings`, `TransportSecuritySettings`, `ToolAnnotations`, `CallToolResult`).
- **Mount:** `application.mount("/", mcp_sub_app)` registered **last** in `app/main.py` with `streamable_http_path="/mcp"` and `stateless_http=True`, preserving middleware and preventing `/mcp/mcp` double-mounting or `307` redirects.
- **Host protection:** DNS rebinding allow-list driven by `ALLOWED_HOSTS`.
- **Tool-to-service mapping:**
  - `search_restaurants` → `catalog_service.search_restaurants`
  - `get_menu` → `catalog_service.get_restaurant_menu`
  - `add_to_cart` → `cart_service.change_cart_item`
  - `view_cart` → `cart_service.get_cart`
  - `preview_order` → `checkout_service.preview_order`
  - `place_order` → `checkout_service.place_order`
  - `track_order` → `order_service.get_order`
  - `cancel_order` → `order_service.cancel_order`
- **Errors:** `app/mcp/errors.py` returns `CallToolResult(isError=True, structuredContent={code, message, details, next_step})` and full JSON payload in `content[0].text` on success (`ok_result()`, commit `66cb1fd`).

---

## 7. Genie Agent Loop, Streaming (G1), Preference Memory (G2) & Live Tracking (G3)

### Bounded Agent Loop (`app/agent/loop.py`)
- Discovers tool schemas dynamically via `tools/list` on each session turn.
- Limits: `max_tool_calls = 8`, `max_arg_repairs = 1`, `turn_timeout_seconds = 60`, `provider_max_retries = 1` (never retried after partial text emission or after `place_order` dispatch).
- Deterministic `_REFERENTLESS_QTY_RE` guard (Phase 9 Step 5D): on pure referent-less quantity requests (`"make it two"`) with empty `last_results`, no `pending_preview`, and empty cart (`view_cart`), blocks `search_restaurants`, `add_to_cart`, and `place_order` pre-dispatch (`REFERENT_REQUIRED`).
- Direct Confirm button (`POST /api/chat/sessions/{id}/confirm`) calls `execute_direct_confirm()` with **zero** LLM calls.

### G1 — True Token Streaming (`llm.py`, `sse.py`, `loop.py`, `service.py`)
- `GeminiProvider.generate_stream()` awaits `aio.models.generate_content_stream(...)` (verified `google-genai 3.12.0` signature) under the remaining request timeout deadline.
- Skips `part.thought == True` internal reasoning in both streaming and non-streaming modes; preserves exact `thought_signature` bytes on `function_call` parts.
- `StreamingTextRedactor` emits normal prose immediately and buffers only trailing fragments matching secret prefixes (`tg_`, `cnf_`, `AIza`, `sk-`, `Bearer`, `postgres`), capped at `128` chars, flushed before `tool_start` and inside `_finish()`.
- `loop.py` (`finished` guard) and `service.py` (`saw_done` / `saw_error` guards) guarantee exactly one terminal `done` frame per stream.
- SSE contract: `token`, `tool_start`, `tool_end`, `preview` (zero `confirmation_id`), `error` (safe message map), `done`, plus `: heartbeat` every `15 s`.

### G2 — Preference Memory (`order_service.py`, `prompt.py`, `service.py`)
- `get_user_preference_memory()` runs strictly scoped SQL (`Order.user_id == user_id AND Order.status == "DELIVERED"`), short-circuiting after `1` count query if empty (`<= 3` queries total when non-empty).
- Excludes `PLACED`, `ACCEPTED`, `PREPARING`, `OUT_FOR_DELIVERY`, and `CANCELLED`; reads canonical `dishes.name` and `restaurants.name` (never stale snapshots, `description`, or chat history).
- Loaded once per turn in `_load_profile_context()`. When empty, prompt output is **byte-for-byte identical** to baseline. When non-empty, `serialize_preference_memory()` appends an untrusted read-only `PREFERENCE_MEMORY` data block (≤3 dishes, ≤3 restaurants, control/bidi stripped; omits prices, allergens, open flags, timestamps). `PROMPT_VERSION` remains `"1.4.0"`.
- Advisory only: every actual recommendation/add/preview/place still executes live MCP tools + backend policy + consent gate.

### G3 — Live Order Tracking in Chat (`orders.py`, `order-tracking.ts`, `useOrderStatusInChat.ts`, `OrderStatusCard.tsx`)
- `GET /api/orders/{order_id}/events` verifies auth & ownership (`401`/`404`) before opening SSE, polls every `2.0 s` with short-lived DB sessions, emits every unseen `OrderStatusEvent` in chronological DB order (`emitted_statuses` prevents skipped intermediates), sends `: heartbeat` every `15 s`, and closes immediately on `DELIVERED` or `CANCELLED`.
- Frontend `useOrderStatusInChat` manages independent per-order `AbortController`/timer maps scoped to `sessionId`, subscribes via `fetch()` + `ReadableStream`, reconciles via `GET /api/orders/{id}` with bounded backoff (`1 s`, `2 s`, `4 s`, max `3`), and supports backend-confirmed `Cancel order` strictly when `status ∈ {PLACED, ACCEPTED}`.
- `mergeOrderHistory()` deduplicates canonically and guarantees `DELIVERED` never follows `CANCELLED`.

---

## 8. Five-Layer Prompt-Injection Defence (Verified Implementation)

1. **No descriptions sent:** `restaurants.description` (including all `8` flagged rows) is never returned by catalog endpoints, MCP tools, `PREFERENCE_MEMORY`, or prompts.
2. **Structured data separation:** Tool outputs and `PREFERENCE_MEMORY` are passed as structured JSON data, never concatenated into system instructions.
3. **No dangerous tools:** Zero tools can modify delivery addresses, bypass diet/allergen rules, or bulk-approve orders.
4. **State-based consent:** Ordering requires server-side `pending_preview` + later-turn affirmative check (or direct Confirm click); injected text cannot forge consent or `confirmation_id`.
5. **Sanitization:** `sanitize_untrusted_text()` strips control/bidi characters, collapses whitespace, and truncates strings entering prompts; `StreamingTextRedactor` and tool-specific SSE allowlists scrub secrets on output.

---

## 9. Deployment Topology (Render + Neon)

- **Backend (Render Web Service, `render.yaml`):** Single instance (`APP_ENV=production`), `uvicorn app.main:app --host 0.0.0.0 --port $PORT`, health check `/health`, auto-deploy from `main`, Free plan (`~1 min` cold start after ~15 idle minutes). Single instance preserves the in-process order simulator and sliding-window rate limiter.
- **Database (Neon PostgreSQL 18.7, `twiggy-genie-prod`, Singapore):**
  - `app/db/session.py` normalizes `postgres://` / `postgresql://` → `postgresql+asyncpg://`, maps `sslmode=require` → `ssl=require`, strips `channel_binding`.
  - On Neon pooled (`-pooler`) connections, configures `statement_cache_size=0` (asyncpg) and `prepared_statement_cache_size=0` (SQLAlchemy dialect) for PgBouncer compatibility while preserving caching on direct/local connections.
  - Direct connection is used for Alembic migrations and seeding; pooled connection is used for runtime traffic.
- **Production guard:** Startup fails fast if `APP_ENV=production` and `DATABASE_URL` is missing or unsupported.
- **Frontend (`apps/web/`, Vercel Production):** Deployed at `https://twiggy-genie-steel-pi.vercel.app` (`dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`, `main` / `f34def6`), configured via `NEXT_PUBLIC_API_URL=https://twiggy-genie-api-i8q9.onrender.com`, exact non-wildcard Render `ALLOWED_ORIGINS` (`http://localhost:3000,https://twiggy-genie-steel-pi.vercel.app`), and per-request CSP nonces via `middleware.ts`.

---

## 10. Architecture Decisions (`D1–D7` & `F10`)

| ID | Decision | Working Default | Rationale |
|---|---|---|---|
| **D1** | Profile budget behavior | Hard cap until explicit `max_total` is supplied | Fails safe against overspending; user can override explicitly per preview |
| **D2** | ₹2,000 confirmation threshold | Item subtotal (no fees/taxes) | Dataset contains integer dish prices only; no fee/tax model is defined in brief |
| **D3** | ETA travel speed | `20 km/h` straight-line (`prep_minutes + ceil(haversine_km * 60 / 20)`) | Deterministic city-realistic urban default without external maps API; `eta_basis` labeled honestly |
| **D4** | Definition of `"spicy"` | `spice_level >= 3` | Clean midpoint on the 0–5 dataset scale (distinguishes mild/medium from spicy) |
| **D5** | Allergen outside the 7 known | Persisted in `profiles.allergens`; fails closed (`ALLERGEN_UNVERIFIABLE`) | Never silently drops an unverified allergen the user declared |
| **D6** | External connector auth | Bearer token only; OAuth deferred | Keeps core M3/C1/C2 contract simple and standard across Cursor/Claude/Inspector/Antigravity |
| **D7** | Deadline / scope | Bonus features (`B1–B4`) deferred until M1–M6 & G1–G3 verified | Protects mandatory correctness and evaluation quality |
| **F10** | Restaurant open check | `is_open` authoritative; `ENFORCE_OPEN_HOURS=false` | Avoids rejecting seeded open restaurants during tests/grading at arbitrary wall-clock hours |
