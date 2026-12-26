# Twiggy Genie

AI-powered food ordering platform where natural-language ordering meets deterministic backend safety guarantees.

> **Project status:** Phases 0–10 are **implemented and verified locally** against PostgreSQL 18.6 (`195 passed, 1 skipped` pytest, `5/5` Node unit tests, Next.js `15.5.31` build green). **Deployed production backend (Phase 6, commit `66cb1fd`):** Render API + mounted `/mcp` server backed by Neon PostgreSQL 18.7. Phases 7–10 (Genie agent, Next.js web app, evals, G1–G3) are implemented locally and pending push/redeploy and web-app hosting.

---

## Features & Honest Implementation Status

### Mandatory Requirements (`M1–M6`)

| ID | Feature | Local Status | Deployed Status (`66cb1fd`) |
|---|---|---|---|
| **M1** | Signup, login, logout, profile (diet, allergens, city, address, default budget), strict per-user isolation, opaque bearer tokens | Implemented & verified | Deployed |
| **M2** | Safe restaurant discovery, menus, dish search, Haversine ETA, locked cart, 5-state order lifecycle simulator, closed-restaurant rejection | Implemented & verified | Deployed |
| **M3** | Official `mcp 2.4.1` server at `/mcp`, exactly 8 typed tools, bearer auth per user, single-use confirmation IDs | Implemented & verified | Deployed |
| **M4** | Genie multi-turn agent (`app/agent/`), clarifying questions, preview before order, explicit `"yes"` / Confirm button consent gate | Implemented & verified | Pending push/redeploy |
| **M5** | Deterministic code-level diet, known & unknown allergen (D5), closed-restaurant, budget, `> ₹2,000` high-value, and prompt-injection guardrails | Implemented & verified | Backend enforced; agent layer pending push |
| **M6** | Reproducible 40-intent × 3-run evaluation runner (`evals/run.py`) scored from PostgreSQL state | Implemented & verified | Local artifact (`docs/phase9_final_evaluation_report.md`) |

### Good-to-Have Requirements (`G1–G3`)

| ID | Feature | Local Status | Notes |
|---|---|---|---|
| **G1** | True incremental token streaming & readable expandable tool traces | Implemented & verified (`PASS`) | Verified offline (`192 passed, 1 skipped`) and live via temporary `gemini-3.5-flash-lite` override (`gemini-3.8-flash` had upstream 503/timeouts) |
| **G2** | Preference memory from past **delivered** orders only (SQL summary passed as untrusted data) | Implemented & verified (`PASS`) | Verified offline/deterministic (`195 passed, 1 skipped`); live Gemini demo pending |
| **G3** | Live order tracking in chat via per-order SSE (`PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED`) + cancel while allowed | Implemented & verified (`PASS`) | Verified via backend catch-up test, `5/5` Node unit tests, and live local browser E2E walkthrough |

### Bonus Requirements (`B1–B4`)

| ID | Feature | Status |
|---|---|---|
| **B1** | Voice input/output | Not implemented |
| **B2** | Hinglish extended support | Not implemented |
| **B3** | Group orders via shared link | Not implemented |
| **B4** | Time-of-day or weather suggestions | Not implemented |

---

## Deployment Links

- **Backend API (Render, Phase 6):** `https://twiggy-genie-api-i8q9.onrender.com`
- **OpenAPI Docs (`/docs`):** `https://twiggy-genie-api-i8q9.onrender.com/docs`
- **Remote MCP Endpoint (Streamable HTTP):** `https://twiggy-genie-api-i8q9.onrender.com/mcp`
- **Web Application (`apps/web/`):** Not yet deployed (runs locally at `http://localhost:3000`; hosting planned)
- **Demo Video:** Pending (not yet recorded)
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

Response (`200 OK`): `{"token": "tg_..."}` — keep tokens private; never commit or paste them into public logs. For local testing, replace the host with `http://localhost:8000`.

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

### Antigravity (Verified in Phase 6)

