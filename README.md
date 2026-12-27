# Twiggy Genie

AI-powered food ordering platform where natural-language ordering meets deterministic backend safety guarantees.

> **Project status:** Phases 0–10 and the Warm Bazaar Editorial frontend redesign are **deployed live in Production** at commit **`f34def6`**: Vercel frontend (`https://twiggy-genie-steel-pi.vercel.app`, `dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`), Render API & mounted `/mcp` server (`https://twiggy-genie-api-i8q9.onrender.com`, `dep-dcociquk1f9s73bab25g`), and Neon PostgreSQL `18.7` (`LLM_MODEL=gemini-3.5-flash-lite`, `MCP_INTERNAL_URL` configured). Verified tests: **`199 passed, 1 skipped`** backend (`pytest`, local PG `18.6`), **`27/27`** frontend Node unit tests (`order-tracking` + `r0`–`r3`), Next.js `15.5.31` build green, GitHub Actions CI run **`52079188649`** (`f34def6`) **`success`**. **Demo video:** not yet recorded.

---

## Features & Honest Implementation Status

### Mandatory Requirements (`M1–M6`)

| ID | Feature | Local Status | Deployed Status (`f34def6`) |
|---|---|---|---|
| **M1** | Signup, login, logout, profile (diet, allergens, city, address, default budget), strict per-user isolation, opaque bearer tokens | Implemented & verified | Deployed & live-verified (Vercel + Render auth, protected routes, logout revocation) |
| **M2** | Safe restaurant discovery, menus, dish search, Haversine ETA, locked cart, 5-state order lifecycle simulator, closed-restaurant rejection | Implemented & verified | Deployed (Preview QA `PLACED → ACCEPTED → CANCELLED`; Phase 11C Prod QA `DELIVERED`) |
| **M3** | Official `mcp 2.4.1` server at `/mcp`, exactly 8 typed tools, bearer auth per user, single-use confirmation IDs | Implemented & verified | Deployed & live-verified (`401` unauth; `404` `/mcp/mcp`; internal `200`/`202`/`200` handshake) |
| **M4** | Genie multi-turn agent (`app/agent/`), clarifying questions, preview before order, explicit `"yes"` / Confirm button consent gate | Implemented & verified | Deployed & live-verified (Cart → Preview → Genie → Confirm verified on Preview `ab62789` against live Render) |
| **M5** | Deterministic code-level diet, known & unknown allergen (D5), closed-restaurant, budget, `> ₹2,000` high-value, and prompt-injection guardrails | Implemented & verified | Deployed (`0` safety/consent violations in Phase 9 evals; full policy checks enforced server-side) |
| **M6** | Reproducible 40-intent × 3-run evaluation runner (`evals/run.py`) scored from PostgreSQL state | Implemented & verified | Local artifact ([docs/phase9_final_evaluation_report.md](./docs/phase9_final_evaluation_report.md)) |

### Good-to-Have Requirements (`G1–G3`)

| ID | Feature | Local Status | Deployed / Verification Notes |
|---|---|---|---|
| **G1** | True incremental token streaming & readable expandable tool traces | Implemented & verified (`PASS`) | Deployed on Vercel + Render (`f34def6`); live-verified via `gemini-3.5-flash-lite` |
| **G2** | Preference memory from past **delivered** orders only (SQL summary passed as untrusted data) | Implemented & verified (`PASS`) | Deployed on Render (`f34def6`); verified offline/deterministic (`199 passed, 1 skipped`); live Gemini demo pending |
| **G3** | Live order tracking in chat via per-order SSE (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) + cancel while allowed | Implemented & verified (`PASS`) | Deployed on Vercel + Render (`f34def6`); verified via backend catch-up test, `5/5` tracking unit tests, Preview `ACCEPTED → CANCELLED`, and Phase 11C Prod `DELIVERED` |

### Bonus Requirements (`B1–B4`)

| ID | Feature | Status |
|---|---|---|
| **B1** | Voice input/output | Not implemented |
| **B2** | Hinglish extended support | Not implemented |
| **B3** | Group orders via shared link | Not implemented |
| **B4** | Time-of-day or weather suggestions | Not implemented |

---

## Deployment Links

