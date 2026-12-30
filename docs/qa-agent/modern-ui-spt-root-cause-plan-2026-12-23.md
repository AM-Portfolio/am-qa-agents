# Modern UI 16-Service SPT Failure Investigation and Recovery Plan

Date: 2026-12-23
Environment: QA Agent Dev (`https://qa-dev.asrax.in/qa`)
Local UI: `http://127.0.0.1:8151/runs`

## Goal

Audit every API result from the 16 service runs, separate invalid endpoint/test setup failures from real service failures, repair QA-side catalog/payload/auth issues, rerun verified endpoints, and fail any endpoint whose observed request duration is greater than 3000 ms.

## Baseline evidence

The current suite has one persisted run per each of the 16 Modern UI API-backed services. QA Dev accepts at most three concurrent runs, so run creation must be throttled and completion polled before the next batch. Initial results already show multiple classes: HTTP 403 responses (auth/permission or missing token), HTTP 400 responses (often placeholder/invalid path parameters or request values), and service responses over 3000 ms. OMS passed 10/10 in the initial run. All endpoint-level classifications remain subject to trace and live OpenAPI verification below.

The current k6 generator checks HTTP status only. Source inspection of `qa-agent/specs/load/script_generator.py` and debug trace evaluation in `qa-agent/specs/persistence/trace_store.py` found no 3000 ms pass/fail rule, so slow endpoints can currently pass based on status alone. This is a confirmed QA-side gap.

Payload-set identifiers also do not consistently join to live catalog operation IDs (e.g. user-platform and trade-management), so imported dataset presence alone is not proof that a live endpoint has a usable payload. The suite must validate the ID/path/method join explicitly.

## Plan and execution

1. **Freeze baseline and gather evidence.** For all 16 run IDs, export run summary, failed API rows, per-call traces, request/response status, duration, and runner errors. Redact auth material and personal data from the audit artifact.
2. **Classify each API.** Compare method/path/API ID with the current Dev OpenAPI snapshot and service Postman collection. Label each as valid and testable, invalid/stale catalog entry, path/query payload mismatch, auth/token failure, real service 4xx/5xx, timeout, or latency breach. Exclude only confirmed nonexistent or non-Modern-UI routes, preserving the evidence and reason.
3. **Repair test setup.** Align catalog IDs/paths with live service OpenAPI; generate schema-valid path/query/body data from actual schemas and dataset records; resolve required Dev auth references using configured QA credentials (never put token values in reports); ensure the runner sends method, headers, query, and body exactly once and captures the final resolved URL.
4. **Enforce latency.** Add a shared 3000 ms threshold to k6 checks and debug trace pass evaluation. Status success with duration >3000 ms must fail with an explicit latency reason. Keep transport errors and 4xx/5xx separately classified.
5. **Rerun safely.** Run only validated endpoints at 1 VU/1 iteration. Respect the three-run Dev concurrency cap, poll each batch to terminal state, then start the next batch. Do not replay write APIs unless the operation is explicitly safe/idempotent and has a generated valid payload.
6. **Verify and report.** Reconcile every catalogued API against a run outcome. Produce per-service findings and one aggregate report with endpoint, method, API ID, HTTP status, latency, failure category, evidence, and QA fix/service owner. Stop only when all valid endpoints are exercised; service-owned failures remain clearly failed.

## Current execution state

- 16 service run records exist and are visible through the QA Runs list.
- Detailed trace audit is in progress; initial evidence confirms the latency-rule gap and both auth and invalid-parameter categories.
- Next actions: finish per-service trace classification, implement the 3000 ms rule, correct test-only endpoint/payload/auth defects, then rerun with concurrency control.

## Acceptance criteria

- All tested method/path pairs exist in the matching service's live Dev OpenAPI/Postman contract.
- Every valid endpoint is represented in a terminal run result.
- QA setup failures (wrong route, unresolved placeholders, wrong auth, malformed request) are fixed and rerun.
- API HTTP failures remain visible as service failures when request, route, and auth are valid.
- Any measured request duration >3000 ms fails and is labeled as a latency breach.
- Per-service and aggregate QA reports are viewable/downloadable from the UI without exposing credentials.
