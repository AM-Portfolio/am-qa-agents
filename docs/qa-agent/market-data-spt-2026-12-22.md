# Market Data SPT report — 2026-12-22

- Run: `d7566958-c14c-4a98-b237-6e2d424130fd`
- Config: `am-market-data-dev-k6-developer` (`65d397d9-7843-4b28-b0a4-ac31b629a717`)
- Environment / payload set: `dev` / version `3` (57 safe catalog IDs)
- Result: **14/57 passed; 43 failed**
- Runner stayed live through execution; QA and market-data pods were both 1/1 Running with zero restarts at inspection.

## HTTP summary

| Status | Count | Mean latency (ms) | Interpretation |
|---:|---:|---:|---|
| 200 | 14 | 2350.1 | HTTP success; SPT check passed |
| 400 | 8 | 404.9 | Bad request; request parameter/payload mismatch (sample trace: required query parameter symbol missing) |
| 403 | 16 | 511.1 | Forbidden at edge; empty body, Cloudflare Server header in sampled trace |
| 404 | 1 | 1703 | Not found; supplied IPO id did not resolve |
| 500 | 18 | 2558.9 | Service error; sampled fundamentals trace wraps “Unable to resolve symbol to ISIN” as INTERNAL_ERROR |

## Per API

| API | HTTP | Avg ms | Check |
|---|---:|---:|---|
| `GET /api/v1/stocks/{symbol}/balance-sheet` (`getbalancesheet`) | 403 | 1184 | FAIL |
| `GET /api/v1/stocks/{symbol}/board-of-directors` (`get.api.v1.stocks.symbol.board.of.directors`) | 403 | 810 | FAIL |
| `GET /api/v1/stocks/{symbol}/cash-flow` (`get.api.v1.stocks.symbol.cash.flow`) | 403 | 387 | FAIL |
| `GET /api/v1/stocks/{symbol}/factsheet-dividend` (`get.api.v1.stocks.symbol.factsheet.dividend`) | 403 | 430 | FAIL |
| `GET /api/v1/stocks/{symbol}/profit-and-loss` (`get.api.v1.stocks.symbol.profit.and.loss`) | 403 | 393 | FAIL |
| `GET /api/v1/stocks/{symbol}/quaterly-financials` (`get.api.v1.stocks.symbol.quaterly.financials`) | 403 | 426 | FAIL |
| `GET /health/check/all` (`checkallendpoints`) | 403 | 404 | FAIL |
| `GET /health/check/{endpointId}` (`checkendpoint`) | 403 | 414 | FAIL |
| `GET /health/status` (`getoverallstatus`) | 403 | 818 | FAIL |
| `GET /health/{endpointId}` (`gethealthstatus`) | 403 | 418 | FAIL |
| `GET /tradebrain/api-responses` (`getallapiresponses`) | 403 | 411 | FAIL |
| `GET /tradebrain/endpoints` (`getallendpoints`) | 403 | 427 | FAIL |
| `GET /tradebrain/endpoints/{endpointId}` (`getendpoint`) | 403 | 416 | FAIL |
| `GET /tradebrain/health` (`checkendpointshealth`) | 403 | 397 | FAIL |
| `GET /tradebrain/indices` (`getallindices`) | 403 | 446 | FAIL |
| `GET /tradebrain/stock/{symbol}` (`getstockdetails`) | 403 | 396 | FAIL |
| `GET /v1/brokerage/breakeven` (`calculatebreakeven`) | 400 | 424 | FAIL |
| `GET /v1/fundamentals/{symbol}` (`get.v1.fundamentals.symbol`) | 500 | 4390 | FAIL |
| `GET /v1/fundamentals/{symbol}/analytics` (`get.v1.fundamentals.symbol.analytics`) | 500 | 2852 | FAIL |
| `GET /v1/fundamentals/{symbol}/corporate-actions` (`get.v1.fundamentals.symbol.corporate.actions`) | 500 | 5930 | FAIL |
| `GET /v1/fundamentals/{symbol}/financials` (`get.v1.fundamentals.symbol.financials`) | 500 | 3939 | FAIL |
| `GET /v1/fundamentals/{symbol}/peers` (`get.v1.fundamentals.symbol.peers`) | 500 | 4935 | FAIL |
| `GET /v1/fundamentals/{symbol}/profile` (`get.v1.fundamentals.symbol.profile`) | 500 | 3422 | FAIL |
| `GET /v1/fundamentals/{symbol}/ratios` (`get.v1.fundamentals.symbol.ratios`) | 500 | 6202 | FAIL |
| `GET /v1/fundamentals/{symbol}/shareholding` (`get.v1.fundamentals.symbol.shareholding`) | 500 | 5091 | FAIL |
| `GET /v1/indices/available` (`getavailableindices`) | 200 | 403 | PASS |
| `POST /v1/indices/batch` (`post.v1.indices.batch`) | 500 | 401 | FAIL |
| `GET /v1/indices/global/available` (`getavailableglobalindices`) | 200 | 1306 | PASS |
| `Search Instruments` (`searchinstruments`) | 500 | 395 | FAIL |
| `GET /v1/ipo` (`get.v1.ipo`) | 500 | 4406 | FAIL |
| `GET /v1/ipo/{symbol}` (`bysymbol`) | 200 | 2698 | PASS |
| `GET /v1/ipo/{symbol}/{openDate}` (`detail`) | 400 | 409 | FAIL |
| `GET /v1/ipo/{symbol}/{openDate}/subscription` (`subscription`) | 400 | 408 | FAIL |
| `GET /v1/market-calendar/holidays` (`holidays`) | 200 | 404 | PASS |
| `GET /v1/market-calendar/holidays/{date}` (`holiday`) | 400 | 391 | FAIL |
| `GET /v1/market-calendar/status` (`status`) | 200 | 555 | PASS |
| `GET /v1/market-calendar/timings` (`timings`) | 400 | 405 | FAIL |
| `POST /v1/market-data/historical-data` (`gethistoricaldata`) | 500 | 403 | FAIL |
| `GET /v1/market-data/ipo` (`get.v1.market.data.ipo`) | 200 | 1381 | PASS |
| `GET /v1/market-data/ipo/counts` (`get.v1.market.data.ipo.counts`) | 200 | 6598 | PASS |
| `GET /v1/market-data/ipo/{id}` (`get.v1.market.data.ipo.id`) | 404 | 1703 | FAIL |
| `GET /v1/market-data/live-ltp` (`getliveltp`) | 200 | 13419 | PASS |
| `GET /v1/market-data/live-prices` (`getliveprices`) | 200 | 396 | PASS |
| `GET /v1/market-data/mutual-fund/{schemeCode}` (`getmutualfunddetails`) | 500 | 398 | FAIL |
| `GET /v1/market-data/mutual-fund/{schemeCode}/history` (`getmutualfundnavhistory`) | 400 | 404 | FAIL |
| `POST /v1/market-data/ohlc` (`post.v1.market.data.ohlc`) | 500 | 399 | FAIL |
| `GET /v1/market-data/option-chain` (`getoptionchain`) | 400 | 395 | FAIL |
| `GET /v1/market-data/quotes` (`getquotes`) | 400 | 403 | FAIL |
| `POST /v1/market-data/quotes` (`post.v1.market.data.quotes`) | 500 | 397 | FAIL |
| `GET /v1/market-data/symbols/{exchange}` (`getsymbolsforexchange`) | 200 | 400 | PASS |
| `Get index option open interest` (`getchangeoi`) | 500 | 1648 | FAIL |
| `Get FII flows` (`getdii`) | 200 | 530 | PASS |
| `GET /v1/market-info/fii` (`getfii`) | 200 | 540 | PASS |
| `Get change in index option open interest` (`getflowsoverview`) | 200 | 962 | PASS |
| `Get DII cash-market flows` (`getoi`) | 500 | 454 | FAIL |
| `GET /v1/securities/search` (`search`) | 200 | 3309 | PASS |
| `POST /v1/securities/search` (`searchadvanced`) | 500 | 398 | FAIL |

