# GitHub pipelines (am-qa-agents monorepo)

Canonical repo: https://github.com/AM-Portfolio/am-qa-agents

| Package / path | Workflow file | Display name | Image |
|----------------|---------------|--------------|-------|
| `qa-agent/**`, `qa-portal-ui/**`, `pyproject.toml` | `qa-agent.yml` | Publish — qa-agent | `am-qa-agents` |
| manual | `deploy-qa-agent.yml` | Deploy — qa-agent | `am-qa-agents` |

## Environment promotion

`deploy-qa-agent.yml` uses the centralized `AM-Portfolio/am-pipelines` Argo
scripts, following the `am-gateways` deployment contract:

- `dev` and `preprod`: pin `am-gitops/<env>/image-tags/am-qa-agents.yaml`, then sync and wait for Healthy.
- `prod`: run the centralized `promote-to-prod.yml` pin, then sync and wait for Healthy.
- Each target is protected by its matching GitHub Environment approval.

The QA image build remains in `qa-agent.yml` because it must compile the
Flutter portal with the `am-modern-ui` design-system checkout before Docker
build; the deployment and promotion path is centralized.
| `qa-portal-ui/**` (Flutter) | `qa-portal-ui.yml` | Publish — qa-portal-ui | web artifact |

Old per-module workflows (`api-load`, `ui-evidence`, `release-gate`) were removed with the `qa-backend/` tree.
