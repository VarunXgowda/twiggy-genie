# Twiggy Genie — Production Deployment Guide (Neon + Render)

> **Actual Deployment Status (Production Live at commit `f34def6`):**
> - **GitHub Repository:** `https://github.com/VarunXgowda/twiggy-genie` (`origin/main` at `f34def6ae456a5a6a77909fca8e64be3542f141a`)
> - **Vercel Frontend (`apps/web/`):** `https://twiggy-genie-steel-pi.vercel.app` — **live** (deploy `dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`, `Ready`, Warm Bazaar Editorial redesign)
> - **Render API & MCP Server:** `https://twiggy-genie-api-i8q9.onrender.com` (`/health`, `/docs`, `/mcp`) — **live** (deploy `dep-dcociquk1f9s73bab25g`, `Live`, `ALLOWED_ORIGINS=http://localhost:3000,https://twiggy-genie-steel-pi.vercel.app`, `MCP_INTERNAL_URL` configured, `LLM_MODEL=gemini-3.5-flash-lite`)
> - **Neon PostgreSQL:** Project `twiggy-genie-prod` (`neondb`, PostgreSQL `18.7`, AWS Asia Pacific 1 Singapore, Free plan) — **migrated & seeded** (`120` restaurants, `3,000` dishes).
> - **GitHub Actions CI:** Run `52079188649` (`f34def6`), `51944191259` (`5e4beea`), and `51939068393` (`707918a`) completed with `success`.
> - **Order verification scope:** Production smoke checks after releasing `f34def6` were strictly read-only. Full simulated order placement, live SSE tracking, and cancellation were verified on Vercel Preview (`ord_gPCRIb4if1A1tAnbJDhJkg`, `PLACED → ACCEPTED → CANCELLED`, zero duplicates) and earlier Phase 11C Production QA (`ord_5o5LlER8lcWQnBGe2-xIVw`, `DELIVERED`).

---

## 1. Cost & Free-Tier Summary

| Service | Plan | Typical Cost | Operational Limitations |
|---|---|---|---|
| **Neon PostgreSQL** | Free | \$0/mo | Storage/compute quotas apply; scales to zero when idle. Check current Neon pricing before upgrading. |
| **Render Web Service** | Free | \$0/mo | Sleeps after ~15 idle minutes (~1 min cold start); `preDeployCommand` unavailable on Free (run migrations locally using Neon direct URL). |
| **Render Starter** *(optional)* | Starter | ~\$7/mo | Always-on (no cold starts); requires explicit approval before enabling. |

Both Render and Neon are deployed in nearby regions (Singapore).

---

## 2. Neon Database Configuration (Pooled vs. Direct)

| Connection Type | Used For | Notes |
|---|---|---|
| **Direct connection** | Alembic migrations, idempotent seeding, `pg_dump` backups | Never use pooled URL for DDL/migrations. Store locally only in `.env.neon` (`chmod 600`, gitignored). |
| **Pooled connection (`-pooler`)** | Render runtime `DATABASE_URL` | `app/db/session.py` automatically normalizes `postgres://`/`postgresql://` → `postgresql+asyncpg://`, maps `sslmode=require` → `ssl=require`, strips `channel_binding`, and sets `statement_cache_size=0` (asyncpg) + `prepared_statement_cache_size=0` (SQLAlchemy dialect) for PgBouncer compatibility. |

### Run Migrations & Seed (Direct Connection Only)

```bash
cd /Users/varungowdag/Documents/Twiggy/apps/api
read -rsp "Paste Neon DIRECT DATABASE_URL (hidden): " DATABASE_URL && echo
export DATABASE_URL

# 1. Verify target is Neon (NOT localhost!)
poetry run python -c '
import asyncio
from sqlalchemy import text
from app.db.session import create_engine_from_url
async def main():
    e = create_engine_from_url()
    async with e.connect() as c:
        print(await c.scalar(text("SELECT current_database(), current_user, inet_server_addr()")))
    await e.dispose()
asyncio.run(main())
'

# 2. Apply migrations & verify head
poetry run alembic upgrade head
poetry run alembic current   # expect: 0001_initial_schema (head)

# 3. Seed catalogue (idempotent; run twice to verify)
poetry run python -m scripts.seed --data ../../data
poetry run python -m scripts.seed --data ../../data
unset DATABASE_URL
```

