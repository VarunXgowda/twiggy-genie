# Twiggy Genie

AI-powered food ordering platform where natural-language ordering meets deterministic backend safety guarantees.

> **Project status:** Phases 0–5 are **complete and verified against live PostgreSQL 18.6** (44/44 pytest passing, 0 warnings, including real Streamable HTTP MCP client end-to-end tests over `/mcp`). Live Docker Compose startup and interactive GUI MCP Inspector walkthrough remain deferred. First deploy, Genie agent, frontend UI, and evals are scheduled for Phases 6–12.

## Architecture Overview

Two-application monorepo (`api, mcp -> services -> policy, db`):

- **`apps/api/app/policy/`** — Pure, zero-I/O food-safety policy (`rules.py`) and Haversine ETA calculator (`eta.py`).
- **`apps/api/app/services/`** — Auth, profile, catalog, locked cart, checkout (`preview_order`, atomic `place_order`), and order history/tracking/cancel services.
- **`apps/api/app/mcp/`** — Official **`mcp` Python SDK `2.4.1`** server exposing **exactly 8 tools** over stateless **Streamable HTTP** at **`/mcp`**, authenticated via bearer token (`TwiggyTokenVerifier` reusing Phase 2 SHA-256 verification).
- **`apps/api/app/simulator.py`** — Deterministic compare-and-set order lifecycle simulator.
- **`apps/api/app/api/`** — Thin FastAPI REST routers.
- **`apps/api/app/auth/`** — Argon2id passwords, 256-bit CSPRNG opaque tokens, rate limiting, reusable `get_current_auth`.
- **`apps/web/`** — Next.js, TypeScript, Tailwind CSS (Phase 0 skeleton; UI scheduled for Phase 8).
- **`data/`** — Relative symlink to the unmodified supplied dataset in `twiggy_genie_v1/`.

See [ARCHITECTURE.md](./ARCHITECTURE.md) for diagrams, tool-to-service mapping, database schema, security boundaries, and open decisions (D1–D7).

## MCP Server (`/mcp`, Blueprint Section 8)

- **Endpoint:** `http://localhost:8000/mcp` (exact path; no `/mcp/mcp` double-mount, no 307 redirect)
- **Transport:** Stateless Streamable HTTP (`mcp 2.4.1`, `stateless_http=True`)
- **Authentication:** `Authorization: Bearer <token>` on every request (missing/invalid/expired/revoked → HTTP `401`)
- **Error format:** Business failures return `isError: true` with `structuredContent: {code, message, details, next_step}`

| # | Tool | Required Args | Hint | Purpose |
|---:| :--- | :--- | :--- | :--- |
| 1 | `search_restaurants` | none | read-only | Safe restaurant discovery (max 20, ≤3 dishes each, `excluded_counts`) |
| 2 | `get_menu` | `restaurant_id` (`^R\d{3}$`) | read-only | Safe restaurant menu + `hidden_unsafe_count` (never leaks `description`) |
| 3 | `add_to_cart` | `dish_id` (`^D\d{4}$`) | write | Add/set/remove (`quantity=0`) / replace cart with full policy checks |
| 4 | `view_cart` | none | read-only | Read authenticated user's cart, server total, and ETA |
| 5 | `preview_order` | none | write | Freeze 10-minute checkout preview & issue `confirmation_id` |
| 6 | `place_order` | `confirmation_id` | destructive | Atomically place order after user agreement (enforces `> ₹2,000` flag) |
| 7 | `track_order` | none | read-only | Retrieve status & history (defaults to latest order) |
| 8 | `cancel_order` | `order_id` | destructive | CAS cancel in `PLACED` or `ACCEPTED` |

No tool accepts a `user_id` argument. Identity comes exclusively from the verified bearer token.

### Get a test token (`C1`)

