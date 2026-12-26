# Phase 11 — Step 3: Independent Final Submission Readiness Review

**Review Date:** 2026-12-26  
**Review Type:** Strictly READ-ONLY independent audit of Phase 11 Step 2 changes  
**Repository:** `/Users/varungowdag/Documents/Twiggy`  
**Git `HEAD` (`origin/main`):** `66cb1fd` (`fix(mcp): include full payload in text tool responses`)

> **Scope Compliance:** Only `docs/phase11_step3_final_readiness_review.md` was created. Zero edits to source code, existing docs, `.env`, `.env.neon`, `render.yaml`, `ci.yml`, database, production services, or Git state. No GitHub Actions run is claimed as passing.

---

## 1. Executive Verdict

**`WARNING — ACCURATE & LOCALLY SOUND, NOT YET READY TO TAG "submission"`**

Phase 11 Step 2's documentation, `render.yaml`, and `.github/workflows/ci.yml` updates accurately represent the completed Phase 0–10 codebase and passed local verification with zero secret leakage. **However**, final submission is blocked on **manual publishing & remote verification steps** plus a few minor clean-clone / packaging warnings documented below:

- **Critical blockers before submission:** Phases 7–10, `evals/`, `docs/`, and updated root/CI/Render files are **uncommitted and unpushed**; remote GitHub Actions CI has **not** executed; Render has **not** been redeployed with Phases 7–10; `apps/web/` has **not** been deployed; demo video is pending; no `submission` tag exists.
- **No factual contradictions or secret leaks** were found in Step 2's edits.

---

## 2. README Accuracy Findings

| Claim / Section | Classification | Evidence Verified Directly from Repo |
|---|---|---|
| Phase completion status (Phases 0–10 local, Phase 6 deployed at `66cb1fd`) | **PASS** | Matches `git log -n 4`, `docs/phase9_*`, `docs/phase10_*`, and local working tree |
| Mandatory (`M1–M6`), Good-to-Have (`G1–G3`), Bonus (`B1–B4`) classification | **PASS** | Matches `model1.pdf` pp. 4–6 and actual codebase (`B1–B4` honestly marked not implemented) |
| Live API (`https://twiggy-genie-api-i8q9.onrender.com`), `/docs`, `/mcp` URLs | **PASS** | Matches deployed Render service (`DEPLOYMENT.md`, prior Phase 6 verification) |
| Endpoint count (`26`: `GET /health` + `25` `@router.` routes) & paths | **PASS** | Verified via `grep -rn "@router\." apps/api/app/api/` + `app/main.py` (`GET /health`) |
| Notice on local vs deployed newer endpoints | **WARNING** | Mandatory table notes `/api/chat/*` is pending push/redeploy, but the REST endpoint table itself does not label the `7` Phase 7–10 routes (`GET /api/orders/{id}/events` + `6` `/api/chat/*`) as *"local / pending redeploy"* |
| Exactly 8 MCP tools, zero `user_id` args | **PASS** | Verified in `apps/api/app/mcp/tools.py` lines `153–467` |
| Frontend deployment & demo video status | **PASS** | Honestly marked *"Not yet deployed"* and *"Pending"* |
| MCP connection instructions (Inspector, Cursor, Claude Desktop, Antigravity) | **PASS** | Accurate paths, transport (`Streamable HTTP`), and Bearer header warning |
| `POST /api/eval/token` curl instructions | **PASS** | Matches `apps/api/app/api/eval.py` and `model1.pdf` p. 50 |
| Demo workflow & 3 prompts | **PASS** | Realistic, safe, covers ordering/clarification/allergy refusal |
| Tech stack & exact installed versions | **PASS** | Verified directly via `importlib.metadata` and `package.json` |
| Dataset stats (`120` rest, `9` closed, `3,000` dishes, `430` `spice_level=0`, `882` extra dups, `875` empty allergens, `7` allergens, `40` intents) | **PASS** | Independently recomputed directly from `data/*.json` |
| Evaluation results separated (`115/120`, `118/120`, `15/15`) + `I32` fix | **PASS** | Matches `docs/phase9_final_evaluation_report.md` verbatim; discloses `gemini-3.5-flash-lite` override vs `.env` default `gemini-3.8-flash` |
| Eval CLI commands (`--mode fake`, `--mode live --model ...`) | **PASS** | Verified against `evals/run.py` `argparse` options (`14` arguments) |
| Safety & external-client consent limitations + all 5 required limitations | **PASS** | All 5 `model1.pdf` p. 50 limitations present verbatim in intent |
| Local backend setup (`docker compose up -d db` missing) | **WARNING** | `README.md` jumps from `cp .env.example .env` to `poetry run alembic upgrade head` without explicitly telling a clean-clone user to start PostgreSQL first (`docker compose up -d db`) |

---

## 3. Architecture Accuracy Findings (`ARCHITECTURE.md`)

