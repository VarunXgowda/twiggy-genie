# Phase 11 — Step 4: Final Readiness Remediation Report

**Date:** 2026-12-26  
**Scope:** Resolve all actionable warnings identified in `docs/phase11_step3_final_readiness_review.md` before the first submission commit.  
**Application Logic Changes:** **None.**  
**Git Staging / Commits / Pushes / Tags / Deployments:** **None performed.**

---

## 1. Findings Reviewed (from Step 3 Independent Audit)

1. `pyyaml` imported directly by `evals/scoring.py` and `apps/api/tests/test_eval_runner_and_scoring.py` while only present transitively in `poetry.lock`.
2. `README.md` clean-clone backend instructions omitted starting local PostgreSQL (`docker compose up -d db`) and waiting for readiness before `alembic upgrade head`.
3. `README.md` REST endpoint table did not label the `7` Phase 7–10 routes as local / pending production redeployment.
4. `docker-compose.yml` used `postgres:16-alpine` whereas local dev ran PostgreSQL `18.6`, Neon runs `18.7`, and CI uses `postgres:18-alpine`.
5. CI Node `22` compatibility with `node --experimental-strip-types --test tests/order-tracking.test.mjs`.
6. `evals/` import discoverability in GitHub Actions `api` job.

---

## 2. Corrections Made

- Added explicit direct dev/eval dependency `pyyaml>=6.0.5,<7.0.0` in `apps/api/pyproject.toml` and refreshed `apps/api/poetry.lock` (`poetry lock` + `poetry check --lock`).
- Updated `docker-compose.yml` from `postgres:16-alpine` (`postgres_data:/var/lib/postgresql/data`) to **`postgres:18-alpine`** with official PostgreSQL 18 Docker mount path **`postgres_data:/var/lib/postgresql`**.
- Updated `README.md` Local Installation sequence to `1. Environment setup → 2. Start PostgreSQL (docker compose up -d db) & verify healthy/pg_isready → 3. Backend migrate/seed/run → 4. Frontend`, including a note for upgrading older PG 16 volumes (`docker compose down -v`).
- Added a **`Deployment Status`** column to `README.md`'s 26-endpoint REST table distinguishing **`19` `Live (Render)`** Phase 0–6 endpoints from **`7` `Local (pending redeploy)`** Phase 7–10 endpoints (`GET /api/orders/{order_id}/events` and all `6` `/api/chat/*` routes).

---

## 3. Files Modified & Created