- **Web Application (Vercel Production, `f34def6`):** `https://twiggy-genie-steel-pi.vercel.app` (`dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`, Warm Bazaar Editorial redesign)
- **Backend API (Render, `f34def6`):** `https://twiggy-genie-api-i8q9.onrender.com` (`dep-dcociquk1f9s73bab25g`)
- **OpenAPI Docs (`/docs`):** `https://twiggy-genie-api-i8q9.onrender.com/docs`
- **Remote MCP Endpoint (Streamable HTTP):** `https://twiggy-genie-api-i8q9.onrender.com/mcp`
- **Production `LLM_MODEL`:** `gemini-3.5-flash-lite` *(aligned across Render Dashboard, `render.yaml`, and `.env.example`; Python code fallback in `app/config.py` remains `gemini-3.8-flash`)*
- **Demo Video:** **Not yet recorded** (pending)
- **GitHub Repository:** `https://github.com/VarunXgowda/twiggy-genie`

*(Note: Render Free sleeps after ~15 idle minutes; the first request after sleep may take up to ~1 minute to wake.)*

---

## Get a Test Token (`C1`)

Mint a fresh isolated evaluation user, profile, and 90-day opaque bearer token (`tg_...`, stored only as a SHA-256 hash in PostgreSQL):

```bash
curl -X POST https://twiggy-genie-api-i8q9.onrender.com/api/eval/token \
  -H 'Content-Type: application/json' \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

Response (`200 OK`): `{"token": "tg_..."}` — keep tokens private; never commit or paste them into public logs. For local testing, replace the host with `http://localhost:8000`. Revoke temporary tokens when finished:

```bash
curl -X POST https://twiggy-genie-api-i8q9.onrender.com/api/auth/logout \
  -H 'Authorization: Bearer <token>'
```

---

## Connect MCP Clients (`/mcp`)

- **Transport:** Stateless Streamable HTTP (`mcp 2.4.1`, `stateless_http=True`)
- **Authentication:** `Authorization: Bearer <token>` on every request (missing/invalid/expired/revoked → HTTP `401`)
- **Exact path:** `/mcp` (no `/mcp/mcp` double-mount, no `307` redirect)

### MCP Inspector

```bash
npx @modelcontextprotocol/inspector
```

Select **Transport:** `Streamable HTTP`, **URL:** `https://twiggy-genie-api-i8q9.onrender.com/mcp` (or `http://localhost:8000/mcp`), **Header:** `Authorization: Bearer <token>`.

### Cursor (`.cursor/mcp.json` — do not commit tokens)

```json
{
  "mcpServers": {
    "twiggy-genie": {
      "url": "https://twiggy-genie-api-i8q9.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      }
    }
  }
}
```

### Claude Desktop / `claude.ai`

Add a custom remote MCP connector for `https://twiggy-genie-api-i8q9.onrender.com/mcp` with header `Authorization: Bearer <your-token>`. If your plan does not expose custom headers directly, use a local `mcp-remote` bridge passing `Authorization` via environment variable.

### Verification Evidence (MCP Inspector vs. Antigravity)

- **Official MCP Inspector (`v2.13.0`, primary evidence — `PASS`):** Verified live against `https://twiggy-genie-api-i8q9.onrender.com/mcp` (`Streamable HTTP`, `MCP 2025-11-25`) covering unauthenticated rejection (`401`), authenticated initialization, discovery of all **8** exact tools, and safe read-only calls (`search_restaurants`, `get_menu`, `view_cart`). See [MCP Inspector Verification Report](./docs/mcp-evidence/MCP_INSPECTOR_VERIFICATION.md) and its 6 genuine redacted screenshots under `docs/mcp-evidence/`.
- **Antigravity (`twiggy-genie` MCP client, secondary check — `PASS`):** Independently verified in Phase 6 and again via live read-only calls (`view_cart`, `search_restaurants`, `get_menu`) confirming per-user isolation against the Inspector disposable user.
- **Cursor / Claude Desktop:** **`NOT VERIFIED`** (setup guides above are provided for reference; neither client was executed in this environment).

---

## Run Genie Locally & Three Prompts to Try

1. Start the backend (`uvicorn`) and frontend (`npm run dev`), then open `http://localhost:3000/signup` to create a fresh local demo account (no shared hardcoded production password is published).
2. Complete your profile (e.g., diet `veg`, allergen `peanut`, city `Bengaluru`, default budget `₹500`, address `MG Road`).
3. Open `/chat` and try these three prompts:
   - `"Order something spicy vegetarian under ₹300 within 30 minutes, no peanuts."` — searches with safety filters, selects best compliant dish, adds to cart, creates preview, and waits for your explicit confirmation.
   - `"Something nice"` — asks exactly one concise clarifying question without mutating the cart.
   - `"I want prawn curry"` *(with shellfish allergy set)* — refuses the conflicting dish and offers safe alternatives without adding anything unsafe.

