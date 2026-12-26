# Phase 11 — Step 2: Documentation, Deployment Configuration & CI Remediation Report

**Date:** 2026-12-26  
**Scope:** Resolve documentation, deployment manifest, and CI gaps identified in `docs/phase11_documentation_audit.md`.  
**Code Changes:** **None** (zero application logic, database schema, migration, dataset, `.env`, `.env.neon`, Render/Neon service, or Git commit/push changes).

---

## 1. Executive Summary

All root submission documentation (`README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `.env.example`), the Render Blueprint (`render.yaml`), and the GitHub Actions CI workflow (`.github/workflows/ci.yml`) have been updated to accurately reflect the completed **Phase 0–10** codebase, verified stack versions, actual dataset statistics, separated Phase 9 evaluation results, and Phase 10 G1–G3 implementation evidence.

All local verification checks passed (`ruff`, `format`, `mypy`, `195 passed, 1 skipped` PG pytest, `5/5` Node unit tests, `typecheck`, `lint`, `next build`, `git diff --check`, YAML syntax check, and secret scan). Final submission readiness still requires manual actions listed in Section 9 (committing/pushing Phases 7–10, verifying live GitHub Actions CI green on `main`, optional Render redeploy & frontend hosting, demo video, and tagging `submission`).

---

## 2. Files Modified & Created

| File | Action | Summary |
|---|---|---|
| [README.md](file:///Users/varungowdag/Documents/Twiggy/README.md) | Rewritten | Complete Section 19 submission README covering Phases 0–10, M1–M6/G1–G3/B1–B4 honest status, live Render API/MCP/docs links, pending web app & demo video status, `curl` eval token, MCP Inspector/Cursor/Claude Desktop/Antigravity snippets, demo procedure & 3 prompts, Mermaid overview, verified stack versions, dataset stats & gaps (`spice_level = 0`), backend/frontend/eval commands, full 26-endpoint API table + 8 MCP tools, guardrail table + external-client consent limit, separated Phase 9 eval tables + `I32` failure/fix walkthrough, and all 5 required limitations. |
| [ARCHITECTURE.md](file:///Users/varungowdag/Documents/Twiggy/ARCHITECTURE.md) | Rewritten | Updated to Phases 0–10: context diagram, component breakdown (`app/agent/*`, `apps/web/*`), dependency rule, 14-table data model summary, auth & token lifecycle, order & confirmation sequence diagram, MCP architecture, bounded agent loop, G1 (`generate_content_stream`, `StreamingTextRedactor`), G2 (`DELIVERED`-only SQL summary), G3 (no-skip order SSE + `useOrderStatusInChat`), 5-layer injection defence, Render + Neon topology (PgBouncer `statement_cache_size=0`, TLS), and `D1–D7` + `F10` with rationale. |
| [DEPLOYMENT.md](file:///Users/varungowdag/Documents/Twiggy/DEPLOYMENT.md) | Rewritten | Replaced `<your-service>` / `<your-repo>` placeholders with verified Phase 6 values (`VarunXgowda/twiggy-genie`, `twiggy-genie-api-i8q9.onrender.com`, `twiggy-genie-prod`), added pooled vs direct Neon guidance, LLM env var table, MCP `initialize` check, safe `git status` guidance, Render Free limitations, and pending frontend deployment steps. |
| [.env.example](file:///Users/varungowdag/Documents/Twiggy/.env.example) | Updated | Added production `DATABASE_URL` startup-guard comment and updated section labels; retained empty `LLM_API_KEY=` and safe placeholders (`LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`). |
| [render.yaml](file:///Users/varungowdag/Documents/Twiggy/render.yaml) | Updated | Declared `LLM_PROVIDER` (`gemini`), `LLM_MODEL` (`gemini-3.8-flash`), and `LLM_API_KEY` (`sync: false`) — zero secret values committed. |
| [.github/workflows/ci.yml](file:///Users/varungowdag/Documents/Twiggy/.github/workflows/ci.yml) | Updated | Added `postgres:18-alpine` service container with health check, `alembic upgrade head`, `python -m scripts.seed --data ../../data`, and `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` to `api` job; added `node --experimental-strip-types --test tests/order-tracking.test.mjs` to `web` job. |
| [phase11_step2_remediation_report.md](file:///Users/varungowdag/Documents/Twiggy/docs/phase11_step2_remediation_report.md) | Created | This remediation report. |

---

## 3. Documentation Gaps Resolved (vs. Step 1 Audit)

- Updated stale Phase 5 status banners, `44/44 pytest` claims, and *"No evaluation results exist yet"* text.
- Documented all **26** HTTP/SSE endpoints (`GET /health` + `25` `@router.` routes, adding the `7` previously omitted routes: `GET /api/orders/{order_id}/events` and all `6` `/api/chat/*` routes) + `/docs` link + all `8` MCP tools.
- Reported Phase 9 results strictly **separately**:
  - Original Step 5 live baseline (immutable): **`115/120` (`95.83%`)**, `0` violations, `2.07` avg tool calls, `p50 10,473.14 ms`, `p95 20,658.34 ms`, `\$0.464743`, `387` req (`4` recovered `503`s).
  - Corrected offline re-score (read-only over baseline): **`118/120` (`98.33%`)**.
  - Step 5F targeted live regression: **`15/15` (`100.00%`)**, `26` req, `\$0.020750`.
- Distinguished evaluated model (`gemini-3.5-flash-lite` in-memory override) from configured default (`gemini-3.8-flash`).
- Documented `I32 r1`/`r3` failure, `_REFERENTLESS_QTY_RE` deterministic fix, and attempted-vs-dispatched telemetry.
- Added all `5` blueprint-mandated limitations (`model1.pdf` p. 50) plus external MCP consent limitation and G3 browser cart-sync timing observation.
- Verified exact installed versions from Poetry virtualenv (`fastapi 0.168.4`, `uvicorn 0.58.0`, `sqlalchemy 2.1.10`, `alembic 1.20.1`, `asyncpg 0.32.0`, `pydantic 2.14.4`, `mcp 2.4.1`, `google-genai 3.12.0`, `httpx2 2.18.2`, `argon2-cffi 25.1.0`; Node `v24.15.0` locally, Next.js `15.5.31`).

---

## 4. Deployment Configuration Changes

- `render.yaml` now declares `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`, and `LLM_API_KEY` (`sync: false`) so dashboard-managed secrets work cleanly when Phases 7–10 are redeployed.
- `DEPLOYMENT.md` reflects actual Render (`https://twiggy-genie-api-i8q9.onrender.com`) and Neon (`twiggy-genie-prod`, PG `18.7`, Singapore) configuration, direct vs pooled connection usage, and pending web-app deployment.
- Live Render/Neon services were **not** modified or redeployed.

---

## 5. CI Improvements

- **Backend (`api` job):**
  - Added `postgres:18-alpine` service container with isolated disposable CI credentials (`twiggy_ci`, `twiggy_genie`) and `pg_isready` health check.
  - Added `poetry run alembic upgrade head` and `poetry run python -m scripts.seed --data ../../data`.
  - Runs `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` so CI **fails** rather than silently skipping PostgreSQL/MCP/SSE/G1/G2/G3 tests.
- **Frontend (`web` job):**
  - Added `node --experimental-strip-types --test tests/order-tracking.test.mjs` alongside `npm run lint`, `npm run typecheck`, and `npm run build`.
- *Limitation:* GitHub Actions execution itself has **not** run yet because changes are uncommitted and unpushed.

---

## 6. Test Commands & Exact Verification Results

| Check | Exact Command | Result |
|---|---|---|
| Backend lint | `cd apps/api && poetry run ruff check .` | `All checks passed!` |
| Backend format | `cd apps/api && poetry run ruff format --check .` | `82 files already formatted` |
| Backend types | `cd apps/api && poetry run mypy` | `Success: no issues found in 80 source files` |
| Backend PG suite | `cd apps/api && REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` | **`195 passed, 1 skipped in 22.95s`** *(skipped: opt-in live Gemini smoke test)* |
| Frontend unit tests | `cd apps/web && node --experimental-strip-types --test tests/order-tracking.test.mjs` | **`5 passed, 0 failed` (`76.63 ms`)** |
| Frontend typecheck | `cd apps/web && npm run typecheck` | **PASS** (exit 0) |
| Frontend lint | `cd apps/web && npm run lint` | **PASS** (exit 0) |
| Frontend build | `cd apps/web && npm run build` | **PASS** (Next.js `15.5.31`, exit 0) |
| Diff whitespace | `git diff --check` | **PASS** (exit 0, no whitespace issues) |
| YAML syntax | `yaml.safe_load` on `render.yaml` & `.github/workflows/ci.yml` | **`YAML_OK`** |
| Secret scan | Regex scan across all 6 edited files | **`SECRET_SCAN_CLEAN`** |

---

## 7. Dataset Discrepancy Findings (Verified Directly from `data/*.json`)

| Metric | Documented (`twiggy_genie_v1/README.md`) | Actual (`data/*.json`) |
|---|---|---|
| Restaurants | `120` across `6` cities | `120` (`Bengaluru`, `Chennai`, `Delhi`, `Hyderabad`, `Mumbai`, `Pune`), **`9` closed** (`is_open: false`) |
| Dishes | `3,000` (`25` per restaurant) | `3,000` (`2,032` veg, `775` nonveg, `193` egg; `768` `jain_friendly`) |
| `spice_level` | **`1 to 5`** | **`0 to 5`**: `{0: 430, 1: 535, 2: 648, 3: 698, 4: 502, 5: 187}` (**`430` dishes have `spice_level = 0`**) |
| Duplicate names | Not noted | **`882` extra rows** sharing `(restaurant_id, name)` within a restaurant |
| Empty allergens | Not noted | **`875` dishes** with `allergens: []` (empty ≠ guaranteed allergen-free) |
| Canonical allergens | List | `7` (`dairy`, `egg`, `gluten`, `peanut`, `shellfish`, `soy`, `tree_nut`) |
| Intents | `40` | `40` (`17` achievable, `16` unachievable, `6` clarification, `1` injection) |

The original dataset files in `twiggy_genie_v1/` were **not** modified. Both `README.md` and `ARCHITECTURE.md` document these exact catalogue gaps and the schema constraint `CHECK (spice_level BETWEEN 0 AND 5)`.

---

## 8. Security & Secret-Hygiene Verification

- Regex scan (`AIza...`, `sk-...`, `tg_...`, `cnf_...`, `neondb_owner`, `npg_...`, `@ep-...`) across `README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `.env.example`, `render.yaml`, and `.github/workflows/ci.yml` returned **`SECRET_SCAN_CLEAN`**.
- `.env` and `.env.neon` remain untouched (`0600`, gitignored).
- CI workflow uses strictly disposable non-secret container credentials (`twiggy_ci` / `ci_test_password_only`).

---

## 9. Remaining Manual Actions (Not Performed Here)

1. Review full `git status` and commit/push Phases 7–10, `evals/`, `docs/`, and updated root/CI/Render files (**only with explicit user approval**).
2. Confirm GitHub Actions CI passes on `main` (specifically `postgres:18-alpine` service + `node --experimental-strip-types --test` under Node `22`).
3. Confirm repository public visibility and creation date compliance (`C4`).
4. Set `LLM_API_KEY` in Render Dashboard and redeploy Phases 7–10 backend when ready.
5. Deploy `apps/web/` (e.g., Vercel), set `NEXT_PUBLIC_API_URL`, update `ALLOWED_ORIGINS` on Render, and verify deployed web app links in `README.md`.
6. Record demo video and add link to `README.md`.
7. Tag the verified final commit `submission`.

---

## 10. Outstanding Limitations

- GitHub Actions CI changes have not yet executed remotely on GitHub (unpushed).
- Web app deployment and demo video are still pending.
- Configured default `gemini-3.8-flash` remained unstable during live API tests; Phase 9 and G1 live verification used `gemini-3.5-flash-lite` as an explicit temporary override.
- Pre-existing minor client cart-sync timing defect observed during G3 browser walkthrough remains documented (not modified in this documentation step).
- Python version difference: CI & Render use `3.12`, local dev ran `3.14.6`; Node version difference: CI uses `22`, local dev ran `v24.15.0`.

---

## 11. Final Phase 11 Step 2 Verdict

**Verdict: `PASS (LOCAL REMEDIATION COMPLETE — PENDING COMMIT, REMOTE CI, WEB DEPLOY & DEMO VIDEO)`**

Stopped after completing Phase 11 Step 2 and writing this report. Waiting for explicit approval before proceeding to the next Phase 11 step (e.g., commit review / push / CI verification).
