# Codex Handoff — QA Agent & Market Data SPT (2026-12-22)

## 1. Current Branch & Git Status
- **Repo / Worktree:** `a:\InfraCode\AM-Portfolio-grp\worktrees\qa-dev-backend-deploy-plan`
- **Current Branch:** `feat/qa-perf-and-ui-redesign-20261222` (base: `origin/develop`, pushed to `origin` at `e3cf924`)
- **Open PRs (DO NOT MERGE without user approval):**
  - **PR #30:** https://github.com/AM-Portfolio/am-qa-agents/pull/30 (`feat/qa-perf-and-ui-redesign-20261222` → `develop`) — backend event-loop/probe fixes + UI design-system polish, `CustomDropdown`, progressive loading, `NestedScrollView` scrolling.
  - **PR #29:** https://github.com/AM-Portfolio/am-qa-agents/pull/29 (`fix/qa-local-dev-login-20261222` → `develop`) — `am-identity` handoff exchange + Keycloak profile preservation + local SSO callback.
  - **Branch ready for PR:** `fix/qa-runner-content-type-timeout` (commit `8a5bf41`) — `Content-Type: application/json`, JSON body serialization, `60s` k6 timeout.

---

## 2. User Work Pattern & Preferences
- **Spawn subagents in parallel** whenever tasks split cleanly to speed up execution.
- **Keep chat updates concise** (Hinglish/English mix, short summaries, no long command dumps in chat).
- **Use systematic debugging (`systematic-debugging` skill):** verify root causes with real logs/traces/Chrome DevTools before proposing or applying fixes.
- **Verify end-to-end live:** check pod health, API HTTP statuses/latencies, and open/inspect the actual Chrome UI (`http://127.0.0.1:8151/...`).
- **Design system:** always reuse `am_design_system` tokens & widgets (`CustomDropdown`, `GlassCard`, `AppColorsTheme`, `AppRadii`).
- **Git & secrets safety:** never merge PRs until the user explicitly approves; never commit unrelated dirty files; never print tokens, passwords, or secrets.

---