## Findings

- The run is complete with no pending operations. It observed 14 HTTP 200 checks and 43 failed checks.
- The 16 HTTP 403 responses had empty response bodies in the sampled trace; this points to an edge/access-policy response, and does not identify the policy rule.
- HTTP 400 responses are consistent with incomplete generated inputs. One captured trace for `calculatebreakeven` explicitly says the required `symbol` query parameter is missing.
- At least one HTTP 500 is a payload/data issue surfaced poorly by the service: the captured fundamentals analytics response contains `404 NOT_FOUND "Unable to resolve symbol to ISIN"` inside an `INTERNAL_ERROR` envelope. Other 500 bodies were not all inspected, so they are not assumed to share this cause.
- The single 404 was `/v1/market-data/ipo/{id}`; generated ID did not resolve.
- No API was excluded from this 57-operation run. The remaining 47 catalog operations were not run.
- Trace API returned 46 entries for 57 operations. The per-API table comes from the complete 57-row run API result; response-body examples above are from individually inspected traces.

## Corrected v2 retest

- Payload set v2 was remapped to the current catalog's 57 safe operation IDs. Requests were populated from the Market Data dev environment examples and actual response-derived values where available. Structured POST bodies were stored as JSON strings for this retest because the deployed runner serialized Python objects using `str()`; this was verified with a successful `POST /v1/indices/batch` smoke run.
- Final v2 run: `d8cc05d2-1d48-41f5-a905-cba0bcf17983`; **36/57 passed, 21 failed**. This is a substantial improvement from the initial v3 run, but it does not establish that every Market Data operation passes.
- Remaining failures were not all generator defects. Six `/api/v1/stocks/{symbol}/...` routes are stale catalog entries: their controller annotations are commented out in the owning source. The 10 health/TradeBrain 403s are real routes but blocked by the dev edge/access policy. Three 500s are live service behavior/data support issues; two IPO lookups are valid routes whose generated identifiers do not exist in their respective dev data stores. The breakeven query was corrected with all required fields before this last run.
- The 57-operation run had real HTTP requests for catalog operations, but several catalog paths themselves do not map to implemented routes. Catalog membership alone is not proof that a route exists. Route validation against source OpenAPI/controller definitions is now a required generator/preflight gap to close.

