# Phase 11 — Step 1: Documentation Audit & Submission Readiness Report

**Audit Date:** 2026-12-26  
**Audit Type:** Strictly READ-ONLY against `model1.pdf` (Sections 15–20)  
**Repository:** `/Users/varungowdag/Documents/Twiggy`  
**Git `HEAD` (`origin/main`):** `66cb1fd` (`fix(mcp): include full payload in text tool responses`) — Phases 7–10, `evals/`, and `docs/` exist locally but are **uncommitted and undeployed**.

> **Scope Compliance:** No application source code, documentation (`README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`), `.env`, `.env.example`, `.env.neon`, database, Render/Neon state, or Git state was modified. Phase 12 was **not** started.

---

## 1. Executive Summary

Both **`README.md`** and **`ARCHITECTURE.md`** are accurate only through **Phase 5** (`44/44 pytest`), leaving **Phases 6–10 completely undocumented** in root submission docs. While the repository itself has strong implementation evidence (`195 passed, 1 skipped` PG tests, `5/5` Node unit tests, Next.js `15.5.31` build green, live Render + Neon backend from Phase 6, Phase 9 evaluation reports, and Phase 10 G1–G3 reports), **the submission is NOT currently ready for grading** until:

1. Root docs (`README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `render.yaml`) are updated to reflect Phases 6–10 accurately.
2. Live deployment links are filled in (Render API/MCP already live at `https://twiggy-genie-api-i8q9.onrender.com`; Next.js web app still needs hosting or explicit status; demo video link or explicit pending status).
3. CI (`.github/workflows/ci.yml`) is checked/extended so PostgreSQL integration tests and frontend Node unit tests actually execute in GitHub Actions.
4. Phases 7–10 are reviewed, committed, pushed, and tagged `submission` (only after user approval).

---

## 2. Section 19 Compliance Matrix (`model1.pdf`, pp. 49–51)

### 2.1 Required `README.md` Items

| # | Section 19 Requirement | Current Status | Gap / Evidence |
|---|---|---|---|
| 1 | Overview & features honestly categorized (mandatory, good-to-have, bonus) | **STALE / FAIL** | Claims Phases 7–12 are *"Not started"* (`README.md:107–118`). Must update M1–M6 (`PASS`), G1–G3 (`PASS`, noting G1 live verified via `gemini-3.5-flash-lite` override while `gemini-3.8-flash` had upstream 503s), and B1–B4 (`Not implemented`). |
| 2 | Deployment links (Web app, API, MCP URL) | **MISSING** | Only lists `http://localhost:8000/mcp`. Missing live Render API (`https://twiggy-genie-api-i8q9.onrender.com`), live MCP URL (`/mcp`), and web app URL (not yet deployed). |
| 3 | Demo video link (or explicit pending status) | **MISSING** | No demo video link or pending note anywhere in `README.md`. |
| 4 | Test token generation instructions (`POST /api/eval/token`) | **PARTIAL** | Present (`README.md:45–53`), **but** uses `http://localhost:8000` instead of the deployed HTTPS URL. |
| 5 | MCP Inspector & desktop-client connection instructions | **PARTIAL** | Covers MCP Inspector (`README.md:55–70`). **Missing** Cursor, Claude Desktop / `claude.ai`, and `mcp-remote` / Antigravity steps in `README.md` (partial Cursor/Claude snippets sit in `DEPLOYMENT.md:124–141` with `<your-service>` placeholder). |
| 6 | Genie demo account or safe demo procedure | **MISSING** | No demo account or safe signup/onboarding flow documented. |
| 7 | Three prompts to try | **MISSING** | Only lists an 8-step low-level MCP tool call sequence, not 3 natural-language Genie prompts to try. |
| 8 | Architecture summary & `ARCHITECTURE.md` link | **PARTIAL** | Link `./ARCHITECTURE.md` exists and resolves, **but** summary reflects Phase 5 only (calls `apps/web/` a *"Phase 0 skeleton"*, omits `agent/` package, G1/G2/G3). |
| 9 | Technology stack & dataset details (files, seed cmd, catalogue gaps) | **PARTIAL** | Lists `data/` symlink and seed command, **but** omits full tech stack versions (FastAPI, SQLAlchemy 2, Alembic, PG 18.6/18.7, `google-genai 3.12.0`, Next.js `15.5.31`, React `19.1`, Tailwind `4.1`), dataset files (`restaurants.*`, `dishes.*`, `intents.json`), and **catalogue gaps** (e.g., `430` dishes have `spice_level = 0` despite `twiggy_genie_v1/README.md` stating `1 to 5`; `882` duplicate dish names per restaurant; `9` closed restaurants; `8` injection-flagged descriptions; empty allergens ≠ guarantee). |
| 10 | Installation & configuration instructions + env variables | **PARTIAL** | Covers backend setup (`README.md:88–103`), **but** lacks frontend setup (`apps/web`: `npm ci`, `npm run dev`/`build`/`lint`/`typecheck`/`node --test`), Docker Compose instructions, and an environment-variable reference table matching `.env.example`. |
| 11 | API documentation (endpoint table + `/docs` link) | **STALE / FAIL** | Inline comma-separated list has only **18** routes (`README.md:84–86`). Missing **`GET /api/orders/{order_id}/events`** and all **6 `/api/chat/*` endpoints** (actual code has **`26`** endpoints: `GET /health` + `25` `@router.` routes). No table format and no `/docs` link. |
| 12 | Safety architecture & guardrail descriptions | **MISSING (in README)** | Brief bullet mentions policy checks; no structured guardrail table covering diet, known/unknown allergens (D5), closed restaurant, budget, ₹2,000 high-value confirmation, prompt-injection layers, confirmation security, and SSE redaction. |
| 13 | External MCP consent limitations | **MISSING (in README)** | Mentioned in `ARCHITECTURE.md:72`, **not** in `README.md`. |
| 14 | Evaluation command & actual results | **MISSING / STALE** | States *"No evaluation results exist yet (Phase 9)."* (`README.md:120`). Must add exact command (`evals.run`) and separate immutable Step 5 baseline, offline re-score, and Step 5F targeted live regression tables from `docs/phase9_final_evaluation_report.md`. |
| 15 | Evaluation metadata (model, date, commit) | **MISSING** | Needs `gemini-3.5-flash-lite` (override; `.env` default `gemini-3.8-flash`), date (`2026-12-26`), `PROMPT_VERSION = "1.4.0"`, and commit SHA once Phases 7–10 are committed. |
| 16 | Evaluation metrics (success, violations, tool calls, p50, p95, cost, failures) | **MISSING** | Available in `docs/phase9_final_evaluation_report.md` (`115/120` = `95.83%`, `118/120` offline = `98.33%`, `15/15` Step 5F; `0` violations; `2.07` avg tool calls; p50 `10,473.14 ms`, p95 `20,658.34 ms`; `\$0.464743` Step 5 + `\$0.020750` Step 5F; all 5 failures & `I32` fix documented). |
| 17 | Known limitations (all 5 required by p. 50) | **MISSING** | Must explicitly state: (1) order status is simulated, no payments; (2) external MCP clients cannot be forced to show preview to a human; (3) allergen data is catalogue-declared only (empty ≠ guarantee); (4) ETA is straight-line at assumed `20 km/h`; (5) ChatGPT connectors unsupported without OAuth. Also note `gemini-3.8-flash` upstream 503/timeout instability and the non-G3 client cart-sync timing finding. |

### 2.2 Required `ARCHITECTURE.md` Items (`model1.pdf`, p. 50)

| # | Required Section | Current Status | Gap / Evidence |
|---|---|---|---|
| 1 | Context diagram | **PASS (stale label)** | Mermaid flowchart present (`ARCHITECTURE.md:7–24`); header says *"Phases 0–5 complete"*. |
| 2 | Components & dependency rule | **PARTIAL** | Shows `api, mcp -> services -> policy, db` and `agent -> mcp`; missing component breakdown for `apps/api/app/agent/` (`llm.py`, `loop.py`, `consent.py`, `state.py`, `prompt.py`, `sse.py`, `audit.py`, `mcp_client.py`, `service.py`) and `apps/web/` (AppShell, ChatPane, CartPanel, PreviewCard, OrderStatusCard, hooks). |
| 3 | Data model | **PARTIAL** | Lists 14 tables from `0001_initial_schema` (`ARCHITECTURE.md:79`), but lacks an ER/table-relationship summary and indexes. |
| 4 | Authentication flow | **PARTIAL** | Bullet summary only (`ARCHITECTURE.md:78`); missing sequence/lifecycle notes (signup/login/logout/eval token, Bearer header via `fetch()` for SSE, rate limits). |
| 5 | Order & confirmation sequence | **PARTIAL** | Prose summary (`ARCHITECTURE.md:71`); **no** sequence diagram of `preview_order → user approval → place_order → >₹2,000 second confirm → simulator`. |
| 6 | Policy module | **PASS (brief)** | Mentions `app/policy/`, veg/jain/egg/nonveg, D5 unknown allergens, ETA formula, omitted `description`. |
| 7 | Agent loop & consent | **MISSING** | Entire Phase 7 agent loop (`max_tool_calls=8`, `max_arg_repairs=1`, `60 s` timeout, `generate_content_stream` G1, `StreamingTextRedactor`, `PREFERENCE_MEMORY` G2, `_REFERENTLESS_QTY_RE` guard, consent state machine, direct Confirm bypass, dual no-retry after `place_order`) is **completely absent** from `ARCHITECTURE.md`. |
| 8 | Prompt injection defence | **MISSING (dedicated section)** | Mentions omitting `description` only; lacks the 5-layer injection defence from `model1.pdf` p. 36 (no descriptions, structured fields, no dangerous tools, state-based consent, control/bidi stripping + truncation). |
| 9 | Deployment topology | **MISSING** | Zero Render / Neon / pooled PgBouncer (`statement_cache_size=0`, `sslmode→ssl`) / CORS / `ALLOWED_HOSTS` / cold-start / planned frontend hosting diagram or section. |
| 10 | Architecture decisions D1–D7 **with reasons** | **PARTIAL** | Table lists D1–D7 + F10 working defaults (`ARCHITECTURE.md:83–92`), **without rationale/reasons** for each choice. |

### 2.3 Repository Requirements (`model1.pdf`, p. 51)

| Requirement | Current Status | Evidence |
|---|---|---|
| Public repo, created after brief unlocked | **MANUAL / PARTIAL** | `origin` is `https://github.com/VarunXgowda/twiggy-genie` (public visibility & creation date require manual GitHub check). |
| `README`, `ARCHITECTURE.md`, `.env.example`, lockfiles, migrations, seed, tests, eval report | **PARTIAL** | All exist **locally** (`apps/api/poetry.lock`, `apps/web/package-lock.json`, `0001_initial_schema.py`, `scripts/seed.py`, tests, `docs/phase9_final_evaluation_report.md`), **but** Phases 7–10, `evals/`, and `docs/` are **uncommitted** on local disk (`HEAD` is still `66cb1fd`). |
| No secrets or real personal data in history | **PASS** | `git ls-files` shows only `.env.example`; `.env`/`.env.neon` are `0600` and gitignored; Phase 9 confirmed `0` secret hits across all `12` files in `evals/results/`. |
| CI green on submitted commit; tag `submission` | **NOT READY** | No `submission` tag yet; CI lacks a PostgreSQL service container (`REQUIRE_POSTGRES_TESTS=1` not run) and lacks `node --test tests/order-tracking.test.mjs`. |

---

## 3. Detailed File-by-File Findings

### 3.1 `README.md`
- **Stale status banner** (`line 5`): says Phases 0–5 complete (`44/44 pytest`), whereas actual local baseline is **Phases 0–10 complete (`195 passed, 1 skipped` PG pytest + `5/5` Node unit tests)**.
- **Stale `apps/web/` description** (`line 16`): says *"Phase 0 skeleton; UI scheduled for Phase 8"* — actual `apps/web/` is a complete Next.js `15.5.31` application with auth, profile, chat SSE, cart panel, preview/confirm/high-value modal, orders history/detail, and live G3 `OrderStatusCard`.
- **Missing API endpoints** (`lines 84–86`): omits **`GET /api/orders/{order_id}/events`**, **`POST /api/chat/sessions`**, **`GET /api/chat/sessions`**, **`GET /api/chat/sessions/{session_id}`**, **`POST /api/chat/sessions/{session_id}/messages`**, **`POST /api/chat/sessions/{session_id}/messages/stream`**, and **`POST /api/chat/sessions/{session_id}/confirm`**.
- **Outdated roadmap table** (`lines 107–118`) and *"No evaluation results exist yet"* (`line 120`).
- **Missing required sections:** Deployment links, demo video status, demo account/procedure, 3 prompts to try, Cursor/Claude/Antigravity snippets, tech stack versions, dataset files & gaps, frontend setup & env var table, `/docs` link, safety guardrail table, external-client consent limit, full Phase 9 eval table + failure/fix story, and all 5 required limitations.
- **Note on `place_order` wording** (`line 40`): correctly describes the MCP contract (`confirmation_id` required for external MCP clients), while needing a note that Genie's in-app agent supplies `confirmation_id` strictly from server-side consent state (never trusting model args).

### 3.2 `ARCHITECTURE.md`
- Stale Phase 5 header (`line 3`, `44/44 pytest`).
- Missing Phase 7–10 subsystems: `app/agent/` (MCP client adapter, `GeminiProvider` + `generate_content_stream`, `StreamingTextRedactor`, `consent.py`, `state.py`, `prompt.py`, `_REFERENTLESS_QTY_RE` guard, direct Confirm bypass), G2 `get_user_preference_memory()`, G3 no-skip `stream_order_events()` + `useOrderStatusInChat` / `OrderStatusCard`, and Phase 8 Next.js architecture + CSP.
- Missing dedicated **order/confirmation sequence diagram**, **auth flow**, **5-layer prompt-injection defence**, **deployment topology** (Render + Neon PgBouncer pooler + TLS), and **rationale for D1–D7**.
- *Minor accuracy note:* `ARCHITECTURE.md:83` lists `D1–D7` + `F10`; keep exact `F10` label distinct from `D1–D7`.

### 3.3 `DEPLOYMENT.md` & `render.yaml`
- `DEPLOYMENT.md:3` still says *"Phase 6 status: ... awaiting dashboard accounts"* even though Neon (`twiggy-genie-prod`, PG 18.7) and Render (`https://twiggy-genie-api-i8q9.onrender.com`) are already deployed at commit `66cb1fd`.
- `DEPLOYMENT.md:30, 88, 102, 128` still contain `<your-username>`, `<your-repo>`, and `<your-service>` placeholders.
- `DEPLOYMENT.md:97` states `LLM_PROVIDER`, `LLM_MODEL`, `LLM_API_KEY` *"belong to Phase 7"* and `render.yaml` does **not** yet list those env vars (`sync: false` for `LLM_API_KEY`).
- `DEPLOYMENT.md:27` suggests `git add .` — recommend advising reviewers to verify `git status` excludes `.env`, `.env.neon`, backups, and unintended local files before staging.

### 3.4 `.env.example`
- **Accurate & secret-free.** Covers runtime, local PG, `DATABASE_URL`, `AUTH_SECRET` (optional), `TOKEN_TTL_DAYS`, URLs (`PUBLIC_BASE_URL`, `MCP_INTERNAL_URL`, `NEXT_PUBLIC_API_URL`), `ALLOWED_ORIGINS`, `ALLOWED_HOSTS`, `LLM_PROVIDER=gemini`, `LLM_MODEL=gemini-3.8-flash`, `LLM_API_KEY=` (empty), and policy/simulator defaults.
- **Minor addition opportunity:** document `APP_ENV=production` requirement note (production startup guard rejects missing/non-PostgreSQL `DATABASE_URL`).

### 3.5 `.github/workflows/ci.yml`
- **Backend job:** Runs `ruff check`, `ruff format --check`, `mypy`, and `pytest` — **Gap:** no PostgreSQL service container and no `REQUIRE_POSTGRES_TESTS=1`, so all live PostgreSQL, MCP HTTP, agent-loop, SSE, and preference-memory tests are **skipped** in CI!
- **Frontend job:** Runs `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build` — **Gap:** does not run `node --test tests/order-tracking.test.mjs`!
- **Note on Python version:** CI uses Python `3.12` (matches `render.yaml` `3.12.9`), while local dev ran on Python `3.14.6` — worth noting as a minor environment difference.

### 3.6 Dataset & Seeding Docs (`twiggy_genie_v1/README.md`)
- Original supplied dataset is preserved unmodified (via `data -> twiggy_genie_v1` symlink).
- **Documented discrepancy:** `twiggy_genie_v1/README.md:10` says `spice_level (1 to 5)`, whereas `apps/api/app/db/models.py` (finding `F7`) documents **`430` dishes with `spice_level = 0`**. Mention this catalogue gap in `README.md` without modifying the supplied dataset file!

### 3.7 Phase 9 & Phase 10 Reports (`docs/`)
All 7 reports in `docs/` are accurate, internally consistent, and timestamped:
- `docs/phase9_final_evaluation_report.md` (separates Step 5 immutable `115/120`, offline re-score `118/120`, and Step 5F `15/15`; discloses `gemini-3.5-flash-lite` override vs `.env` default `gemini-3.8-flash`).
- `docs/phase10_readiness_audit.md`
- `docs/phase10_g1_implementation_report.md` (`192 passed, 1 skipped`)
- `docs/phase10_g1_live_verification_report.md` (`PASS` on `gemini-3.5-flash-lite` override; `gemini-3.8-flash` blocked by upstream 503/timeout)
- `docs/phase10_g2_implementation_report.md` (`195 passed, 1 skipped`)
- `docs/phase10_g3_implementation_report.md` (`195 passed, 1 skipped` + `5/5` Node unit tests)
- `docs/phase10_g3_final_verification_report.md` (live browser E2E `PASS` + documents pre-existing client cart-sync timing defect honestly)

**Note:** `docs/phase9_final_evaluation_report.md` states `PROMPT_VERSION = "1.4.0"` and `evals/run.py` path; both match the actual repo. Remember to link `docs/phase9_final_evaluation_report.md` (and Phase 10 reports) from `README.md`!

---

## 4. Actual API Endpoints vs. `README.md`

Verified from `@router.` decorators across `apps/api/app/api/*.py` plus `GET /health` (`apps/api/app/main.py`): **26 endpoints total** (`18` listed in `README.md`, **`8` missing from `README.md`? Wait — `GET/PATCH /api/profile` counts as 2, so `19` listed vs `26` actual = `7` missing:** 1 SSE order stream + 6 `/api/chat/*` routes).

| Group | Missing from `README.md` |
|---|---|
| Orders | `GET /api/orders/{order_id}/events` |
| Chat / Genie | `POST /api/chat/sessions`, `GET /api/chat/sessions`, `GET /api/chat/sessions/{session_id}`, `POST /api/chat/sessions/{session_id}/messages`, `POST /api/chat/sessions/{session_id}/messages/stream`, `POST /api/chat/sessions/{session_id}/confirm` |

*(Plus `POST /mcp` Streamable HTTP MCP server mount and FastAPI `/docs` OpenAPI UI.)*

---

## 5. Broken Links & Stale Commands

- **Broken local markdown links:** **None found** (`./ARCHITECTURE.md` exists).
- **Placeholder/stale URLs:**
  - `README.md`: uses `http://localhost:8000` everywhere instead of deployed `https://twiggy-genie-api-i8q9.onrender.com` for Section 19 eval-token & client connection snippets.
  - `DEPLOYMENT.md`: contains `<your-username>`, `<your-repo>`, `<your-service>` placeholders.
- **Stale / missing commands in `README.md`:**
  - Missing frontend install/dev/test/build commands (`cd apps/web && npm ci && node --test tests/order-tracking.test.mjs && npm run typecheck && npm run lint && npm run build`).
  - Missing evaluation command (`cd apps/api && PYTHONPATH=../..:. poetry run python -m evals.run --mode fake --repeat 3` / `--mode live --model gemini-3.5-flash-lite --repeat 3`).
  - Test result claims (`44/44 pytest`) are outdated vs actual **`195 passed, 1 skipped` + `5/5` Node unit tests**.

---

## 6. Security & Secret-Exposure Review

| Check | Status | Evidence |
|---|---|---|
| `.env` and `.env.neon` excluded from Git | **PASS** | `.gitignore` ignores `.env` and `.env.*` (except `.env.example`); `git ls-files` lists only `.env.example`. |
| Local secret file permissions | **PASS** | Both `.env` and `.env.neon` are `0600` (`-rw-------`). |
| No real tokens/keys in `README.md`, `ARCHITECTURE.md`, `DEPLOYMENT.md`, `.env.example` | **PASS** | Only placeholders (`tg_...`, `cnf_...`, `replace_with_local_dev_password`, empty `LLM_API_KEY=`). |
| Evaluation artifacts secret hygiene | **PASS** | Phase 9 audit verified `0` secret hits across all `12` files in `evals/results/`. |
| No personal emails/phones in documentation | **PASS** | Only generic examples (`user@example.com`). |

---

## 7. Prioritized Correction List

### P0 — Required Before Submission
1. **Rewrite/update `README.md`** to cover all 17 Section 19 checklist items: Phases 0–10 status (`M1–M6`, `G1–G3`, `B1–B4` honestly), live Render API/MCP URLs + web app & demo video status, `curl` test-token example against live host, MCP Inspector + Cursor + Claude Desktop + Antigravity snippets, demo procedure + 3 prompts, stack/dataset/gaps, full backend+frontend+eval commands, complete 26-endpoint API table + `/docs` link, guardrail table + external-client consent limit, full Phase 9 eval metrics (all 3 tables separately + `I32` failure/fix walkthrough per Section 20 #8), and all 5 required limitations.
2. **Update `ARCHITECTURE.md`** with Phase 7–10 components (`app/agent/*`, `apps/web/*`), order & confirmation sequence diagram, authentication flow diagram/notes, agent loop + G1/G2/G3 architecture, 5-layer prompt-injection defence, Render + Neon deployment topology (incl. PgBouncer `statement_cache_size=0` & TLS normalization), and rationale for D1–D7 (plus F10).
3. **Commit & verify submission state (with user approval):** Stage Phases 7–10, `evals/`, `docs/`, updated root docs; ensure `.env`/`.env.neon` stay ignored; verify CI passes on `main`; tag `submission`.

### P1 — Strongly Recommended
4. **Update `DEPLOYMENT.md` & `render.yaml`:** Record actual completed Phase 6 deployment status, replace placeholders with live Render/Neon info (zero secrets), add `LLM_PROVIDER` / `LLM_MODEL` / `LLM_API_KEY` (`sync: false`) to `render.yaml`, and document optional frontend deployment + careful `git status` review before `git add`.
5. **Upgrade `.github/workflows/ci.yml`:** Add a PostgreSQL service container (`postgres:16` or `18`), run migrations + seed + `REQUIRE_POSTGRES_TESTS=1 poetry run pytest -rs`, and add `node --test tests/order-tracking.test.mjs` to the `web` job.

### P2 — Nice to Have / Follow-up
6. Fix the minor client cart-sync timing bug documented in `docs/phase10_g3_final_verification_report.md` §8 (and minor `OrderSuccessCard` title / chat header badge polish) if doing a polish commit before deploying `apps/web`.
7. Add one minor note in `.env.example` documenting the production `DATABASE_URL` startup guard.

---

## 8. Submission Readiness Verdict

**Verdict: `NOT READY FOR SUBMISSION (DOCUMENTATION STALE & PHASES 7–10 UNCOMMITTED)`**

- **Code & evidence readiness:** **STRONG** (Phases 0–10 implemented locally, `195 passed, 1 skipped` PG pytest, `5/5` Node unit tests, Next.js build clean, Phase 9 & 10 reports thorough and honest, secret hygiene clean).
- **Documentation & submission packaging:** **NEEDS UPDATE** (`README.md` & `ARCHITECTURE.md` frozen at Phase 5; `DEPLOYMENT.md`/`render.yaml` behind live Phase 6–10; CI skips PG/Node tests; Phases 7–10 uncommitted; web app deployment & demo video pending).

Stopped after creating `docs/phase11_documentation_audit.md`. No source code, docs, env files, DB, deployment, or Git state was modified. Phase 12 was **not** started.
