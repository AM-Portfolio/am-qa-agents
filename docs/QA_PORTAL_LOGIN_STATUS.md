# QA Portal Login and User Registration Status

Updated: 2026-11-30

## What we are trying to do

The dev QA portal must use this login flow:

1. A user opens the QA portal at `https://qa-dev.asrax.in/qa/ui/`. The `am-dev.asrax.in` host serves the QA API under `/qa`; it does not serve the portal UI.
2. The user selects **Sign In with AM Central**.
3. The user signs in through the AM Apps dev login.
4. AM Apps sends a short-lived handoff back to the QA portal.
5. The QA backend validates the AM Dev identity.
6. The backend creates or finds the matching user in the Keycloak realm `am-qa-agents-dev`.
7. The backend links the user to the `am-dev` identity provider and assigns `access-qa-portal`.
8. The user returns directly to the QA portal. A second Keycloak login screen must not appear.

Every AM Dev user who successfully enters the portal should have a visible user record in the QA realm. The QA user record stores first and last portal access timestamps in `qaPortalFirstAccessAt` and `qaPortalLastAccessAt`.

Preprod and production are outside the current scope.

## Work already completed

- Changed the QA portal to start with AM Apps login instead of starting with the QA realm broker.
- Changed the return path to redeem the AM-to-QA one-time handoff through `central-session`.
- Added a server-side QA realm provisioner.
- The provisioner validates the AM Dev subject and verified email.
- It creates a QA realm user when no matching user exists.
- It links the user to the fixed `am-dev` identity-provider alias.
- It detects conflicting or stale identity links and stops instead of silently joining accounts by email.
- It verifies the `access-qa-portal` role and assigns it when missing.
- It records portal access timestamps on the QA realm user.
- Added server logging with the QA user ID, AM Dev subject, and email for successful portal access. Secret values and tokens are not logged.
- Repaired the existing QA user for `adhikarisoumya7@gmail.com`. Its old `am-dev` link pointed to a deleted AM Dev user ID; it now points to the current AM Dev identity.
- Created the dedicated dev client `am-qa-provisioner-dev` in `am-qa-agents-dev`.
- Scoped the client to the QA realm's `manage-users` permission and added the required client scope so the role appears in service tokens.
- Stored the provisioner client values in the dev Vault path `apps/data/dev/runtime/modules/qa`. The values are not stored in Git.
- Added the two Vault mappings to the dev QA deployment configuration.
- Enabled `QA_PORTAL_PROVISIONING_ENABLED=true` in the dev configuration.

## Code and verification

Branch:

`feature/qa-agent-dev-sso`

Latest pushed commit:

`8ee8af7 feat(qa): provision and audit dev portal users`

Previous login-flow commit:

`69040af fix(qa): return AM Dev login to provisioned QA portal`

Verification completed:

- 13 targeted Python authentication and provisioner tests pass.
- Dart analysis reports no issues for the changed authentication pages and service.
- GitHub code-intelligence verification passed.
- The QA image was published as `sha-8ee8af7-flutter`.

## Current dev status

The dev deployment was patched with image `sha-8ee8af7-flutter` and the provisioner environment variables. The provisioner keys are present in the synchronized Kubernetes Secret without exposing their values.

The new pod is running but its container is not Ready yet. The previous pod using `sha-d61a98d-flutter` is still Ready and serving traffic. The rollout is therefore not complete, and end-to-end login testing should wait until the new pod becomes Ready.

## Current problem

The first replacement pod tried to pull the image before the GitHub workflow finished publishing it and entered `ImagePullBackOff`. The image is now confirmed in GHCR with the expected tag and digest, but the replacement pod still needs to become Ready and the old pod needs to terminate.

The live Kubernetes patch is also a temporary dev rollout action. The normal GitOps deployment must eventually carry the same image, Vault mappings, and provisioning flag so Argo does not restore the old configuration.

## Next steps

1. Inspect the new pod's readiness probe and application logs.
2. Finish the dev rollout and confirm only the new Ready replica serves traffic.
3. Test with the repaired account and with another AM Dev account.
4. Confirm both users appear in `am-qa-agents-dev` with the `am-dev` link, `access-qa-portal`, and access timestamps.
5. Confirm the QA portal opens after AM Apps login without showing the Keycloak account-linking page.
6. Persist the dev deployment through the normal GitOps path.
7. Stop and report results before any preprod change. Preprod requires a separate explicit instruction.