## Generator root cause and code fix

- The catalog resolver converted request bodies to Python string representations, did not apply `path_params`, and stringified query values. The batch generator defaulted to preferring stored requests, so stale payloads could bypass current schema generation. Callers also could not pass service variables or pin an explicit payload-set version.
- Updated the resolver to recursively substitute templates while preserving JSON types, materialize path parameters, and set JSON Content-Type for body requests. Batch generation now defaults to fresh schema-derived requests, accepts variables and an explicit payload-set version, and rejects unresolved path templates before making a request. A pinned historical version is read without writing generated output into the active version.
- This fixes generic request-shape issues across services, but “perfect data for any service” still depends on service-specific environment examples, auth, reference data and API availability. The generator now accepts variables, but automated ingestion of each service's dev environment dataset and route-existence checks across every service remain follow-up work. Do not count a 2xx alone as semantic data correctness.
- Validation: `python -m pytest specs/tests/test_generate_all_payloads.py -q` — 6 passed; `python -m compileall -q specs` — passed.

## Deployment and final supported-route check

- Commit `b1adbfa` was pushed. GitHub publish run `51056243408` passed its QA tests, secret scan, IaC scan, vulnerability scan, and published image tag `51056243408`.
- Dev rollout did not complete. The central deploy workflow dispatched `am-gitops` run `51057153724`; GitHub did not start its `set-tag` job because account billing/spending-limit enforcement blocked Actions. The deploy workflow then timed out after 300 seconds waiting for `dev/image-tags/am-qa-agents.yaml` to change. The tag stayed at `50244521947`; the new image is not live. Do not run tests as if the new generator were deployed.
- The current QA service accepted one read-only v2 run `50ceabff-26b9-4d44-8038-2f4f6e4c5838` for 45 IDs that matched the live catalog, after excluding 6 source-confirmed absent stock routes and non-GET/mutating operations. It completed with **30/45 passed**.
- The 15 failures were 10 HTTP 403s on implemented health/TradeBrain routes (Cloudflare edge response), 3 HTTP 500s, and 2 HTTP 404s. Captured 500 bodies: `/v1/ipo` reports a Mongo converter error (`Double` to `Instant`); mutual-fund details and NAV history explicitly report “not yet supported.” `/v1/ipo/SDE` returned an empty data list, so the detail/subscription 404s have no matching dev record. These failures need access-policy, service implementation/data, or environment changes; they cannot be corrected by regenerating request payloads.
- Two earlier attempts were stopped before unintended or excessive work. The first started only three health GETs before cancellation; no mutation was selected in the final 45-route run. The second was stopped after noticing its iteration count would repeat the suite 47 times. The final test used one iteration.
- After the GitHub/GitOps runner billing block, the published image was deployed directly with `C:\Users\ssd26\Downloads\kubeconfig (3).dev` to the existing `am-qa-agents-dev` Deployment in namespace `am-agents-dev` (the active service, not a duplicate in `am-apps-dev`). Kubernetes reports 1/1 ready on `ghcr.io/am-portfolio/am-qa-agents/am-qa-agents:51056243408`; `/qa/health` and `/qa/unified/health` return HTTP 200, and the public OpenAPI schema includes `payload_set_version` and `variables` on `PayloadGenerateAllRequest`.
- Post-deployment run `c2b57ecd-f160-484a-b737-e17d1cda1e2e` repeated the one-iteration 45-GET v2 test through `qa-dev.asrax.in`: **30 passed, 15 failed**, with the same 10×403, 3×500, and 2×404 causes above. Thus the generator image is deployed and validated, while the endpoint pack is not fully green due to non-payload blockers.