## 3. Work Summary (Completed)
1. **Disk Space Freed on `A:`:** Cleared unused `build/` folders and stale `A:\temp\flutter_tools.*` temp folders (`0 GB → 4.47 GB` free).
2. **QA Portal Local Dev Login Fixed (PR #29):**
   - Root cause: `am-auth-ui-dev` mints handoff codes on **`am-identity-dev`** (`POST /auth/handoff/mint`), while `am-qa-agents-dev` only checked its own in-memory `_CENTRAL_HANDOFFS` dict → `401 Invalid or expired AM handoff code`.
   - Fix: Added `_exchange_identity_handoff` in `qa-agent/specs/main.py`, fixed `PUT /users/{id}` wiping `email`/name in `qa-agent/specs/security/qa_realm_provisioner.py`, and fixed local callback (`/?qa_sso=1`) in `auth_service.dart`.
   - Verified: `16/16` pytest passed + live Chrome login to `http://127.0.0.1:8151/ui-flows` (`200 OK`).
3. **QA Runner `Content-Type` & Timeout Fixed (`fix/qa-runner-content-type-timeout`):**
   - Root cause: `POST /v1/market-data/ohlc` & `quotes` failed with `500 Content-Type is not supported` (missing `Content-Type: application/json`), and `historical-performance` / `movers` timed out at `30s`.
   - Fix: Auto-set `Content-Type: application/json` + `json.dumps`/`JSON.stringify`, raised k6 request timeout `30s → 60s`.
   - Verified: Re-run `75f0abd7-3898-413a-b25a-7ea1a6f4a5ed` went from **`4/8` → `8/8 PASSED (100%)`**.
4. **Market Data `am-specs` Full Dataset Pack & OpenAPI Catalog Seeded:**
   - Rendered full `dev` pack (`180` cases across `71/104` ops) from `a:\InfraCode\AM-Portfolio-grp\am-specs` and synced to Dev QA Agent as **`payload_set_version: 2`** (`label: data-gen-full`, `6` workflows synced).
   - Bypassed live `403` OpenAPI discovery by seeding `am-specs/services/am-market-data/openapi.json` (`100` paths, `104` ops) via `POST /api/catalog/am-market-data/openapi/seed` → catalog now has **`104` ops** (`synced-cache`).
   - Remapped all **57/57 safe read-only APIs** to exact catalog `api_id`s in **`payload_set_version: 3`** (`am-specs-safe-57-catalog-ids`, active).
5. **Backend Event-Loop & UI Redesign (PR #30, commit `e3cf924`):**
   - Backend: Added missing `import asyncio` in `specs/main.py`, offloaded blocking sync DB/file work with `await asyncio.to_thread(...)` on all 8 hot run endpoints, made `GET /health` non-blocking (`?details=true` for DB stats), raised k6 timeout to `60s`.
   - UI: Replaced raw `DioException` text with `friendlyApiError` + `GlassCard` error banner, fixed `running`/`pending` showing red `FAIL` on `/runs`, added **4-stage live workflow pipeline card**, switched Execute bar to **single-row compact layout + `am_design_system` `CustomDropdown`**, added **progressive fast loading** (`GET /runs/{id}` renders immediately), and refactored Run Detail to **`NestedScrollView`** for smooth full-page scrolling.
   - Deployed backend `ghcr.io/am-portfolio/am-qa-agents/am-qa-agents:51028258775` to Dev (`am-agents-dev`) and built/verified local UI (`local-e3cf924` at `http://127.0.0.1:8151`).

---

## 4. Current Live Status
- **Dev QA Backend:** `am-qa-agents-dev` (`am-agents-dev`) running `ghcr.io/am-portfolio/am-qa-agents/am-qa-agents:51028258775` (`GET https://qa-dev.asrax.in/qa/health` → `{"status":"ok","service":"am-qa-agents"}`).
- **Local QA UI:** `http://127.0.0.1:8151` serving `local-e3cf924` (connected to `https://qa-dev.asrax.in/qa`).
- **Kubeconfig:** `C:\Users\ssd26\Downloads\kubeconfig (3).dev`.
- **Previous 57-API run (`fe46982a-8a0b-44c6-9bcb-0e8b6573a2f3`):** cleared as `stale running state cleared on startup` during the old pod's liveness restart (before the `asyncio.to_thread` fix deployed).
- **Known UI polish items (minor, at `1536×695`):**
  1. `VUs` and `Calls` floating labels slightly clip at the top edge of the compact Execute row.
  2. `Run` / `Clear cache` buttons scroll slightly off the right edge of the single horizontal row.
- **Note on GHCR:** Local `docker push` to GHCR returns `permission_denied: write_package`; always build/push images via GitHub Actions (`qa-agent.yml` / `qa-portal-ui.yml`) and deploy with `kubectl set image`.

---

## 5. Next Work for Codex (Prompt / Checklist)
1. **Pick up branch:** `feat/qa-perf-and-ui-redesign-20261222` (PR #30) in `a:\InfraCode\AM-Portfolio-grp\worktrees\qa-dev-backend-deploy-plan`. Do **not** merge PR #29/#30 without user approval.
2. **Run full `am-market-data` SPT (all `104` operations, starting with the `57` safe APIs in `payload_set_version: 3`):**
   - Trigger a fresh **57-API bulk SPT run** on Dev using `config_id: "65d397d9-7843-4b28-b0a4-ac31b629a717"`, `payload_set_version: 3`, `environment: "dev"`.
   - Monitor live in `http://127.0.0.1:8151/runs/<run_id>` and verify the new `asyncio.to_thread` backend handles all 57 APIs without event-loop stalls or liveness kills.
   - Generate payloads and safely test the remaining **`47` endpoints** (`14` mutating/auth/sync/stream/watchlist + `33` uncovered admin/scheduler/calc/brokerage/margin/stream-connect) with **dev-only guards** (skip destructive production mutations; clean up any test watchlists created).
3. **Fix any backend gaps/bugs found using `systematic-debugging`:**
   - Check `am-market-data-dev` pod logs for:
     - `HttpMediaTypeNotSupportedException` returning `500` instead of `415`.
     - Slow latency on `GET /v1/analysis/indices/historical-performance?years=10` (`~25.8s`) and `GET /v1/analysis/movers` (`~7.5s`).
     - Kafka producer `TimeoutException` (`120s`) log flood & heavy `DEBUG MongoTemplate` logs.
   - Check `am-qa-agents-dev` DNS failures for `temporal-rpc-prod.asrax.in:7233` and `qdrant.am-ai.svc.cluster.local:6333`.
   - Produce a complete final `104`-endpoint Market Data SPT report (pass/fail, HTTP status, avg latency, exact error reasons, excluded endpoints).
4. **Fix the 2 minor Execute bar polish items** on PR #30 (`VUs`/`Calls` floating label top clipping + ensure `Run` / `Clear cache` remain visible at `1536×695`).

---

## 6. Playbook: How to Use QA Agent with MCP to Test Any Service (Reference for `am-market-data` & Next Target: `am-portfolio`)

### A. QA Agent Endpoints & MCP Connection
- **MCP endpoint (Streamable HTTP / SSE):** `https://qa-dev.asrax.in/qa/mcp`
- **REST API base:** `https://qa-dev.asrax.in/qa`
- **Local QA UI:** `http://127.0.0.1:8151` (Dev Portal: `https://qa-dev.asrax.in/qa/ui/`)
- **OpenAPI schema:** `https://qa-dev.asrax.in/qa/openapi.json`
- **Key MCP tools** (verify via `POST /qa/mcp` with `tools/list`):
  - `spt_health` — check QA Agent & DB health
  - `spt_list_profiles` — list registered test/SPT profiles
  - `spt_generate_all_payloads` — generate/try payloads for a service (e.g. `service=<svc> environment=dev try_each=true write_back=false allow_llm=false prefer_stored=true max_attempts=1`)
  - `spt_execute_run` — trigger a profile/config run (if event-loop error occurs, use REST `POST /qa/api/runs/execute`)
  - `qa_flow_execute` — execute authored multi-step API flows
- **Key REST endpoints:**
  - `GET /api/catalog` & `GET /api/catalog/{service}/apis`
  - `POST /api/catalog/{service}/openapi/seed?environment=dev&from_payload_set=false`
  - `GET /api/payload-sets?service={service}`
  - `POST /api/payloads/generate-all`
  - `POST /api/runs/execute` (async with `wait: false`)
  - `GET /api/runs/{run_id}`, `/apis`, `/traces`, `/baseline`, `/artifacts`

### B. Step-by-Step Guide to Test Any Service (Next Target: `am-portfolio`)
1. **Get Service Contract & Templates from `am-specs`:**
   - OpenAPI snapshot: `a:\InfraCode\AM-Portfolio-grp\am-specs\services\<service>\openapi.json`
   - Data-gen templates (SoT): `a:\InfraCode\AM-Portfolio-grp\am-specs\templates\data-gen\service\<service>\`
   - Check Postman collection / datasets if present under `am-specs\services\<service>\datasets\`.
   - Categorize operations into **safe read-only/query** vs **mutating/admin/destructive** (never run destructive deletes/admin syncs against prod).
2. **Seed OpenAPI Catalog into Dev QA Agent (bypasses live docs `403`):**
   - Call `POST https://qa-dev.asrax.in/qa/api/catalog/<service>/openapi/seed?environment=dev&from_payload_set=false`.
   - **Important:** `openapi_url` in the seed payload **must match** the registered live docs URL for that service (otherwise `load_openapi_document` discards the cache and falls back to `payload-set` v1).
   - Verify `GET /api/catalog/<service>/apis` returns the full operation count (`source: "synced-cache"`).
3. **Generate & Sync Test Data:**
   - Render from `am-specs`:
     - `python scripts/render_dataset_pack.py --service <service> --tier full --env dev`
     - `python scripts/sync_datasets_to_qa.py --service <service> --profile full --qa-url https://qa-dev.asrax.in/qa --no-make-active --sync-workflows`
   - Or generate via QA Agent MCP (`spt_generate_all_payloads` / `POST /api/payloads/generate-all`).
4. **Align `api_id`s Before Bulk SPT Runs:**
   - `apply_payload_set` matches strictly by `api_id`.
   - If `am-specs` uses underscore IDs (`get_v1_...`) while the catalog uses dot/operationId slugs (`get.v1....`), map every entry by `(METHOD, path)` to its exact catalog `api_id` and save into a new payload set version.
5. **Run the SPT Test & Watch Live in Local QA UI:**
   - Trigger via `POST https://qa-dev.asrax.in/qa/api/runs/execute` with `config_id`, `environment: "dev"`, `payload_set_version`, `api_ids` (safe list first), `wait: false`.
   - Open `http://127.0.0.1:8151/runs/<run_id>` in Chrome to watch the **4-stage live workflow pipeline** (`Queued → Running APIs → Collecting Traces → Done`).
   - Then test mutating/admin endpoints separately with dev-only guards and cleanup.
6. **Produce the Final Report:**
   - Fetch `/api/runs/{run_id}/apis` and `/api/runs/{run_id}/traces`.
   - Report a table with: `API`, `HTTP Status`, `k6 Avg ms`, `Trace ms`, `PASS/FAIL`, exact failure reason, and list of excluded ops.

---

## 7. Permanent Fix & Verify Loop (Rule for Codex)
If **any** issue occurs during testing (in the **QA Agent backend**, **QA Portal UI**, or the **target service**):
1. **Diagnose deeply (`systematic-debugging`):** inspect exact HTTP response bodies, pod logs (`kubectl --kubeconfig "C:\Users\ssd26\Downloads\kubeconfig (3).dev"`), events, and Chrome DevTools Network/Console before touching code.
2. **Fix permanently at the root cause** — never apply symptom-only workarounds. Fix both backend and UI cleanly (using `am_design_system` tokens on UI).
3. **Add targeted unit/regression tests** and run them.
4. **Build & deploy via GitHub Actions** (`qa-agent.yml` / `qa-portal-ui.yml`) + `kubectl set image` (local GHCR push is denied on this machine).
5. **Re-verify live end-to-end** (health check + pod logs + fresh SPT run + Chrome UI screenshot).
6. **Repeat until 100% verified working.** Do **not** merge any PR until the user explicitly approves.

