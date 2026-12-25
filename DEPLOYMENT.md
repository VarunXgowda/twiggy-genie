# Twiggy Genie — Production Deployment Guide (Neon + Render)

> **Phase 6 status:** Deployment preparation artifacts (`render.yaml`, Neon TLS URL normalization, structured JSON-line logging, and verification guide) are **ready locally**. Live provisioning of Neon, Render, GitHub remote push, backup/restore verification, and remote Cursor/Claude order execution require your dashboard accounts and explicit approval.

---

## 1. Cost & Free-Tier Summary (Check Current Pricing Before Upgrading)

| Service | Plan | Typical Cost | Limitations / Trade-offs |
| :--- | :--- | :--- | :--- |
| **Neon PostgreSQL** | Free | \$0/mo | Storage/compute quota limits (blueprint notes ~100 CU-hours & 1 GB); ample for 120 restaurants & 3,000 dishes. Scales to zero when idle. |
| **Render Web Service** | Free | \$0/mo | Spins down after ~15 idle minutes (~1 min cold start); `preDeployCommand` is unavailable on Free (run migrations from your machine before/after deploy). |
| **Render Web Service** | Starter (optional) | ~\$7/mo | Always-on (no cold starts during judging or remote MCP client calls) and supports `preDeployCommand: alembic upgrade head`. **Requires explicit user approval before enabling.** |

Use **nearby regions** (for example, Render Singapore + Neon Singapore `aws-ap-southeast-1`, or both US East / EU Frankfurt).

---

## 2. Step A — Create Public GitHub Repository & Push (Check C4 Date Rule)

Before pushing, confirm the repository creation date complies with the assignment rule (**C4: created after the brief unlocked**).

```bash
cd /Users/varungowdag/Documents/Twiggy
# Confirm .env is NOT staged (git status must never list .env)
git status
# Create your initial commit and push to your public GitHub repository
git add .
git commit -m "chore: phases 0-6 backend, MCP server, and deployment prep"
git remote add origin https://github.com/<your-username>/<your-repo>.git
git push -u origin main
```

---

## 3. Step B — Provision Neon PostgreSQL