```bash
curl -X POST http://localhost:8000/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response (`200 OK`): `{"token": "tg_..."}` (90-day TTL, SHA-256 hash stored, fresh `is_eval=true` user per call).

### Connect with MCP Inspector

```bash
# Terminal 1: start the API
cd apps/api
poetry run uvicorn app.main:app --port 8000

# Terminal 2: launch MCP Inspector
npx @modelcontextprotocol/inspector
```

In Inspector:
- **Transport:** `Streamable HTTP`
- **URL:** `http://localhost:8000/mcp`
- **Header:** `Authorization: Bearer <token>`

*(Note: automated end-to-end verification in this phase ran via the official `mcp 2.4.1` Python Streamable HTTP client; interactive GUI Inspector verification remains deferred.)*

### Example MCP workflow

1. `search_restaurants` → safe restaurants and dishes
2. `get_menu(restaurant_id="R001")` → safe menu & `hidden_unsafe_count`
3. `add_to_cart(dish_id="D0003", quantity=1)` → server-priced cart
4. `view_cart()` → confirm cart items and ETA
5. `preview_order()` → show items, total, ETA, address, and `confirmation_id` to user
6. Wait for explicit user agreement (and a second confirmation if total `> ₹2,000`)
7. `place_order(confirmation_id="cnf_...")` → `PLACED`
8. `track_order()` / `cancel_order(order_id="ord_...")`

## REST API Endpoints (Phases 0–4)

`GET /health`, `POST /api/auth/signup`, `POST /api/auth/login`, `POST /api/auth/logout`, `GET/PATCH /api/profile`, `POST /api/eval/token`, `GET /api/restaurants`, `GET /api/restaurants/{id}`, `GET /api/restaurants/{id}/menu`, `GET /api/dishes/search`, `GET /api/cart`, `POST /api/cart/items`, `DELETE /api/cart`, `POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders`, `GET /api/orders/{id}`, `POST /api/orders/{id}/cancel`.

## Local Setup & Verification

```bash
cp .env.example .env   # Configure local DATABASE_URL; chmod 600 .env
cd apps/api
poetry install --no-root
poetry run alembic upgrade head
poetry run python -m scripts.seed --data ../../data
poetry run uvicorn app.main:app --reload --port 8000

# Quality & live PostgreSQL + MCP tests
poetry run ruff check .
poetry run ruff format --check .
poetry run mypy
REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs -v
```

## Phase Roadmap (Section 16)

| Phase | Scope | Status |
| :--- | :--- | :--- |
| Phase 0 | Project setup, skeleton, CI, Compose, docs | Accepted (Docker live check deferred) |
| Phase 1 | 14-table schema, Alembic migration, validator, idempotent seeder | Complete & verified on PostgreSQL 18.6 |
| Phase 2 | Auth, Argon2id, opaque tokens, profile, `/api/eval/token` (M1, C1) | Complete & verified (D5 audit passed) |
| Phase 3 | Policy, ETA, discovery, menus, dish search, locked cart (M2, M5) | Complete & verified on PostgreSQL 18.6 |
| Phase 4 | Preview, confirmations, atomic placement, tracking, cancel, simulator | Complete & verified on PostgreSQL 18.6 |
| Phase 5 | Official `mcp 2.4.1` server at `/mcp`, 8 tools (M3, C2) | Complete & verified (44/44 tests pass; GUI Inspector deferred) |
| Phase 6 | First deploy (Neon, Render) | Prep complete (`render.yaml`, `DEPLOYMENT.md`, Neon TLS, JSON logs); live deploy awaiting user accounts |
| Phase 7 | Genie agent & consent gate (M4, C7) | Not started |
| Phase 8 | Web application UI (C8) | Not started |
| Phase 9 | Evaluation runner & report (M6) | Not started |
| Phase 10 | Good-to-have features (G1–G3) | Not started |
| Phase 11 | Documentation & submission | Not started |
| Phase 12 | Bonus features (B1–B4, optional) | Not started |

No evaluation results exist yet (Phase 9).