Verified connected to `https://twiggy-genie-api-i8q9.onrender.com/mcp` via Streamable HTTP + Bearer auth, exposing all **8** exact tools (`search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`).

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
| **MCP & Agent** | Official Python MCP SDK `mcp 2.4.1`, `httpx2 2.18.2`, `google-genai 3.12.0` (`LLM_MODEL` default `gemini-3.8-flash`) |
| **Frontend** | Next.js `15.5.31`, React `19.1.0`, TypeScript `5.8`, Tailwind CSS `4.1` (App Router, strict TypeScript, local fonts, CSP) |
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

### 1. Environment Setup

```bash
cp .env.example .env && chmod 600 .env
# Edit .env locally: replace `replace_with_local_dev_password` in BOTH
# POSTGRES_PASSWORD and DATABASE_URL, and optionally set LLM_API_KEY for live chat.
# NEVER commit .env or .env.neon.
```

See [`.env.example`](./.env.example) for every variable (`APP_ENV`, `DATABASE_URL`, `PUBLIC_BASE_URL`, `MCP_INTERNAL_URL`, `NEXT_PUBLIC_API_URL`, `ALLOWED_ORIGINS`, `ALLOWED_HOSTS`, `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY`, `TOKEN_TTL_DAYS`, `CONFIRMATION_TTL_SECONDS`, `SIM_STEP_SECONDS`, `TRAVEL_SPEED_KMH`, `ENFORCE_OPEN_HOURS`).

### 2. Start PostgreSQL (`db` service in `docker-compose.yml`)

```bash
docker compose up -d db
# Wait until Status shows `(healthy)` (or check directly with pg_isready):
docker compose ps
docker compose exec db pg_isready -U twiggy -d twiggy_genie
```

*(Note: `docker-compose.yml` uses `postgres:18-alpine` matching CI `18-alpine`, local dev `18.6`, and Neon `18.7`. If you previously initialized an older PostgreSQL 16 Docker volume, remove it before upgrading: `docker compose down -v && docker compose up -d db`.)*

### 3. Backend (Migrate, Seed & Run)

```bash
cd apps/api
poetry install --no-root
poetry run alembic upgrade head
poetry run python -m scripts.seed --data ../../data
poetry run uvicorn app.main:app --reload --port 8000
```

Quality & full PostgreSQL regression tests (requires running local PostgreSQL `twiggy_genie`):

```bash
cd apps/api
poetry run ruff check .
poetry run ruff format --check .
poetry run mypy
REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs
```

Latest verified local result: **`195 passed, 1 skipped`** (`test_live_gemini_smoke_read_only` skipped when `REQUIRE_LIVE_LLM!=1`).

### 4. Frontend

```bash
cd apps/web
npm ci
node --test tests/order-tracking.test.mjs
npm run typecheck
npm run lint
npm run build
npm run dev   # http://localhost:3000
```

Latest verified local result: **`5/5` Node unit tests passed**, `typecheck`, `lint`, and `next build` clean.

---

## API Documentation

Interactive OpenAPI docs: `https://twiggy-genie-api-i8q9.onrender.com/docs` (local: `http://localhost:8000/docs`).

### REST & SSE Endpoints (`26` total)

`19` endpoints (Phases 0–6) are deployed live on Render (`66cb1fd`); `7` endpoints (Phases 7–10) are implemented and verified locally and **await production redeployment**.

