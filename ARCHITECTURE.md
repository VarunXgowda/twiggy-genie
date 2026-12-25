# Twiggy Genie — Architecture

> **Status:** Phases 0–5 complete and verified on live PostgreSQL 18.6 (`mcp 2.4.1` Streamable HTTP server mounted at `/mcp`, 8 typed tools, 44/44 pytest passing with 0 warnings). Live Docker Compose startup and interactive GUI MCP Inspector check remain deferred.

## 1. High-Level System Architecture

```mermaid
flowchart LR
    U[User] --> W[Genie web, Next.js]
    X[External MCP Clients] -->|Streamable HTTP + bearer| M
    subgraph API[FastAPI service]
        R[REST /api]
        G[Genie agent /api/chat]
        M[MCP server /mcp]
        S[Service and policy layer]
    end
    W -->|REST, SSE| R
    W -->|chat, SSE| G
    G -->|MCP client, user token| M
    G --> L[LLM provider]
    R --> S
    M --> S
    S --> D[(Postgres)]
    K[Order simulator] --> S
```

## 2. Dependency Direction

```
api, mcp  -->  services  -->  policy, db
agent     -->  mcp (via Streamable HTTP with the user's bearer token)
```

## 3. MCP Server Architecture (Phase 5 — Blueprint Section 8)

```mermaid
sequenceDiagram
    participant C as MCP Client
    participant F as FastAPI (mounted /mcp)
    participant A as BearerAuthBackend + TwiggyTokenVerifier
    participant T as MCP Tool Handler
    participant S as Commerce Services
    participant D as PostgreSQL
    C->>F: POST /mcp (Authorization: Bearer tg_...)
    F->>A: verify_token(raw_token)
    A->>D: SHA-256 lookup (api_tokens JOIN users)
    alt Missing / invalid / expired / revoked
        A-->>C: HTTP 401 Unauthorized
    else Valid token
        A-->>T: AccessToken(subject=user_id)
        T->>S: Call existing service with verified user_id
        S->>D: Enforce policy, locks, transactions
        alt Business error
            T-->>C: CallToolResult(isError=true, {code, message, details, next_step})
        else Success
            T-->>C: CallToolResult(structuredContent, text summary)
        end
    end
```

- **SDK:** Official `mcp` Python SDK `2.4.1` (`MCPServer`, `TokenVerifier`, `AuthSettings`, `TransportSecuritySettings`, `ToolAnnotations`, `CallToolResult`).
- **Mounting:** `application.mount("/", mcp_sub_app)` is registered **last** in `app/main.py` with `streamable_http_path="/mcp"` and `stateless_http=True`. This preserves `BearerAuthBackend` + `AuthContextMiddleware`, avoids `/mcp/mcp` double-mounting, avoids `307` trailing-slash redirects, and keeps `/health` and `/api/*` matched first.
- **Lifespan:** Single FastAPI `lifespan` runs `mcp_server.session_manager.run()` alongside the background order simulator loop (simulator disabled when `app_env == "test"`).
- **Host allow-list:** DNS rebinding protection enabled using `ALLOWED_HOSTS` (with `host:*` port wildcarding).
- **Tool-to-service mapping:**
  - `search_restaurants` → `catalog_service.search_restaurants` (read-only)
  - `get_menu` → `catalog_service.get_restaurant_menu` (read-only)
  - `add_to_cart` → `cart_service.change_cart_item` (write)
  - `view_cart` → `cart_service.get_cart` (read-only)
  - `preview_order` → `checkout_service.preview_order` (write)
  - `place_order` → `checkout_service.place_order` (destructive)
  - `track_order` → `order_service.get_order` (read-only)
  - `cancel_order` → `order_service.cancel_order` (destructive)
- **User isolation:** No tool accepts `user_id`; `require_authenticated_user_id()` reads exclusively from `AccessToken.subject`.
- **Error mapping:** `app/mcp/errors.py` converts `AppError` into `isError: true` with `{code, message, details, next_step}`; unexpected errors emit generic `INTERNAL_ERROR` with no stack traces, SQL, or secrets.

## 4. Order Confirmation, Policy, ETA & Cart (Phases 3–4)

- **Confirmation security:** `cnf_` + 192 CSPRNG bits, 10-minute TTL, lock order `confirmations → carts`, durable invalidation on cart/profile/preview/price/closure changes, `UNIQUE (confirmation_id)`, unconsumed on `HIGH_VALUE_CONFIRMATION_REQUIRED` (`> ₹2,000`).
- **Known limitation:** A backend confirmation ID proves server-side transaction validity, **not** human visibility in external MCP clients. Genie's own turn-based consent gate is scheduled for Phase 7.
- **Policy & ETA:** Pure `app/policy/` module (`veg`/`jain`/`eggetarian`/`nonveg`, canonical 7 allergens + aliases, D5 unknown allergen fail-closed `ALLERGEN_UNVERIFIABLE`, `prep_minutes + ceil(haversine_km * 60 / 20)` with `city_centroid` labeling). Restaurant `description` is omitted everywhere.
- **Cart locking:** `INSERT ... ON CONFLICT DO NOTHING` + `SELECT ... FOR UPDATE`; integer-rupee pricing (`subtotal = Σ unit_price × quantity`).

## 5. Authentication & Database Schema (Phases 1–2)

- **Auth:** Argon2id (`Type.ID`), 256-bit `tg_...` opaque tokens stored as SHA-256 hex digests, 90-day TTL, single-token revocation on logout, `POST /api/eval/token` (`C1`).
- **Schema (14 PostgreSQL tables, `0001_initial_schema` unmodified):** `users`, `profiles`, `api_tokens`, `restaurants`, `dishes`, `carts`, `cart_items`, `confirmations`, `orders`, `order_items`, `order_status_events`, `chat_sessions`, `chat_messages`, `audit_events`.

## 6. Working Defaults (D1–D7)

| ID | Decision | Working Default |
| :--- | :--- | :--- |
| D1 | Profile budget behavior | Hard cap until user supplies explicit `max_total` |
| D2 | ₹2,000 confirmation threshold | Item subtotal (no fees/taxes) |
| D3 | ETA travel speed | 20 km/h straight-line (`ceil(haversine_km * 60 / 20)`) |
| D4 | Definition of "spicy" | `spice_level >= 3` |
| D5 | Allergen outside the 7 known | Persisted in `profiles.allergens`; fails closed (`ALLERGEN_UNVERIFIABLE`) |
| D6 | External connector auth | Bearer token only for core requirements; OAuth deferred |
| D7 | Deadline / hours | Unspecified; scope bonuses only after M1–M6 pass |
| F10 | Restaurant open check | `is_open` is authoritative; `ENFORCE_OPEN_HOURS=false` |