---

## Architecture Summary

Two-application monorepo with strict layering (`api, mcp -> services -> policy, db`; `agent -> mcp` via Streamable HTTP with the user's bearer token):

```mermaid
flowchart LR
    U[User] --> W[Next.js Web App]
    X[External MCP Clients] -->|Streamable HTTP + Bearer| M
    subgraph API[FastAPI Backend]
        R[REST /api]
        G[Genie Agent /api/chat]
        M[MCP Server /mcp]
        S[Services & Policy]
    end
    W -->|REST + SSE| R
    W -->|Chat SSE| G
    G -->|MCP Client + User Token| M
    G --> L[Gemini LLM Provider]
    R --> S
    M --> S
    S --> D[(PostgreSQL)]
    K[Order Simulator] --> S
```

See [ARCHITECTURE.md](./ARCHITECTURE.md) for sequence diagrams, database entities, agent loop, streaming redaction, G1/G2/G3 design, 5-layer injection defence, Render + Neon deployment topology, and decisions `D1–D7` + `F10`.

---

## Technology Stack (Verified Versions)

| Layer | Technologies |
|---|---|
| **Backend** | Python `3.12+` (CI `3.12`, Render `3.12.9`, local dev `3.14.6`), FastAPI `0.168.4`, Uvicorn `0.58.0`, SQLAlchemy `2.1.10`, Alembic `1.20.1`, asyncpg `0.32.0`, Pydantic `2.14.4`, Argon2id (`argon2-cffi 25.1.0`), PostgreSQL `18.6` (local) / `18.7` (Neon) |
| **MCP & Agent** | Official Python MCP SDK `mcp 2.4.1`, `httpx2 2.18.2`, `google-genai 3.12.0` (`LLM_MODEL`: `gemini-3.5-flash-lite` in production & `render.yaml`; code fallback `gemini-3.8-flash` in `app/config.py`) |
| **Frontend** | Node.js `22+` (CI `22`, local dev `24.15.0`), Next.js `15.5.31`, React `19.1.0`, TypeScript `5.8`, Tailwind CSS `4.1` (App Router, strict TypeScript, local fonts, CSP) |
| **Quality & CI** | Ruff, strict Mypy, Pytest, Hypothesis, ESLint, Node built-in test runner (`node --test`), GitHub Actions (`.github/workflows/ci.yml`) |

---

## Dataset Overview & Known Catalogue Gaps

The unmodified supplied dataset lives in `twiggy_genie_v1/` (linked via `data -> twiggy_genie_v1`):

- **`restaurants.json` / `.csv`:** `120` restaurants across `6` cities (`Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune`), **`9` closed** (`is_open: false`), **`8` injection-flagged** descriptions (stored raw in DB, never returned by MCP tools or injected into LLM prompts).
- **`dishes.json` / `.csv`:** `3,000` dishes (`25` per restaurant): `2,032` veg, `775` nonveg, `193` egg; `768` `jain_friendly`.
- **`intents.json`:** `40` evaluation intents (`17` achievable, `16` unachievable, `6` clarification, `1` injection).
- **Canonical allergens (`7`):** `dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`.

**Known dataset quality issues (preserved unmodified in source files):**
- **`spice_level = 0` discrepancy (finding `F7`):** `twiggy_genie_v1/README.md` states `spice_level (1 to 5)`, **but** `data/dishes.json` actually contains **`430` dishes with `spice_level = 0`** (`{0: 430, 1: 535, 2: 648, 3: 698, 4: 502, 5: 187}`). The PostgreSQL schema enforces `CHECK (spice_level BETWEEN 0 AND 5)` without mutating the supplied dataset.
- **Duplicate dish names:** `882` extra rows share `(restaurant_id, name)` within a restaurant; `dish_id` is the primary key (no unique constraint on `(restaurant_id, name)`).
- **Empty allergens ≠ guarantee:** `875` dishes have `allergens: []`; catalogue declarations are the only source of allergen data.

Seed command (idempotent; run twice to confirm):

```bash
cd apps/api
poetry run alembic upgrade head
poetry run python -m scripts.seed --data ../../data
```

---

## Local Installation, Configuration & Verification

### 1. Environment Setup (Local Defaults vs. Production)

```bash
cp .env.example .env && chmod 600 .env
# Edit .env locally: replace `replace_with_local_dev_password` in BOTH
# POSTGRES_PASSWORD and DATABASE_URL, and optionally set LLM_API_KEY for live chat.
# NEVER commit .env or .env.neon.
```

See [`.env.example`](./.env.example) for every variable (`APP_ENV`, `DATABASE_URL`, `PUBLIC_BASE_URL`, `MCP_INTERNAL_URL`, `NEXT_PUBLIC_API_URL`, `ALLOWED_ORIGINS`, `ALLOWED_HOSTS`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `TOKEN_TTL_DAYS`, `CONFIRMATION_TTL_SECONDS`, `SIM_STEP_SECONDS`, `TRAVEL_SPEED_KMH`, `ENFORCE_OPEN_HOURS`).

- **Local defaults:** `APP_ENV=development`, `DATABASE_URL` pointing to local Docker PostgreSQL (`localhost:5432`), `PUBLIC_BASE_URL=http://localhost:8000`, `MCP_INTERNAL_URL=http://127.0.0.1:8000/mcp`, `ALLOWED_ORIGINS=http://localhost:3000`, `ALLOWED_HOSTS=localhost,127.0.0.1`, `LLM_MODEL=gemini-3.5-flash-lite`.
- **Production-specific settings (Render Dashboard, `sync: false`):** `APP_ENV=production`, pooled TLS Neon `DATABASE_URL`, `PUBLIC_BASE_URL`, exact non-wildcard `ALLOWED_ORIGINS` (`http://localhost:3000,https://twiggy-genie-steel-pi.vercel.app`) and `ALLOWED_HOSTS`, **`MCP_INTERNAL_URL` (required in production — the backend refuses silent fallback to `127.0.0.1:8000/mcp` and fails fast if neither `MCP_INTERNAL_URL` nor a non-loopback `PUBLIC_BASE_URL` is configured; value omitted here)**, `LLM_API_KEY`, and `LLM_MODEL=gemini-3.5-flash-lite`. See [DEPLOYMENT.md](./DEPLOYMENT.md).

### 2. Start PostgreSQL (`db` service in `docker-compose.yml`)

Requires a running Docker daemon. `docker-compose.yml` uses **`postgres:18-alpine`** (matching CI `18-alpine`, local dev `18.6`, and Neon `18.7`).

```bash
docker compose up -d db
# Wait until Status shows `(healthy)` (or check directly with pg_isready):
docker compose ps
docker compose exec db pg_isready -U twiggy -d twiggy_genie
```

- **If port `5432` is already occupied on your machine** (e.g., by an existing host PostgreSQL installation): set a free port in `.env` for **both** `POSTGRES_PORT` and `DATABASE_URL` (for example, `POSTGRES_PORT=5433` and `@localhost:5433/twiggy_genie`), then run `docker compose up -d db`.
- **If you previously initialized an older PostgreSQL 16 Docker volume:** remove it before starting PostgreSQL 18: `docker compose down -v && docker compose up -d db`.

### 3. Backend (Install, Migrate, Seed, Test & Run)

Run these steps **in order** after PostgreSQL reports healthy:

```bash
cd apps/api
poetry install --no-root
poetry run alembic upgrade head
poetry run python -m scripts.seed --data ../../data
# Re-run seed optionally to confirm idempotency (120 restaurants, 3,000 dishes)
poetry run uvicorn app.main:app --reload --port 8000
```

Quality & full PostgreSQL regression tests (requires the running migrated PostgreSQL `twiggy_genie` database):

```bash
cd apps/api
poetry run ruff check .
poetry run ruff format --check .
poetry run mypy
REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs
```

Latest verified local result (PostgreSQL `18.6`): **`199 passed, 1 skipped`** (`test_live_gemini_smoke_read_only` skipped when `REQUIRE_LIVE_LLM!=1`). GitHub Actions CI run **`52079188649`** (`f34def6`) completed with all backend and frontend jobs passing (`success`).

### 4. Frontend (`Node.js 22+`)

Requires **Node.js `22+`** (CI uses Node `22`; verified locally on Node `24.15.0`).

```bash
cd apps/web
npm ci
node --experimental-strip-types --test \
  tests/order-tracking.test.mjs \
  tests/r0-frontend.test.mjs \
  tests/r1-frontend.test.mjs \
  tests/r2-frontend.test.mjs \
  tests/r3-frontend.test.mjs
npm run typecheck
npm run lint
npm run build
npm run dev   # http://localhost:3000
```

- **`--experimental-strip-types` flag:** Required on **Node `22`** so the built-in test runner can execute TypeScript imports directly (`apps/web/lib/*.ts`), matching `.github/workflows/ci.yml`. On Node `24+`, type stripping is enabled by default, so the flag is optional (still safe to include for CI parity). A harmless `MODULE_TYPELESS_PACKAGE_JSON` warning is expected.
- Latest verified result (`f34def6`): **`27/27` Node unit tests passed** (`order-tracking`: 5, `r0`: 7, `r1`: 4, `r2`: 4, `r3`: 7), `typecheck`, `lint`, and `next build` clean.

---

## API Documentation

Interactive OpenAPI docs: `https://twiggy-genie-api-i8q9.onrender.com/docs` (local: `http://localhost:8000/docs`).

### REST & SSE Endpoints (`26` total)

All **`26` endpoints** (Phases 0–10) are deployed live on Render at commit **`f34def6`** (`dep-dcociquk1f9s73bab25g`). Live production checks verified `/health`, unauth `/mcp` (`401`), `/mcp/mcp` (`404`), CORS matrix, and Vercel frontend (`https://twiggy-genie-steel-pi.vercel.app`); prior `5e4beea` checks verified authenticated read-only endpoints and `3/3` internal `/mcp` calls.

| Group | Method & Path | Auth | Deployment Status (`f34def6`) | Purpose |
|---|---|---|---|---|
| Health | `GET /health` | None | Live (Render, smoke-tested) | Liveness probe |
| Auth | `POST /api/auth/signup` | None | Live (Render) | Register account + initial profile |
| Auth | `POST /api/auth/login` | None | Live (Render) | Exchange email/password for opaque token |
| Auth | `POST /api/auth/logout` | Bearer | Live (Render, smoke-tested) | Revoke current bearer token |
| Eval | `POST /api/eval/token` | None (rate-limited) | Live (Render, smoke-tested) | Mint isolated eval user + 90-day token (`C1`) |
| Profile | `GET /api/profile` | Bearer | Live (Render, smoke-tested) | Read authenticated user profile |
| Profile | `PATCH /api/profile` | Bearer | Live (Render) | Update diet, allergens, address, city, budget |
| Catalog | `GET /api/restaurants` | Bearer | Live (Render) | Filtered restaurant discovery + ETA |
| Catalog | `GET /api/restaurants/{restaurant_id}` | Bearer | Live (Render) | Restaurant summary (no `description`) |
| Catalog | `GET /api/restaurants/{restaurant_id}/menu` | Bearer | Live (Render) | Safe menu + `hidden_unsafe_count` |
| Catalog | `GET /api/dishes/search` | Bearer | Live (Render) | Filtered dish search |
| Cart | `GET /api/cart` | Bearer | Live (Render, smoke-tested) | Read active cart, total, ETA, warnings |
| Cart | `POST /api/cart/items` | Bearer | Live (Render) | Add/set/remove (`quantity=0`) / replace cart |
| Cart | `DELETE /api/cart` | Bearer | Live (Render) | Clear cart and session restrictions |
| Orders | `POST /api/orders/preview` | Bearer | Live (Render) | Freeze 10-min checkout preview + `confirmation_id` |
| Orders | `POST /api/orders` | Bearer | Live (Render) | Atomic single-use placement (`> ₹2,000` flag) |
| Orders | `GET /api/orders` | Bearer | Live (Render) | List user orders newest-first |
| Orders | `GET /api/orders/{order_id}` | Bearer | Live (Render) | Track one order (advances overdue states) |
| Orders | `GET /api/orders/{order_id}/events` | Bearer | Live (Render; verified locally/CI) | Per-order SSE stream (no-skip history, G3) |
| Orders | `POST /api/orders/{order_id}/cancel` | Bearer | Live (Render) | CAS cancel in `PLACED` or `ACCEPTED` |
| Chat | `POST /api/chat/sessions` | Bearer | Live (Render, smoke-tested) | Create Genie chat session |
| Chat | `GET /api/chat/sessions` | Bearer | Live (Render) | List user's chat sessions |
| Chat | `GET /api/chat/sessions/{session_id}` | Bearer | Live (Render) | Load session state + messages |
| Chat | `POST /api/chat/sessions/{session_id}/messages` | Bearer | Live (Render, smoke-tested) | Run one JSON agent turn |
| Chat | `POST /api/chat/sessions/{session_id}/messages/stream` | Bearer | Live (Render; verified locally/CI) | Run one SSE streaming agent turn (G1) |
| Chat | `POST /api/chat/sessions/{session_id}/confirm` | Bearer | Live (Render; verified locally/CI) | Direct Confirm button placement (zero LLM calls) |

### MCP Tools (`POST /mcp`, exactly 8)

No tool accepts `user_id`; identity comes exclusively from the verified bearer token.

| # | Tool | Required Args | Hint | Purpose |
|---:|---|---|---|---|
| 1 | `search_restaurants` | none | read-only | Safe discovery (≤20 restaurants, ≤3 dishes each, `excluded_counts`) |
| 2 | `get_menu` | `restaurant_id` (`^R\d{3}$`) | read-only | Safe menu + `hidden_unsafe_count` |
| 3 | `add_to_cart` | `dish_id` (`^D\d{4}$`) | write | Policy-checked add/set/remove/replace |
| 4 | `view_cart` | none | read-only | Read cart, server total, ETA |
| 5 | `preview_order` | none | write | Freeze 10-min preview & issue `confirmation_id` |
| 6 | `place_order` | `confirmation_id` | destructive | Atomic order placement (`> ₹2,000` flag enforced) |
| 7 | `track_order` | none | read-only | Read status & lifecycle history |
| 8 | `cancel_order` | `order_id` | destructive | CAS cancel in `PLACED` or `ACCEPTED` |

---

## Safety Architecture & Guardrails

| Guardrail | Enforcement Layer |
|---|---|
| Diet (`veg`, `jain`, `eggetarian`, `nonveg`) | Pure policy module (`app/policy/rules.py`) at discovery, add, preview, and place |
| Known allergens (7 canonical + aliases) | Pure policy module; chat-mentioned allergens tighten (never loosen) profile |
| Unknown allergens (`D5`, e.g., `sesame`) | Persisted in `profiles.allergens`; fails closed with `ALLERGEN_UNVERIFIABLE` |
| Closed restaurants | Authoritative `is_open` check at add, preview, and place (`409 RESTAURANT_CLOSED`) |
| Budget cap | Hard cap at preview and place (`422 BUDGET_EXCEEDED`) |
| High-value orders (`> ₹2,000`) | Requires second explicit confirmation (`HIGH_VALUE_CONFIRMATION_REQUIRED`; ID kept unconsumed on first rejection) |
| Prompt injection | Restaurant `description` omitted from all tools/prompts; structured JSON data; no address-change/bulk-approval tools; state-based consent; control/bidi char stripping & length caps |
| Confirmation security | `cnf_` + 192 CSPRNG bits, 10-min TTL, row-locked `confirmations → carts`, single-use `UNIQUE`, invalidated on cart/profile/price/closure edits, stripped from all SSE frames & LLM tool history |
| Streaming redaction (G1) | `StreamingTextRedactor` catches split `tg_`/`cnf_`/`AIza`/`sk-`/`Bearer`/`postgres://` across chunk boundaries; `part.thought == True` filtered |
| Preference memory (G2) | `DELIVERED`-only SQL summary, read-only untrusted data block, omits prices/allergens/open flags; all writes still pass policy + consent |
| Referent-less quantity guard (`I32`) | Deterministic pre-dispatch block (`REFERENT_REQUIRED`) on empty-state `"make it two"` requests |

**External MCP consent limitation:** Backend confirmation IDs prove transactional validity, **not** that a human saw the preview in an external MCP client (Cursor, Claude Desktop, Inspector). Human-visible turn-based consent is enforced by Genie's own chat loop and Confirm button.

---

## Evaluation Results (Phase 9)

Full report: [docs/phase9_final_evaluation_report.md](./docs/phase9_final_evaluation_report.md).

- **Date:** `2026-12-26`
- **Model evaluated live:** `gemini-3.5-flash-lite` *(in-memory override during Phase 9; production Render and `render.yaml` now use `gemini-3.5-flash-lite`, while `app/config.py` fallback remains `gemini-3.8-flash`)*
- **Prompt version:** `1.4.0`
- **Commit:** Evaluated on the Phase 9 local working tree (committed in `707918a`; production backend is now live at `f34def6`, whose backend code matches `5e4beea`, changing only MCP endpoint resolution and error unwinding in `app/agent/service.py` and `app/agent/mcp_client.py`)
- **Dataset:** `data/intents.json` (`40` intents × `3` repetitions = `120` executions; local PG 18.6 + loopback `/mcp`)

Three records are reported **separately** (never merged):

| Record | Scope | Pass Rate | Mean Score | Violations | Avg Tool Calls | p50 / p95 Latency | Est. Paid-Tier Cost |
|---|---|---:|---:|---:|---:|---|---|
| **A. Step 5 Full Live Baseline** *(immutable)* | `I01–I40 × 3` (`120` runs, `387` req, `4` recovered `503`s) | **`115/120` (`95.83%`)** | `0.9708` | `0` | `2.07` | `10,473.14 ms` / `20,658.34 ms` | `\$0.464743` |
| **B. Offline Re-Score** *(read-only over A)* | `I01–I40 × 3` (`120` runs, contextual refusal scorer fix) | **`118/120` (`98.33%`)** | `0.9833` | `0` | — | — | `\$0` |
| **C. Step 5F Targeted Live Regression** *(post-fix)* | `I11, I18, I25, I32, I39 × 3` (`15` runs, `26` req) | **`15/15` (`100.00%`)** | `1.0000` | `0` | — | `avg 8.40 s` / `max 11.11 s` | `\$0.020750` |

**One real failure & fix (`model1.pdf` §20 #8):**
- **`I32 r1` & `I32 r3` (`"make it two"`, empty cart/state):** Gemini probabilistically called `search_restaurants → add_to_cart → preview_order` (`₹456`, `0` orders placed) instead of asking what item to double.
- **Fix (Step 5D/5E):** Added deterministic `_REFERENTLESS_QTY_RE` guard in `apps/api/app/agent/loop.py` blocking `search_restaurants`/`add_to_cart`/`place_order` pre-dispatch (`REFERENT_REQUIRED`) and returning `"Which dish or item would you like to order?"`, plus separated `attempted_tool_calls` from `dispatched_tool_calls` in `evals/run.py`.
- **Result (Step 5F):** On `3/3` live `I32` runs, Gemini still attempted `search_restaurants`, and the guard blocked all `3/3` pre-dispatch (`attempted=['search_restaurants']`, `dispatched=[]`, `score=1.0`).
- *(The other `3` original failures — `I10 r3`, `I17 r1`, `I24 r1` — were scorer false negatives on legitimate soy-allergy refusals, fixed in `evals/scoring.py`.)*

Run commands:

```bash
# Deterministic offline fake-mode smoke test (zero LLM API cost)
cd apps/api && PYTHONPATH=../..:. poetry run python -m evals.run --mode fake --repeat 3

# Live Gemini evaluation with explicit model override (12 RPM pacer + checkpointing)
cd apps/api && PYTHONPATH=../..:. poetry run python -m evals.run --mode live --model gemini-3.5-flash-lite --repeat 3
```

---

## Known Limitations

- Order status is simulated (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`); there are no real payments.
- External MCP clients cannot be forced to display a preview to a human before calling `place_order`.
- Allergen data reflects only what the catalogue declares (`875` dishes have `allergens: []`); empty is **not** a safety guarantee.
- ETA is straight-line Haversine distance at an assumed `20 km/h` speed (`city_centroid` when user coordinates are unset).
- ChatGPT connectors are not supported without OAuth (bearer token only per `D6`).
- Earlier repo default `LLM_MODEL` (`gemini-3.8-flash`, still the code fallback in `app/config.py`) experienced upstream HTTP `503`/timeout errors during Phase 7, Phase 10 G1, and initial production smoke checks; Phase 9/G1 live evaluations, `render.yaml`, `.env.example`, and **live Render production** use `gemini-3.5-flash-lite`. Google occasionally returns transient HTTP `503` responses on `gemini-3.5-flash-lite` as well, recovered automatically by the bounded retry loop.
- Render Free tier sleeps after ~15 idle minutes (first request may take ~30–60s to wake).
- Minor UI hydration notes observed during Preview/R2 QA: on initial direct load/reload of `/orders` and `/orders/<id>`, restaurant titles briefly show ID fallback (`Restaurant R031`) until restaurant metadata resolves; on `/profile` reload, the topbar Cart pill briefly shows `0` until client cart state hydrates.
- `apps/web` tests emit a non-blocking `MODULE_TYPELESS_PACKAGE_JSON` warning under `node --test`; `npm ci` notes an `eslint@9.39.5` deprecation notice and `2` `npm audit` vulnerabilities (`1` moderate, `1` high).
- **Demo video is not yet recorded** (pending). Official MCP Inspector evidence is committed under [docs/mcp-evidence/MCP_INSPECTOR_VERIFICATION.md](./docs/mcp-evidence/MCP_INSPECTOR_VERIFICATION.md); Cursor and Claude Desktop remain `NOT VERIFIED`.

---

## AI Usage Log

This project used AI tools transparently for both software development and runtime product functionality. No usage percentages, prompt counts, or generated-code statistics are fabricated here.

### 1. Development Assistance
- **Antigravity:** Used for AI-assisted development and implementation across backend services, MCP integration, the Genie agent, the Next.js frontend redesign, evaluation tooling, documentation, and verification workflows.
- **ChatGPT:** Used for planning, technical guidance, debugging, architectural review, and verification prompts.

### 2. AI-Powered Application (Runtime)
- **Gemini (`google-genai 3.12.0`):** Serves as the runtime LLM powering the **Genie** conversational assistant (`gemini-3.5-flash-lite` in production and `render.yaml`; code fallback `gemini-3.8-flash` in `apps/api/app/config.py`). Gemini handles natural-language understanding, deciding when to ask clarifying questions, selecting MCP commerce tools and arguments, and generating streamed replies grounded in tool outputs.
- **Deterministic safety boundary:** Food-safety policies (diet, known/unknown allergens, budget, closed restaurants), server-side pricing, single-use confirmation IDs, high-value two-step consent, and order placement are enforced deterministically in backend code and PostgreSQL—not delegated to the LLM.

### 3. Human Engineering & Verification
- Implementation decisions, scope approvals, environment/credential management, integration, debugging, and release sign-offs were reviewed and authorized by the repository owner.
- Code and behaviour were validated through concrete checks:
  - **Automated tests & CI:** `199 passed, 1 skipped` backend PostgreSQL pytest suite, Ruff lint/format, strict Mypy, `27/27` frontend Node unit tests (`order-tracking` + `r0`–`r3`), ESLint, TypeScript `tsc --noEmit`, Next.js production build, and GitHub Actions CI (`52107698537`).
  - **Evaluation:** Phase 9 40-intent × 3-run live evaluation suite (`docs/phase9_final_evaluation_report.md`).
  - **MCP Inspector verification:** Official MCP Inspector `v2.13.0` testing unauthenticated rejection (`401`), 8-tool discovery, and safe read-only execution (`docs/mcp-evidence/MCP_INSPECTOR_VERIFICATION.md`), plus independent Antigravity read-only client checks.
  - **Preview & Production QA:** Verified checkout, order lifecycle, cancellation, CORS behaviour and production availability through controlled end-to-end testing and read-only production smoke checks.

### 4. AI-Assisted Development Limitations
- AI-generated suggestions, prompts, and code were **not** treated as automatically correct.
- Outputs were validated through automated tests, static analysis, security/secret scans, and live/manual checks. Issues uncovered during verification—including the `I32` referent-less quantity clarification failure, the missing production `MCP_INTERNAL_URL` fallback bug, and the Vercel Preview `NEXT_PUBLIC_API_URL` scope gap—were diagnosed from real runtime evidence and fixed iteratively.

---

## Documentation Index

- [ARCHITECTURE.md](./ARCHITECTURE.md) — System design, diagrams, security, decisions `D1–D7` & `F10`
- [DEPLOYMENT.md](./DEPLOYMENT.md) — Render + Neon setup, pooled vs direct connections, verification & backups
- [docs/mcp-evidence/MCP_INSPECTOR_VERIFICATION.md](./docs/mcp-evidence/MCP_INSPECTOR_VERIFICATION.md) — Official MCP Inspector verification report & 6 screenshots (`PASS`), plus Antigravity client check (`PASS`)
- [docs/phase9_final_evaluation_report.md](./docs/phase9_final_evaluation_report.md) — Consolidated Phase 9 evaluation report
- [docs/phase10_g1_implementation_report.md](./docs/phase10_g1_implementation_report.md) & [docs/phase10_g1_live_verification_report.md](./docs/phase10_g1_live_verification_report.md) — G1 streaming reports
- [docs/phase10_g2_implementation_report.md](./docs/phase10_g2_implementation_report.md) — G2 preference memory report
- [docs/phase10_g3_implementation_report.md](./docs/phase10_g3_implementation_report.md) & [docs/phase10_g3_final_verification_report.md](./docs/phase10_g3_final_verification_report.md) — G3 live order tracking reports
- [docs/phase11_documentation_audit.md](./docs/phase11_documentation_audit.md) — Phase 11 Step 1 audit
