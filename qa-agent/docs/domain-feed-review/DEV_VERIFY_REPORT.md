# Contabo dig Contabo dig QA verify (feed pass)

Base: `https://am-dev.asrax.in/qa`  
Date: 2026-11-09  
Script: `_feed_dig_dev.py --skip-generate-all`

## Health

- `/health` → **200** — `am-qa-agents`, store=db (`postgresql+psycopg`)

## Catalog

- `/api/catalog` → **200**, 11 services

## Datasets (active payload sets after feed)

| Service | active | api_count | token / Bearer `{{token}}` |
|---------|--------|-----------|----------------------------|
| am-market-data | 3 | 123 | yes |
| am-news | 4 | 11 | yes |
| am-parser | 4 | 29 | yes |
| am-portfolio | 3 | 65 | yes |
| am-analysis | 4 | 4 | yes |
| am-trade-management-service | 4 | 98 | yes |
| am-oms | 4 | 16 | yes |
| am-subscription | 4 | 19 | yes |

Env on each set includes `token`, `Authorization=Bearer {{token}}`, plus path/query placeholders (`symbol`, `userId`, …).

## Flows

- `/api/flows` → **35** total (**24** authored domain + builtins/identity)
- Domain examples: `FLOW_MARKET_*`, `FLOW_PORTFOLIO_*`, `FLOW_OMS_*`, `FLOW_XD_*`

## Credentials / live token

- `/api/credentials` was empty — Contabo dig Contabo dig pod missing `SPT_AUTH_USERNAME`/`SPT_AUTH_PASSWORD` (Vault path `apps/data/dev/runtime/modules/qa`).
- `/api/platform/try-token?environment=dev` → **503** until those secrets are injected.
- Mapping still uses `{{token}}`; after Vault SPT auth is fixed, Try-it / flows with `spt-login-dev` will resolve Bearer.

## Portal

Hard-refresh `https://am-dev.asrax.in/qa/ui/` (env **dev**): Datasets / Specs / Flows should show the counts above.