| Area | Classification | Evidence Verified Directly from Repo |
|---|---|---|
| System context diagram & dependency rule | **PASS** | Matches `api, mcp -> services -> policy, db` and `agent -> mcp` |
| Component table (`app/agent/*`, `apps/web/*`) | **PASS** | All listed files exist (`audit.py`, `consent.py`, `llm.py`, `loop.py`, `mcp_client.py`, `prompt.py`, `service.py`, `sse.py`, `state.py`) |
| 14-table data model & constraints | **PASS** | Matches `apps/api/app/db/models.py` and `0001_initial_schema.py` |
| Auth & token lifecycle (Argon2id, SHA-256 `tg_`, `fetch()` SSE) | **PASS** | Matches `app/auth/`, `sse-client.ts` |
| Order preview & confirmation sequence diagram | **PASS** | Matches `checkout_service.py`, `consent.py`, `loop.py`, high-value `> ₹2,000` unconsumed ID rule |
| MCP architecture & exact 8-tool mapping | **PASS** | `application.mount("/", mcp_sub_app)` registered last in `app/main.py`; `stateless_http=True`; `ok_result()` full JSON payload (`66cb1fd`) |
| Agent loop, streaming (G1), `StreamingTextRedactor`, `thought=True` filtering | **PASS** | Matches `llm.py`, `sse.py`, `loop.py`, `service.py` |
| G2 preference memory (`DELIVERED`-only SQL, untrusted data block, `PROMPT_VERSION = "1.4.0"`) | **PASS** | Matches `order_service.py`, `prompt.py`, `service.py` |
| G3 no-skip order SSE (`emitted_statuses`) + `useOrderStatusInChat` | **PASS** | Matches `orders.py`, `order-tracking.ts`, `useOrderStatusInChat.ts`, `OrderStatusCard.tsx` |
| 5-layer prompt-injection defence | **PASS** | All 5 layers present in code (`description` omitted, structured JSON, no address/bulk tools, consent state, `sanitize_untrusted_text`) |
| Render + Neon deployment (`statement_cache_size=0`, `prepared_statement_cache_size=0`, `sslmode→ssl`) | **PASS** | Verified in `apps/api/app/db/session.py:55–80` and `app/main.py:53–58` |
| Decisions `D1–D7` & `F10` with rationale | **PASS** | Grounded in `model1.pdf` and implementation; no invented decisions |

---

## 4. Deployment Configuration Findings

| File / Check | Classification | Findings |
|---|---|---|
| `DEPLOYMENT.md` | **PASS** | Accurate Phase 6 live URLs, Neon pooled vs direct distinction, backup/restore guidance, zero secrets, safe `git status` reminder |
| `render.yaml` | **PASS** | Correctly adds `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`, and `LLM_API_KEY` (`sync: false`); preserves `DATABASE_URL`, `PUBLIC_BASE_URL`, `ALLOWED_ORIGINS`, `ALLOWED_HOSTS` as `sync: false` (no conflicts with live Render dashboard values) |
| `.env.example` | **PASS** | Complete variable coverage matching `app/config.py`; empty `LLM_API_KEY=`; production startup-guard comment accurate |
| `docker-compose.yml` PostgreSQL image version | **WARNING** | Uses `postgres:16-alpine` whereas local dev ran PG `18.6`, Neon runs PG `18.7`, and CI uses `postgres:18-alpine`. Works for app SQL, but version skew exists |
| `apps/api/pyproject.toml` metadata & transitive `pyyaml` | **WARNING** | Description still reads `(Phase 0 skeleton)`. Also `evals/scoring.py` and `apps/api/tests/test_eval_runner_and_scoring.py` import `yaml` (`pyyaml 6.0.5`), which is installed transitively via `poetry.lock` rather than declared directly in `pyproject.toml` |
| Live Render service with Phases 7–10 | **NOT VERIFIED** | Redeploy has not been triggered (`origin/main` is still `66cb1fd`) |

---

## 5. CI Workflow Findings (`.github/workflows/ci.yml`)

| Check | Classification | Findings |
|---|---|---|
| `postgres:18-alpine` service & `pg_isready` health check | **PASS** | Valid YAML, isolated disposable CI credentials (`twiggy_ci` / `ci_test_password_only`), port `5432:5432` |
| `alembic upgrade head` & `python -m scripts.seed --data ../../data` | **PASS** | `alembic/env.py` reads `get_settings().database_url`, matching the step's `DATABASE_URL` env var |
| `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs` | **PASS** | Forces PostgreSQL/MCP/SSE/G1/G2/G3 integration tests to fail rather than silently skip |
| `evals/` required in committed tree for `api` job | **WARNING** | `test_eval_reliability.py` and `test_eval_runner_and_scoring.py` import `evals.*` directly — **`evals/` MUST be committed alongside `apps/api/tests/`** or CI will fail with `ModuleNotFoundError: No module named 'evals'` |
| `node --experimental-strip-types --test tests/order-tracking.test.mjs` | **PASS (local) / NOT VERIFIED (CI Node 22)** | Passed locally on Node **`v24.15.0`** (`5/5`); `order-tracking.ts` uses only erasable TS syntax (`as const`, `type`, `interface`), compatible with Node `22.6+`, but **not yet executed on GitHub Actions `node-version: "22"`** |
| Frontend `npm ci`, `lint`, `typecheck`, `build` | **PASS** | All checks retained and unweakened |
| Actual GitHub Actions run status | **NOT VERIFIED** | Changes are uncommitted and unpushed — no remote workflow run exists yet |