| Group | Method & Path | Auth | Deployment Status | Purpose |
|---|---|---|---|---|
| Health | `GET /health` | None | Live (Render) | Liveness probe |
| Auth | `POST /api/auth/signup` | None | Live (Render) | Register account + initial profile |
| Auth | `POST /api/auth/login` | None | Live (Render) | Exchange email/password for opaque token |
| Auth | `POST /api/auth/logout` | Bearer | Live (Render) | Revoke current bearer token |
| Eval | `POST /api/eval/token` | None (rate-limited) | Live (Render) | Mint isolated eval user + 90-day token (`C1`) |
| Profile | `GET /api/profile` | Bearer | Live (Render) | Read authenticated user profile |
| Profile | `PATCH /api/profile` | Bearer | Live (Render) | Update diet, allergens, address, city, budget |
| Catalog | `GET /api/restaurants` | Bearer | Live (Render) | Filtered restaurant discovery + ETA |
| Catalog | `GET /api/restaurants/{restaurant_id}` | Bearer | Live (Render) | Restaurant summary (no `description`) |
| Catalog | `GET /api/restaurants/{restaurant_id}/menu` | Bearer | Live (Render) | Safe menu + `hidden_unsafe_count` |
| Catalog | `GET /api/dishes/search` | Bearer | Live (Render) | Filtered dish search |
| Cart | `GET /api/cart` | Bearer | Live (Render) | Read active cart, total, ETA, warnings |
| Cart | `POST /api/cart/items` | Bearer | Live (Render) | Add/set/remove (`quantity=0`) / replace cart |
| Cart | `DELETE /api/cart` | Bearer | Live (Render) | Clear cart and session restrictions |
| Orders | `POST /api/orders/preview` | Bearer | Live (Render) | Freeze 10-min checkout preview + `confirmation_id` |
| Orders | `POST /api/orders` | Bearer | Live (Render) | Atomic single-use placement (`> ₹2,000` flag) |
| Orders | `GET /api/orders` | Bearer | Live (Render) | List user orders newest-first |
| Orders | `GET /api/orders/{order_id}` | Bearer | Live (Render) | Track one order (advances overdue states) |
| Orders | `GET /api/orders/{order_id}/events` | Bearer | Local (pending redeploy) | Per-order SSE stream (no-skip history, G3) |
| Orders | `POST /api/orders/{order_id}/cancel` | Bearer | Live (Render) | CAS cancel in `PLACED` or `ACCEPTED` |
| Chat | `POST /api/chat/sessions` | Bearer | Local (pending redeploy) | Create Genie chat session |
| Chat | `GET /api/chat/sessions` | Bearer | Local (pending redeploy) | List user's chat sessions |
| Chat | `GET /api/chat/sessions/{session_id}` | Bearer | Local (pending redeploy) | Load session state + messages |
| Chat | `POST /api/chat/sessions/{session_id}/messages` | Bearer | Local (pending redeploy) | Run one JSON agent turn |
| Chat | `POST /api/chat/sessions/{session_id}/messages/stream` | Bearer | Local (pending redeploy) | Run one SSE streaming agent turn (G1) |
| Chat | `POST /api/chat/sessions/{session_id}/confirm` | Bearer | Local (pending redeploy) | Direct Confirm button placement (zero LLM calls) |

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
- **Model evaluated live:** `gemini-3.5-flash-lite` *(in-memory override; `.env` default remains `gemini-3.8-flash`, which experienced upstream HTTP 503/timeout capacity errors)*
- **Prompt version:** `1.4.0`
- **Commit:** Local working tree (Phases 7–10 pending commit; `origin/main` at `66cb1fd`)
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
- Configured default `gemini-3.8-flash` experienced upstream HTTP `503`/timeout errors during Phase 7 and Phase 10 G1 live checks; Phase 9 and G1 live verification used an explicit in-memory `gemini-3.5-flash-lite` override while leaving `.env` unchanged.
- Live browser E2E during Phase 10 G3 verification observed a minor pre-existing client cart-sync timing issue after assistant `add_to_cart` + `preview_order` (documented in [docs/phase10_g3_final_verification_report.md](./docs/phase10_g3_final_verification_report.md)).
- Next.js web app deployment and demo video are pending.

---

## Documentation Index

- [ARCHITECTURE.md](./ARCHITECTURE.md) — System design, diagrams, security, decisions `D1–D7` & `F10`
- [DEPLOYMENT.md](./DEPLOYMENT.md) — Render + Neon setup, pooled vs direct connections, verification & backups
- [docs/phase9_final_evaluation_report.md](./docs/phase9_final_evaluation_report.md) — Consolidated Phase 9 evaluation report
- [docs/phase10_g1_implementation_report.md](./docs/phase10_g1_implementation_report.md) & [docs/phase10_g1_live_verification_report.md](./docs/phase10_g1_live_verification_report.md) — G1 streaming reports
- [docs/phase10_g2_implementation_report.md](./docs/phase10_g2_implementation_report.md) — G2 preference memory report
- [docs/phase10_g3_implementation_report.md](./docs/phase10_g3_implementation_report.md) & [docs/phase10_g3_final_verification_report.md](./docs/phase10_g3_final_verification_report.md) — G3 live order tracking reports
- [docs/phase11_documentation_audit.md](./docs/phase11_documentation_audit.md) — Phase 11 Step 1 audit