Expected counts: **120** restaurants, **3,000** dishes (`25` each), **9** closed, **8** injection-flagged, `430` dishes with `spice_level = 0`, `0` duplicates/orphans.

---

## 3. Render Web Service Configuration (`render.yaml`)

- **Service Name:** `twiggy-genie-api`
- **Repository:** `https://github.com/VarunXgowda/twiggy-genie` (`main`)
- **Root Directory:** `apps/api`
- **Build Command:** `pip install --no-cache-dir poetry==2.4.1 && poetry config virtualenvs.create false && poetry install --only main --no-interaction --no-ansi --no-root`
- **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- **Health Check Path:** `/health`
- **Instances:** `1` (required for the single-instance simulator & rate limiter)
- **Plan:** `free`

### Environment Variables (Local Defaults vs. Production — Never Commit Secrets)

| Variable | Local Default (`.env.example`) | Production Setting (Render Dashboard) |
|---|---|---|
| `APP_ENV` | `development` | `production` |
| `LOG_LEVEL` | `info` | `info` |
| `DATABASE_URL` | Local PostgreSQL `localhost:${POSTGRES_PORT:-5432}/twiggy_genie` | Neon **pooled** TLS URL (`sync: false`) |
| `PUBLIC_BASE_URL` | `http://localhost:8000` | `https://twiggy-genie-api-i8q9.onrender.com` (`sync: false`) |
| `MCP_INTERNAL_URL` | `http://127.0.0.1:8000/mcp` | **Required non-loopback production MCP endpoint** (`sync: false`; value intentionally omitted here; `resolve_mcp_endpoint_url()` refuses loopback fallback in `production`) |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1` | Exact hostname(s) only, no scheme (`sync: false`) |
| `ALLOWED_ORIGINS` | `http://localhost:3000` | `http://localhost:3000,https://twiggy-genie-steel-pi.vercel.app` (exact origins only, never `*`) |
| `LLM_PROVIDER` | `gemini` | `gemini` (`render.yaml`) |
| `LLM_MODEL` | `gemini-3.5-flash-lite` | **`gemini-3.5-flash-lite`** (`render.yaml` aligned with live Render Dashboard; Python code fallback in `app/config.py` remains `gemini-3.8-flash`) |
| `LLM_API_KEY` | empty (optional for offline dev/tests) | Gemini API key (`sync: false`; required for live production chat) |
| `TOKEN_TTL_DAYS` / `CONFIRMATION_TTL_SECONDS` / `SIM_STEP_SECONDS` / `TRAVEL_SPEED_KMH` / `ENFORCE_OPEN_HOURS` | `90` / `600` / `30` / `20` / `false` | `90` / `600` / `30` / `20` / `false` |

*(If local port `5432` is already occupied on a developer machine, set matching `POSTGRES_PORT` and `DATABASE_URL` port — e.g. `5433` — in `.env` before running `docker compose up -d db`.)*

---

## 4. Verify Deployed HTTPS Endpoints

```bash
BASE="https://twiggy-genie-api-i8q9.onrender.com"

# 1. Health check -> HTTP 200
curl -i "$BASE/health"

# 2. Unauthenticated MCP initialize -> HTTP 401
curl -i -X POST "$BASE/mcp" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"verify","version":"0.1"}}}'

# 3. Duplicate /mcp/mcp -> HTTP 404
curl -i -X POST "$BASE/mcp/mcp" -H "Content-Type: application/json" -d '{}'

# 4. Mint a fresh eval token (keep secret; never commit!)
curl -s -X POST "$BASE/api/eval/token" \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

To verify `tools/list` returns all **8** exact tools, connect MCP Inspector, Cursor, Claude Desktop, or Antigravity to `https://twiggy-genie-api-i8q9.onrender.com/mcp` with `Authorization: Bearer <token>`. When finished testing, revoke the temporary token via `POST "$BASE/api/auth/logout"`.

