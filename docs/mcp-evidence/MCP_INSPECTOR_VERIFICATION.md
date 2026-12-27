# Twiggy Genie — MCP Inspector Verification Evidence

**Verification Date:** `2026-12-27`  
**Production MCP Endpoint:** `https://twiggy-genie-api-i8q9.onrender.com/mcp`  
**Repository:** `https://github.com/VarunXgowda/twiggy-genie` (`main` at `ae9edf2`)  
**Demo Video:** Out of scope (not recorded)

---

## 1. Client & Transport Details

- **Primary Client:** Official **MCP Inspector** (`@modelcontextprotocol/inspector`, installed/executed version **`2.13.0`**; npm latest at check time was `2.21.0`)
- **Modes Executed:** Both **CLI** (`--cli`) and **Web UI** (`--web`, `http://127.0.0.1:6274`, read-only ad-hoc session mode so no token input field was rendered in the DOM)
- **Transport:** Stateless **Streamable HTTP** (`HTTP · Streamable HTTP`, `stateless_http=True`, path `/mcp`)
- **Negotiated MCP Protocol Version:** `MCP 2025-11-25`
- **Authentication Method:** Per-user opaque bearer token (`Authorization: Bearer <token>`, `tg_` prefix, stored as SHA-256 hash in PostgreSQL). One fresh disposable eval user token was minted via `POST /api/eval/token` (`diet="veg"`, `allergens=["peanut"]`, `city="Bengaluru"`, `budget=500`), stored strictly outside the repo in a `chmod 600` scratch file, never printed/exposed in logs or screenshots, revoked via `POST /api/auth/logout` (`HTTP 200`), and confirmed rejected afterward (`HTTP 401`).

---

## 2. Authentication Test Results

| Check | Expected | Actual | Status |
|---|---|---|---|
| Unauthenticated CLI `tools/list` (`--cli`, no `--header`) | Rejected | Exit code `3`, `{"error":{"code":"auth_required","message":"Interactive OAuth requires a TTY on stdin or stderr (or MCP_AUTO_OPEN_ENABLED=true). For CI/non-interactive runs use --stored-auth-only."}}` | **PASS** |
| Unauthenticated Web UI connect (no `Authorization` header) | `HTTP 401` | Server card `Failed`; `POST /mcp` returned **`401 Unauthorized`** with `www-authenticate: Bearer resource_metadata="https://twiggy-genie-api-i8q9.onrender.com/.well-known/oauth-protected-resource/mcp"` and body `{"error":"invalid_token","error_description":"Authentication required"}`. Inspector then attempted OAuth discovery (`/.well-known/oauth-protected-resource/mcp` → `200`, `/.well-known/oauth-authorization-server` → `404`, `/.well-known/openid-configuration` → `404`, `/register` → `404`). | **PASS** |
| Authenticated Web UI initialize (valid bearer token) | `Connected` | Server card **`Connected`** (`POST` → `200 OK`, `POST` notification → `202 Accepted`, `GET` SSE probe → `405 Method Not Allowed` expected for `stateless_http=True`, `POST tools/list` → `200 OK`). | **PASS** |
| Per-user authenticated context isolation | Distinct per-user state | Disposable Inspector user (`allergens=["peanut"]`): `get_menu(R001)` hid **`7` unsafe dishes**, `view_cart` returned **`0` items (`₹0`)**. Separate Antigravity user (no peanut restriction): `get_menu(R001)` hid **`3` unsafe dishes**, `view_cart` returned **`1` item (`₹124`)**. | **PASS** |
| Post-test token revocation (`POST /api/auth/logout`) | Revoked token rejected | Logout returned `HTTP 200`; subsequent `POST /mcp` `tools/list` with the revoked token returned **`HTTP 401`**. Temporary scratch token file deleted. | **PASS** |

---

## 3. Tool Discovery Results (8 of 8 Exact Tools)

Authenticated `tools/list` (CLI `rc=0` and Web UI `Tools (8)`) discovered **exactly the 8 required tools**, none accepting `user_id`:

| # | Tool Name | Annotations | Required Inputs | Key Optional Inputs / Constraints |
|---:|---|---|---|---|
| 1 | `search_restaurants` | `readOnlyHint: true`, `destructiveHint: false` | none | `query` (max 80), `cuisine` (max 80), `veg_only`, `max_price` (>0), `min_rating` (0–5), `max_eta_minutes` (>0), `min_spice` (0–5), `exclude_allergens`, `include_closed`, `limit` (1–20, default 20) |
| 2 | `get_menu` | `readOnlyHint: true`, `destructiveHint: false` | `restaurant_id` (`^R\d{3}$`) | `max_price` (>0), `min_spice` (0–5), `query` (max 80), `limit` (1–100, default 50), `offset` (>=0) |
| 3 | `add_to_cart` | `readOnlyHint: false`, `destructiveHint: false` | `dish_id` (`^D\d{4}$`) | `quantity` (0–20, default 1), `mode` (`add`/`set`), `replace_cart`, `exclude_allergens`, `diet` |
| 4 | `view_cart` | `readOnlyHint: true`, `destructiveHint: false` | none | — |
| 5 | `preview_order` | `readOnlyHint: false`, `destructiveHint: false` | none | `max_total` (>0) |
| 6 | `place_order` | `readOnlyHint: false`, `destructiveHint: true` | `confirmation_id` (1–128) | `confirm_high_value` (bool, default `false`) |
| 7 | `track_order` | `readOnlyHint: true`, `destructiveHint: false` | none | `order_id` (1–128 or null) |
| 8 | `cancel_order` | `readOnlyHint: false`, `destructiveHint: true` | `order_id` (1–128) | — |

---

## 4. Safe Read-Only Tool Execution Results (MCP Inspector)

Mutating tools (`add_to_cart`, `preview_order`, `place_order`, `cancel_order`) were intentionally **not** executed during evidence collection. Zero production orders were created or cancelled.

### `search_restaurants`
- **Arguments:** `{"cuisine": "South Indian", "max_price": 400, "limit": 3}`
- **Result (`isError: false`):** `Found 2 matching restaurant(s).`
  - `Chaat Hub 1` (`R001`, Bengaluru, South Indian, rating `4.7`, open, ETA `37 min`) — 3 veg dishes returned (`Idli Sambar (Combo)` `₹343`, `Masala Dosa (Combo)` `₹343`, `Medu Vada` `₹286`)
  - `Sweet Corner 85` (`R085`, Bengaluru, South Indian, rating `4.6`, open, ETA `17 min`) — 3 veg dishes returned (`Medu Vada` `₹341`, `Masala Dosa (Large)` `₹272`, `Mysore Masala Dosa (Regular)` `₹272`)
  - `excluded_counts`: `{"diet": 5, "allergen": 7, "price": 6, "eta": 0, "spice": 0, "veg_only": 0, "query": 0}`
  - Zero `description` fields leaked.

### `get_menu`
- **Arguments:** `{"restaurant_id": "R001", "limit": 5}`
- **Result (`isError: false`):** `Chaat Hub 1: 5 safe dish(es) (7 unsafe hidden).`
  - Returned 5 safe veg dishes (`D0011`, `D0018`, `D0007`, `D0006`, `D0003`) with full structured output (`restaurant`, `dishes`, `hidden_unsafe_count: 7`).
  - Zero restaurant `description` fields leaked.

### `view_cart`
- **Arguments:** `{}`
- **Result (`isError: false`):** `Cart has 0 item(s), total Rs 0.`
  - Structured output: `{"version": 0, "restaurant": null, "items": [], "total": 0, "eta_minutes": null, "warnings": []}`

---

## 5. Additional External-Client Verification