| File | Change |
|---|---|
| [pyproject.toml](file:///Users/varungowdag/Documents/Twiggy/apps/api/pyproject.toml) | Added `"pyyaml>=6.0.5,<7.0.0",` to `[dependency-groups] dev` |
| [poetry.lock](file:///Users/varungowdag/Documents/Twiggy/apps/api/poetry.lock) | Updated `pyyaml 6.0.5` group membership from `["main"]` to `["main", "dev"]` (zero unrelated package bumps) |
| [docker-compose.yml](file:///Users/varungowdag/Documents/Twiggy/docker-compose.yml) | Updated image to `postgres:18-alpine` and volume mount to `postgres_data:/var/lib/postgresql` |
| [README.md](file:///Users/varungowdag/Documents/Twiggy/README.md) | Added `docker compose up -d db` + readiness check steps and PG 16→18 volume note; added `Deployment Status` column distinguishing `19` live vs `7` local endpoints |
| [phase11_step4_remediation_report.md](file:///Users/varungowdag/Documents/Twiggy/docs/phase11_step4_remediation_report.md) | Created this report |

---

## 4. Dependency Changes

- **Added:** `pyyaml>=6.0.5,<7.0.0` under `[dependency-groups] dev` (keeps Render's `poetry install --only main` lean while explicitly declaring the direct dependency used by `evals/scoring.py` and `apps/api/tests/test_eval_runner_and_scoring.py`).
- **Locked version unchanged:** `pyyaml 6.0.5` (already present transitively via `uvicorn[standard]`).
- **Unrelated dependencies:** Verified via `git diff apps/api/poetry.lock` — only `pyyaml`'s `groups` updated in Step 4 (existing `google-genai` entries were already added in Phase 7).
- **Validation:** `poetry lock` (`0.2s`), `poetry check --lock` → **`All set!`**.

---

## 5. PostgreSQL Version Decision

- **Decision:** Aligned `docker-compose.yml` from `postgres:16-alpine` to **`postgres:18-alpine`**.
- **Rationale:** Matches local dev (`18.6`), Neon production (`18.7`), and CI (`postgres:18-alpine`), eliminating major-version skew across all 4 environments.
- **Volume compatibility detail:** Official Docker `postgres:18` images place `PGDATA` at `/var/lib/postgresql/18/docker`, so the Compose volume mount was updated to `postgres_data:/var/lib/postgresql` per official PostgreSQL 18 container guidance. Users with an existing PG 16 local volume should reset it with `docker compose down -v`.
- **Production DB:** Untouched (`twiggy-genie-prod`, PG `18.7`).
- **Limitation:** Docker Compose container startup was **not** executed during this step (local Docker daemon not invoked).

---

## 6. README Changes

- **Clean-clone setup sequence (`docker-compose.yml` service name `db` verified):**
  1. `cp .env.example .env && chmod 600 .env` (edit `POSTGRES_PASSWORD` & `DATABASE_URL` in `.env`, optionally set `LLM_API_KEY`)
  2. `docker compose up -d db`
  3. `docker compose ps` & `docker compose exec db pg_isready -U twiggy -d twiggy_genie`
  4. `cd apps/api && poetry install --no-root && poetry run alembic upgrade head`
  5. `poetry run python -m scripts.seed --data ../../data`
  6. `poetry run uvicorn app.main:app --reload --port 8000`
  7. `cd apps/web && npm ci && npm run dev`
- **REST endpoint status table:**
  - `19` endpoints explicitly marked **`Live (Render)`** (`GET /health`, `3` auth, `1` eval, `2` profile, `4` catalog, `3` cart, `5` non-SSE orders).
  - `7` endpoints explicitly marked **`Local (pending redeploy)`** (`GET /api/orders/{order_id}/events` and all `6` `/api/chat/*` routes).

---

## 7. CI Compatibility & `evals/` Repository Integrity

- **`evals/` discoverability:** Verified directly in `apps/api/tests/test_eval_reliability.py:26–28` and `apps/api/tests/test_eval_runner_and_scoring.py:18–20` — both compute `REPO_ROOT = Path(__file__).resolve().parents[3]` and prepend it to `sys.path`. All `evals/` modules (`__init__.py`, `prices.json`, `reliability.py`, `run.py`, `scenarios.yaml`, `scoring.py`, `results/`) will be discoverable automatically in CI **provided `evals/` is included in the commit**.
- **Node version compatibility (`.github/workflows/ci.yml`):**
  - Uses `node-version: "22"` with `working-directory: apps/web`.
  - Runs `node --experimental-strip-types --test tests/order-tracking.test.mjs`.
  - `apps/web/lib/order-tracking.ts` uses only erasable TypeScript syntax (`as const`, `type`, `interface`), fully supported by Node `22.6+` `--experimental-strip-types`.
  - Verified locally on Node `v24.15.0` (`5/5 pass`); **remote GitHub Actions Node 22 run remains unverified until pushed**.

---

## 8. Test & Verification Results

| Check | Command | Actual Output |
|---|---|---|
| Poetry lock & check | `cd apps/api && poetry lock && poetry check --lock` | `Writing lock file` / **`All set!`** |
| Backend lint | `cd apps/api && poetry run ruff check .` | `All checks passed!` |
| Backend format | `cd apps/api && poetry run ruff format --check .` | `82 files already formatted` |
| Backend types | `cd apps/api && poetry run mypy` | `Success: no issues found in 80 source files` |
| Backend PG suite | `cd apps/api && REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` | **`195 passed, 1 skipped in 22.78s`** *(skipped: opt-in live Gemini smoke test)* |
| Frontend unit tests | `cd apps/web && node --experimental-strip-types --test tests/order-tracking.test.mjs` | **`5 passed, 0 failed` (`78.57 ms`)** |
| Frontend typecheck | `cd apps/web && npm run typecheck` | **PASS** (exit 0) |
| Frontend lint | `cd apps/web && npm run lint` | **PASS** (exit 0) |
| Frontend build | `cd apps/web && npm run build` | **PASS** (Next.js `15.5.31`, exit 0) |
| YAML validation | `yaml.safe_load` on `render.yaml`, `.github/workflows/ci.yml`, `docker-compose.yml` | **`YAML_OK`** |
| Diff whitespace | `git diff --check` | **PASS** (exit 0) |
| Secret scan | Regex scan across all modified docs, manifests, `pyproject.toml` | **`SECRET_SCAN_CLEAN`** |

---

## 9. Remaining Remote Verification Requirements

1. Commit and push Phases 7–10, **`evals/`**, `docs/`, and updated root/CI/Compose/Render/Poetry files (after explicit user approval).
2. Confirm GitHub Actions CI passes remotely on `main` (`postgres:18-alpine` service + `REQUIRE_POSTGRES_TESTS=1` + Node `22` `--experimental-strip-types`).
3. Confirm GitHub repo public visibility and creation date (`C4`).
4. Set `LLM_API_KEY` in Render Dashboard and redeploy Phases 7–10 backend; verify the `7` newly deployed endpoints.
5. Deploy `apps/web/`, update `ALLOWED_ORIGINS` on Render, record demo video, add URLs to `README.md`, and tag final commit `submission`.
6. Optional: verify `docker compose up -d db` live in Docker Desktop / clean clone.

---

## 10. Final Readiness Verdict

**Verdict: `PASS — READY FOR COMMIT & PUSH REVIEW`**

Every actionable local warning from the Phase 11 Step 3 independent audit is resolved cleanly with zero business-logic edits, zero secret leaks, and all backend/frontend/manifest checks passing (`195 passed, 1 skipped` PG pytest, `5/5` Node unit tests, `All set!` Poetry lock).

Stopped after Step 4 and waiting for explicit approval before staging, committing, or pushing any files.
