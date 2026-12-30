# Modern UI 16-Service SPT Failure Audit

Date: 2026-12-23
Environment: QA Dev

## Run-level results

These are the initial 16 service runs. Detail rows include only API methods selected by the current one-click suite (GET). They are not a full POST/PUT/PATCH/DELETE coverage claim.

| Service | Run ID | Results | Root-cause classification |
|---|---|---:|---|
| Identity | `faff434b-6c2c-4789-9602-a84ceda8ad3f` | 8 pass / 10 fail | Valid OIDC discovery routes pass. OAuth authorize/callback need flow state/query values; consent/device IDs are stateful fixtures. BFF 401 and admin 403 indicate auth/role setup. `/oauth/authorize` was 3719 ms. |
| User Platform | `db026869-d1db-47cb-b266-6e778e255c08` | 0 / 6 | All 404. OpenAPI paths repeat `/v1/user-platform` while target base also contains that prefix; `/health`, `/ready` also 404 at the current ingress. Catalog/base path composition is a QA issue; verify health route exposure. |
| Portfolio | `1e1625c3-c1a5-4c85-b858-85197a01be30` | 15 / 32 | 400/404 mostly from literal `{portfolioId}` and missing portfolio/CAS/NPS fixtures. `getfamilymember` was 3467 ms. Those ID-specific routes were not proven nonexistent. |
| Market Data | `2696e710-d41a-4d4d-a38c-a2a9cd74247a` | 8 / 40 | Several real-looking routes returned 403 with empty body and redacted Authorization; auth/permission or gateway policy needs verification. Traces show literal `{symbol}` in final URL because runner ignored resolved paths. Fundamentals and IPO responses included 500 at 3278–8011 ms; invalid IPO/date and brokerage inputs returned 400. |
| Trade Management | `cb57f479-0428-4e94-9495-8d0625d5d435` | 40 / 61 | Many 400/404 from absent filter, journal, portfolio, trade and replay IDs/query data. Trace for notebook item sent literal `{itemId}` and got 500 at 4540 ms. Some 500s with non-placeholder routes need service logs after payload correction. |
| OMS | `f4ababcd-aec8-40f5-97ac-30f303b01901` | 10 / 10 | All initial APIs passed. Recheck with 3000 ms enforcement. |
| Analysis | `c5cb0572-f841-4a05-bbea-1a6f7d77d6cf` | 4 / 9 | Parameterized top-movers/performance/allocation calls got 400 with generated path params not applied. Latencies include 4827 ms and dashboard calls around 10–18 s; one performance call timed out at 59996 ms. Both payload and service latency issues. |
| News | `0fa4a1fd-459a-4ef6-8e83-9024726e97b3` | 3 / 6 | `/v1/current-affairs` returned 500 at 3682 ms (service-side plus latency breach). Admin feed/raw returned 403 under the current auth context. Health/ready/holdings passed. |
| Subscription | `26e5b344-0cb4-49fa-bd68-f2acf68415bc` | 0 / 7 | All 404. Trace proves duplicate `/subscriptions` prefix: target base is `/subscriptions` and OpenAPI paths already start `/subscriptions`. QA catalog path composition bug. |
| Document Processor | `772ccf25-aed2-4812-beae-c89567542700` | 1 / 5 | `/v1/documents/types` passed. Sync query/body was invalid; batch status/stream used a batch ID with no created batch; processing status lacked valid state. Keep stateful calls fixture-gated. |
| Email Extractor | `539d77de-f2bf-428c-b7ab-08ca68af25f9` | 0 / 6 | All six registered routes returned 503 in 284–633 ms, consistent with service/dependency unavailable, not test latency. |
| Cloudinary Manager | `90488134-7d82-429b-8c5f-56c1b005a971` | 0 / 2 | Trace proves duplicate `/v1/cloudinary` prefix; resource detail also used a wildcard/nonexistent public ID. One call took 39165 ms. |
| Logging | `a7d72281-4d97-4c2a-a688-e3a8998f6cf5` | 0 APIs executed | Runner failed before API execution: Identity login returned 500. This is shared QA auth/bootstrap or Dev Identity, not a Logging endpoint result. |
| Financial Agent | `2044a556-50ca-475a-96cf-22b7e5890be1` | 0 APIs executed | Same Identity login 500 before endpoint execution; no service API can be called from this run. |
| Parser | `d34c5687-bf77-411c-9538-bbbc388b0a94` | 17 / 26 | 404s on job, file, ETF/fund and portfolio IDs without existing fixtures. Several calls took 4.2–5.2 s. Run after path/data fixes to separate service latency from fake IDs. |
| API Gateway | `6048b22a-8b4a-4008-90e9-f741c5467bce` | 1 / 8 | Health check returned 503 at 5965 ms. Root and proxy routes returned 404 with placeholder service/path values; valid target route values are required. |

## Confirmed QA-side defects

1. `script_generator.py` built requests from `api.path` and ignored `api.resolved_path`; valid path parameters were sent literally (`{symbol}`, `{portfolioId}`, `{itemId}`). Debug trace capture had the same issue.
2. The Modern UI one-click flow built and saved schema payloads but did not send the active `payload_set_version` to `/api/runs/execute`, so the run could execute without the just-generated values.
3. Subscription, Cloudinary and User Platform OpenAPI paths duplicate the ingress prefix already present in the target base URL. The same route prefix is being joined twice.
4. k6 status checks and debug trace checks had no 3000 ms latency rule. A 2xx call over the user threshold could be marked passed.
5. The QA backend allows at most three concurrent runs. Bulk launch attempts can be rejected with HTTP 429; suite orchestration needs a throttle and terminal-status polling.

## Test-side fixes made locally

- k6 and debug trace evaluation now fail durations above 3000 ms; k6 request timeout is 3 seconds.
- k6 and debug trace requests now prefer the resolved path.
- Catalog path resolution removes a duplicated leading target-base prefix only when the OpenAPI path starts with that exact prefix.
- Modern UI SPT now reads the active payload-set version and includes it in each run request.
- Focused validation: `test_latency_threshold.py`, `test_generate_all_payloads.py`, and `test_apis_for_config_aliases.py`: 16 passed.
- Flutter targeted analysis for the changed execute files: no issues.

## Remaining actions

- Publish/deploy these fixes to QA Dev before a meaningful rerun; local changes do not affect the running Dev agent.
- Rerun valid schema-backed endpoints in batches of at most three, with concrete path/query/body values from active sets and auth secrets resolved only from QA configuration.
- Reclassify remaining service 4xx/5xx after the runner defects are fixed; obtain service logs for persistent 500/503 and auth 401/403.
- Exclude an API only if current service OpenAPI/Postman contract proves it is stale, non-routable, mock-only, or unsafe without a setup/cleanup flow. Stateful endpoints require real seeded IDs/flow setup.
- Export updated per-service and aggregate reports from the run UI, including >3000 ms as a fail reason.