1. Sign in to [Neon](https://neon.tech) and create a dedicated **production** project (e.g. `twiggy-genie-prod`) in the region nearest to your Render service.
2. Copy the **TLS-enabled pooled or direct connection string** (do **not** paste it into chat).
3. Note: `app/db/session.py` automatically normalizes `postgresql://` / `postgres://` → `postgresql+asyncpg://`, maps `sslmode=require` → `ssl=require`, and strips `channel_binding` so Neon URLs work cleanly with `asyncpg`.

### Run production migrations & seed from your machine

Export `PROD_DATABASE_URL` safely in your local terminal (never commit it):

```bash
cd /Users/varungowdag/Documents/Twiggy/apps/api
read -rsp "Paste Neon DATABASE_URL (hidden): " DATABASE_URL && echo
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

# 2. Apply migration & verify head
poetry run alembic upgrade head
poetry run alembic current   # expect: 0001_initial_schema (head)

# 3. Seed catalogue (safe & idempotent; run twice to verify)
poetry run python -m scripts.seed --data ../../data
poetry run python -m scripts.seed --data ../../data
unset DATABASE_URL
```

Expected assertions: **120** restaurants, **3,000** dishes, **25** per restaurant, **9** closed, **8** injection-flagged, **0** duplicates/orphans.

---

## 4. Step C — Deploy Single FastAPI + `/mcp` Service on Render

1. Sign in to [Render](https://render.com) → **New** → **Blueprint** (reads `render.yaml`) or **Web Service** linked to your GitHub repo.
2. Confirm settings:
   - **Root Directory:** `apps/api`
   - **Build Command:** `pip install --no-cache-dir poetry==2.4.1 && poetry config virtualenvs.create false && poetry install --only main --no-interaction --no-ansi --no-root`
   - **Start Command:** `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/health`
   - **Instances:** `1` (required for the single-instance simulator & rate limiter)
   - **Plan:** `Free` (do not select paid unless approved)
3. Set these **exact** environment variables in Render Dashboard (**no wildcards `*`, no trailing slashes**):
   - `DATABASE_URL` = your Neon TLS connection string
   - `PUBLIC_BASE_URL` = `https://<your-service>.onrender.com`
   - `ALLOWED_HOSTS` = `<your-service>.onrender.com` (hostname **only** — no `https://`)
   - `ALLOWED_ORIGINS` = exact approved web origins (until Phase 8 Vercel deploy, use `http://localhost:3000`)
   - Defaults already set in `render.yaml`: `APP_ENV=production`, `LOG_LEVEL=info`, `TOKEN_TTL_DAYS=90`, `CONFIRMATION_TTL_SECONDS=600`, `SIM_STEP_SECONDS=30`, `TRAVEL_SPEED_KMH=20`, `ENFORCE_OPEN_HOURS=false`.

*(Note: `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` belong to Phase 7. `NEXT_PUBLIC_API_URL` belongs to Phase 8.)*

---

## 5. Step D — Verify Deployed HTTPS Endpoints

```bash
BASE="https://<your-service>.onrender.com"

# 1. Health check -> HTTP 200
curl -i "$BASE/health"

# 2. Unauthenticated /mcp -> HTTP 401
curl -i -X POST "$BASE/mcp" -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"ping"}'

# 3. Duplicate /mcp/mcp -> HTTP 404
curl -i -X POST "$BASE/mcp/mcp" -H "Content-Type: application/json" -d '{}'

# 4. Mint a fresh production eval token (keep secret; never commit!)
curl -s -X POST "$BASE/api/eval/token" \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```

---

## 6. Step E — Connect Real Remote MCP Client (Cursor or Claude)

### Cursor (`.cursor/mcp.json`, never commit tokens)

```json
{
  "mcpServers": {
    "twiggy": {
      "url": "https://<your-service>.onrender.com/mcp",
      "headers": {
        "Authorization": "Bearer <your-token>"
      }
    }
  }
}
```

### Claude Desktop / claude.ai

Add a custom remote MCP connector pointing to `https://<your-service>.onrender.com/mcp` with header `Authorization: Bearer <your-token>`. If your plan lacks custom headers, bridge locally via pinned `mcp-remote` (`Authorization:${AUTH}` env var).

### Required Remote Order Verification Flow

1. List tools → verify all **8** tools appear.
2. Call `search_restaurants` → verify safe results, no `description`.
3. Call `get_menu` → verify safe menu & `hidden_unsafe_count`.
4. Call `add_to_cart` → verify server-computed total.
5. Call `view_cart` → verify cart matches.
6. Call `preview_order` → **inspect preview, total, ETA, address, and `confirmation_id`**.
7. Explicitly approve → call `place_order(confirmation_id="...")`.
8. Call `track_order` → verify status advances (`PLACED → ... → DELIVERED`).

---

## 7. Logging, Monitoring & Backup / Restore

### Logging & 5xx Monitoring
- `app/logging_config.py` emits single-line JSON logs to `stdout` (`ts`, `level`, `logger`, `request_id`, `method`, `path`, `status`, `outcome`, `latency_ms`) — never logs `Authorization`, passwords, tokens, API keys, or DB URLs.
- Inspect Render **Logs** tab and optionally filter `status >= 500` or attach Sentry free tier later if approved.

### Backup & Restore (`pg_dump` / `pg_restore`, keep backups out of Git!)

```bash
# Backup (run locally into a secure directory outside the repo)
pg_dump --format=custom --no-owner --no-privileges \
  "$PROD_PG_LIBPQ_URL" -f ~/twiggy-prod-backup-$(date +%F).dump

# Test restore into a SEPARATE temporary database (never overwrite production!)
createdb -h localhost -p 5432 -U postgres twiggy_restore_test
pg_restore --no-owner --no-privileges -d twiggy_restore_test ~/twiggy-prod-backup-$(date +%F).dump
psql -d twiggy_restore_test -c "SELECT count(*) FROM restaurants; SELECT count(*) FROM dishes; SELECT count(*) FROM orders;"
```