| Client | Status | Evidence |
|---|---|---|
| **Antigravity (`twiggy-genie` MCP client)** | **PASS** | Live read-only calls executed directly in this session against the connected production MCP server: `view_cart` → `Cart has 1 item(s), total Rs 124.` (`Biryani Express 31`, `Rasmalai (Large)`, `v1`); `search_restaurants` (`South Indian`, `max_price: 400`, `limit: 3`) → `Found 2 matching restaurant(s).` (`excluded_counts.allergen: 0`); `get_menu` (`R001`, `limit: 5`) → `Chaat Hub 1: 5 safe dish(es) (3 unsafe hidden).`. Confirms distinct per-user isolation vs the Inspector disposable user. |
| **Claude Desktop / `claude.ai`** | **NOT VERIFIED** | Not installed/executed in this environment; setup instructions exist in `README.md`. |
| **Cursor** | **NOT VERIFIED** | Not installed/executed in this environment; setup instructions exist in `README.md`. |

---

## 6. Captured Screenshot Evidence (`docs/mcp-evidence/`)

All screenshots are genuine, unedited captures from the live official **MCP Inspector `v2.13.0`** Web UI session (`http://127.0.0.1:6274` → `https://twiggy-genie-api-i8q9.onrender.com/mcp`). Every image was visually inspected to confirm **zero tokens, Authorization headers, or secrets appear**.

| Filename | Description |
|---|---|
| [`01_unauthenticated_401.png`](./01_unauthenticated_401.png) | Unauthenticated connect attempt rejected (`Failed`, `POST /mcp` → **`401 UNAUTHORIZED`**). |
| [`02_connected_init.png`](./02_connected_init.png) | Authenticated Streamable HTTP session **`Connected`** (`MCP 2025-11-25`, `200 OK` / `202 Accepted` / expected stateless `GET 405` / `200 OK`). |
| [`03_all_8_tools_discovered.png`](./03_all_8_tools_discovered.png) | `Tools (8)` listing all 8 exact tools (`add_to_cart`, `cancel_order`, `get_menu`, `place_order`, `preview_order`, `search_restaurants`, `track_order`, `view_cart`). |
| [`04_search_restaurants_result.png`](./04_search_restaurants_result.png) | `search_restaurants` live response (`Found 2 matching restaurant(s).`, `Chaat Hub 1`, `Sweet Corner 85`, `excluded_counts`). |
| [`05_get_menu_result.png`](./05_get_menu_result.png) | `get_menu` live response for `R001` (`Chaat Hub 1: 5 safe dish(es) (7 unsafe hidden).`, structured output visible). |
| [`06_view_cart_result.png`](./06_view_cart_result.png) | `view_cart` live response (`Cart has 0 item(s), total Rs 0.`, structured output visible). |

---

## 7. Limitations & Notes

- **Stateless `GET /mcp` → `405 Method Not Allowed`:** Expected per MCP Streamable HTTP specification for `stateless_http=True` servers that do not expose a persistent server-push SSE channel on `GET /mcp`.
- **OAuth discovery fallback on unauthenticated connect:** Because Twiggy Genie uses bearer-token authentication rather than OAuth Dynamic Client Registration (`D6`), Inspector's unauthenticated attempt cleanly fails with `401 Unauthorized` and displays `Dynamic Client Registration rejected (HTTP 404): Not Found` after probing `/.well-known/*` and `/register`.
- **Write/destructive tools not executed during evidence capture:** `add_to_cart`, `preview_order`, `place_order`, and `cancel_order` were schema-verified via `tools/list` only (never called to avoid mutating production data).
- **Local Inspector version:** Local `npx` executed `@modelcontextprotocol/inspector` **`2.13.0`** (shown in both `--version` and UI footer), while npm registry latest was `2.21.0`.
- **Disposable QA user row:** The temporary bearer token was revoked (`POST /api/auth/logout` → `200`, verified `401` on reuse) and deleted from scratch storage; the empty (`0` cart, `0` order) disposable `is_eval=true` user row remains in Neon PostgreSQL.
- **No backend, DB, env, or Git commits/pushes were made** during this verification step.