**Verified production smoke checks (`f34def6`, Render `dep-dcociquk1f9s73bab25g`, Vercel `dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`, `LLM_MODEL=gemini-3.5-flash-lite`):**
- `GET /health` → `200`, unauthenticated `POST /mcp` → `401`, `POST /mcp/mcp` → `404`.
- CORS preflight (`OPTIONS /api/profile`): Production origin (`https://twiggy-genie-steel-pi.vercel.app`) and `http://localhost:3000` → `200` (exact origin echoed); temporary Preview and unrelated origins → `400` (no `Access-Control-Allow-Origin`).
- Prior `5e4beea` authenticated read-only backend smoke test: `/api/profile` → `200`, `/api/cart` → `200`, `/api/chat/sessions` → `201`, `/api/chat/sessions/{id}/messages` → `200` (`stopped_reason: completed`, `2,589` tokens, `3/3` internal `POST /mcp` calls `200`/`202`/`200`), `/api/auth/logout` → `200`, post-logout `/api/profile` → `401`.

---

## 5. Git Publishing Safety Checklist

Before staging or pushing future commits (e.g., Phases 7–10):

```bash
git status
# Confirm .env, .env.neon, backup dumps, and private files do NOT appear!
# Stage explicit reviewed paths rather than blind `git add .`.
```

---

## 6. Frontend Deployment Status (Vercel)

`apps/web/` (Next.js `15.5.31`, Warm Bazaar Editorial redesign) is **deployed live on Vercel Production**:
- **Production URL:** `https://twiggy-genie-steel-pi.vercel.app` (`dpl_FgKnkmfKazyG1kNY9ytggCY18YJh`, `main` / `f34def6`, `Ready`).
- **Environment Variable:** `NEXT_PUBLIC_API_URL=https://twiggy-genie-api-i8q9.onrender.com` — must be configured as **`Config`** type for **both `Production` and `Preview`** if Preview deployments are used (otherwise `config.ts` and `middleware.ts` fall back to `http://localhost:8000`).
- **Render CORS:** `ALLOWED_ORIGINS` is locked to `http://localhost:3000,https://twiggy-genie-steel-pi.vercel.app` (no wildcards). Temporary Preview origins should be added only during active preview QA and removed afterward.
- **Security Headers Verified Live:** Per-request nonce `Content-Security-Policy` (`connect-src 'self' https://twiggy-genie-api-i8q9.onrender.com`), `HSTS`, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`.

---

## 7. Logging, Monitoring & Backups

- **Logs:** `app/logging_config.py` emits single-line JSON logs to stdout (`ts`, `level`, `logger`, `request_id`, `method`, `path`, `status`, `outcome`, `latency_ms`) — never logs `Authorization`, tokens, API keys, passwords, or DB URLs.
- **Backups (`pg_dump` / `pg_restore`, store outside repo):**

```bash
# Backup using direct libpq URL
pg_dump --format=custom --no-owner --no-privileges \
  "$PROD_PG_LIBPQ_URL" -f ~/twiggy-prod-backup-$(date +%F).dump

# Verify restore into a SEPARATE temporary database (never overwrite production!)
createdb -h localhost -p 5432 -U postgres twiggy_restore_test
pg_restore --no-owner --no-privileges -d twiggy_restore_test ~/twiggy-prod-backup-$(date +%F).dump
psql -d twiggy_restore_test -c "SELECT count(*) FROM restaurants; SELECT count(*) FROM dishes; SELECT count(*) FROM orders;"
```