---

## 6. Clean-Clone Rehearsal Assessment

- **Real clean-clone rehearsal executed?** **NOT VERIFIED** (no fresh clone/container run was executed during this read-only audit).
- **Static walkthrough findings from `README.md`:**
  - **Missing prerequisite step (`WARNING`):** `README.md` does not explicitly instruct starting local PostgreSQL (`docker compose up -d db`) before `poetry run alembic upgrade head`.
  - **`.env` path resolution (`PASS`):** `app/config.py` specifies `env_file=(".env", "../../.env")`, so running `alembic` / `uvicorn` / `seed` from `apps/api/` cleanly loads root `.env`.
  - **No unavailable secrets for local offline tests (`PASS`):** All `195` pytest tests (except opt-in `test_live_gemini_smoke_read_only`) and all `5` Node tests run without `LLM_API_KEY`.
  - **Order of operations (`PASS`):** `cp .env.example .env` → *(start PG)* → `poetry install --no-root` → `alembic upgrade head` → `scripts.seed` → `uvicorn` → `apps/web` `npm ci` + `npm run dev` is sound.
  - **Placeholder check (`PASS`):** All Render/GitHub URLs are real; `.env.example` requires replacing `replace_with_local_dev_password` and supplying `LLM_API_KEY` for live chat.

---

## 7. Git & Security Findings

| Check | Classification | Result |
|---|---|---|
| Tracked env files (`git ls-files`) | **PASS** | Only `.env.example` tracked; `.env` & `.env.neon` ignored |
| `git diff --check` | **PASS** | Zero whitespace errors |
| Modified tracked files (`17` files, `+1496 / -274`) | **PASS** | Strictly expected Phases 7–11 files (`README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `.env.example`, `render.yaml`, `ci.yml`, `orders.py`, `main.py`, `tools.py`, `order_service.py`, `pyproject.toml`, `poetry.lock`, `test_mcp_server.py`, `apps/web/*`) |
| Phases 7–10, `evals/`, `docs/` present locally & uncommitted | **PASS** | Confirmed via `git status --short` (`evals/results/` is `992K`, `12` files) |
| Secret & PII scan across root docs, `apps/`, `docs/`, `evals/` | **PASS** | `NO_REAL_SECRET_HITS` (only synthetic test strings `AIzaSecret`, `cnf_secret`, `tg_invalid`, etc. in test files) |

---

## 8. Critical Blockers (Before Tagging `submission`)

1. **Uncommitted Phases 7–10, `evals/`, `docs/`, and Step 2 edits:** `origin/main` is still at `66cb1fd`.
2. **No green GitHub Actions CI run on the submitted commit:** Must push (including `evals/`) and confirm both `api` (PostgreSQL `18`) and `web` (Node `22`) jobs pass remotely.
3. **Live Render redeploy & web-app hosting pending:** Live Render backend does not yet include `/api/chat/*`, `/api/orders/{id}/events`, or G1–G3; `apps/web/` is not yet deployed; demo video is pending.

---

## 9. Minor Improvements (Optional, Non-Blocking)

1. Add `docker compose up -d db` line right before `poetry run alembic upgrade head` in `README.md`.
2. Mark the `7` newer Phase 7–10 REST/SSE endpoints in `README.md`'s endpoint table as *"local / pending Render redeploy"* until redeployed.
3. Optionally align `docker-compose.yml` to `postgres:18-alpine` (matching local/Neon/CI).
4. Optionally declare `pyyaml` explicitly in `apps/api/pyproject.toml` (dev/eval group) and update its `(Phase 0 skeleton)` description.

---

## 10. Exact Manual Actions Remaining

1. Review full `git status` (ensure `.env` and `.env.neon` remain absent) and approve staging/committing Phases 7–10, `evals/`, `docs/`, and updated root/CI/Render files.
2. Push to `origin/main` and verify GitHub Actions CI passes on both `api` and `web` jobs.
3. Confirm GitHub repo is public and created after brief unlock (`C4`).
4. Set `LLM_API_KEY` in Render Dashboard and redeploy Phases 7–10 backend; verify `/health`, `/docs`, `/mcp`, and `/api/chat/sessions`.
5. Deploy `apps/web/` (setting `NEXT_PUBLIC_API_URL`), update `ALLOWED_ORIGINS` on Render, add live web URL to `README.md`.
6. Record demo video and add link to `README.md`.
7. Run a quick clean-clone check (optional recommended) and tag final verified commit `submission`.

---

## 11. Final Recommendation

**Approve Phase 11 Step 2 documentation/config/CI work as accurate and ready for commit review** (optionally fixing the 2 tiny `README.md` clarifications in §9 first). **Do NOT tag `submission` yet** until Phases 7–10 + `evals/` are committed/pushed, remote CI is green, Render is redeployed (if evaluating deployed Genie), and `C4`/web-app/demo-video links are finalized.

Stopped after creating `docs/phase11_step3_final_readiness_review.md`. Waiting for explicit approval before proceeding.
