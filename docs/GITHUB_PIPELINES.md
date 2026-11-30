# GitHub pipelines (am-qa-agents monorepo)

Canonical repo: https://github.com/AM-Portfolio/am-qa-agents

| Package / path | Workflow file | Display name | Image |
|----------------|---------------|--------------|-------|
| `qa-agent/**`, `qa-portal-ui/**`, `pyproject.toml` | `qa-agent.yml` | QA Agents Publish (central) | `am-qa-agents` |
| `qa-portal-ui/**` | `qa-portal-ui.yml` | QA Portal UI validation | web artifact |
| manual | `deploy-qa-agent.yml` | Deploy — qa-agent | `am-qa-agents` |

## Central release graph

`qa-agent.yml` follows the API Gateway pipeline through the reusable
`AM-Portfolio/am-pipelines` workflow:

1. Security scans.
2. Checkout `am-modern-ui`, generate design-system sources, and build the Flutter portal.
3. Build and push the QA Agents image to GHCR.
4. Vulnerability scan.
5. GitHub Environment approvals and Contabo Argo promotion for dev, preprod, and prod.

The separate `qa-portal-ui.yml` workflow only validates the portal and uploads
a web artifact; it does not publish a second image or deploy anything.

## Manual environment promotion

`deploy-qa-agent.yml` uses the centralized `AM-Portfolio/am-pipelines` Argo
scripts, following the `am-gateways` deployment contract:

- `dev` and `preprod`: pin `am-gitops/<env>/image-tags/am-qa-agents.yaml`, then sync and wait for Healthy.
- `prod`: run the centralized `promote-to-prod.yml` pin, then sync and wait for Healthy.
- Each target is protected by its matching GitHub Environment approval.

The QA workflow temporarily references the portal-capable central pipeline
branch while its central-pipeline PR is reviewed. Switch it to `@main` after
that PR merges.

Old per-module workflows (`api-load`, `ui-evidence`, `release-gate`) were removed with the `qa-backend/` tree.
