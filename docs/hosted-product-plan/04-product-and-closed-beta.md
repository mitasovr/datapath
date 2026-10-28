# Phase 4 — Product experience and closed beta

## Exit criterion

Design partners can complete the guided workflow from iOS, understand and
control agent actions, exercise privacy rights, and demonstrate repeatable value
and acceptable unit economics in a monitored production-like environment.

## 18. Implement the first guided end-to-end customer workflow

### Expected result

The bank-statement workflow guides a user through upload or iOS sharing, strict
table detection, extraction-DSL authoring when required, transaction-table
selection, agent-based column mapping, confirmation when ambiguous, PostgreSQL
import, the ready-made financial resource, one grounded AI insight, and a clear
next action. A no-table result stops safely and asks for another file.

### Test method

- Automated happy-path and failure-path end-to-end tests run against strict-table,
  extraction-DSL, multiple-table, and no-table fixtures with fake models where
  appropriate.
- A controlled live-model acceptance test validates realistic tool selection and
  result quality.
- Usability sessions observe at least five target users without operator control
  of the interface.
- Measure completion, time to first value, cost, retries, and abandonment step.

### Success

The automated flow is repeatable; normalized totals reconcile; at least four of
five usability participants reach the dashboard and included insight with no
critical assistance; the result meets the Task 1 usefulness rubric; p90 cost and
time stay within MVP targets.

### Failure

The fake and live paths materially diverge, users cannot recover from a failed
step, results are not actionable, or cost is not bounded.

## 19. Implement the iOS onboarding, task, result, approval, and usage interfaces

### 19.1 Onboarding and connection experience

**Expected result:** The iOS app supports authentication, organization context,
financial-data privacy disclosure, statement selection, upload and Share
Extension intake, extraction progress, a useful no-table result, table and column
mapping confirmation, import warnings, and guided trial entry with accessible
loading, error, cancellation, and recovery states.

**Test method:** Unit-test view models and state reducers; UI-test first launch,
sign-in, picker upload, sharing from Files and another host app, cold Share
Extension launch, unauthenticated sharing, denied file access, no-table document,
ambiguous table or column mapping, interrupted flow, and relaunch; run
accessibility audits and supported-device snapshots.

**Success:** Automated journeys pass on the supported OS/device matrix, secrets
never appear in screenshots or logs, interrupted onboarding resumes correctly,
and critical controls meet accessibility requirements.

**Failure:** Navigation loses durable state, errors strand the user, a permission
is requested without context, or sensitive values are exposed.

### 19.2 Agent task, approval, result, and usage experience

**Expected result:** Users can create, observe, background, resume, cancel, and
review tasks; inspect proposed consequential actions; approve or reject them;
and understand remaining allowance and reset timing.

**Test method:** UI automation covers event streaming, reconnection, push-driven
resume, cancellation, approval expiry, duplicate taps, result rendering, quota
exhaustion, subscription transition, and offline behavior.

**Success:** UI state matches authoritative server state after every reconnect;
actions require explicit approval where policy requires it; duplicate input has
one effect; allowance presentation agrees with quota API fixtures.

**Failure:** The UI reports completion before the server, performs an action
without required approval, duplicates a mutation, or misrepresents quota.

## 20. Implement audit logging, privacy controls, and data deletion

### Expected result

Security-relevant actions produce tenant-scoped, tamper-evident audit records
without unnecessary content. Users can export supported data, delete task
content, disconnect sources, and request organization or account deletion across
primary stores, vendors, caches, artifacts, and backups according to policy.

### Test method

- Contract-test audit coverage and redaction for authentication, authorization,
  secret, deployment, query, MCP, agent, billing, approval, and admin actions.
- Run end-to-end deletion with seeded canary data in every declared store and
  verify immediate deletion or scheduled tombstones.
- Attempt unauthorized audit access and deletion of another tenant.
- Restore a backup in isolation and verify deletion tombstones are reapplied.

### Success

Required events are reconstructable, sensitive content is absent, tenants see
only their records, deletion completes within policy, and restored data cannot
silently resurrect deleted content.

### Failure

An action lacks audit evidence, logs contain secrets or prompt bodies contrary to
policy, deletion misses a store, or backup restoration revives deleted data.

## 21. Implement observability, cost attribution, and operational alerts

### Expected result

Metrics, structured logs, and traces expose service health, tenant-safe request
correlation, agent and MCP latency, Steampipe saturation, provider errors, quota
decisions, and cost attribution without recording prohibited content. SLOs and
actionable alerts have owners and runbooks.

### Test method

- Automated telemetry contract tests verify required fields and forbidden-field
  redaction.
- Synthetic traffic and fault injection trigger latency, error, saturation,
  ledger-reconciliation, and cost-anomaly alerts.
- Compare aggregated cost telemetry with ledger and provider records.
- Conduct one alert-to-runbook exercise.

### Success

Every critical request is traceable across services; seeded secrets never appear;
alerts fire within their target detection time with enough context to act; cost
totals reconcile within the accepted variance.

### Failure

Operators need customer content to diagnose routine failures, alerts are noisy or
silent under injected faults, or costs cannot be assigned to a task and tenant.

## 22. Deploy the shared control plane and initial Steampipe worker pool

### Expected result

A reproducible production-like environment deploys the shared API, file and task
services, extraction workers, agent and quota services, MCP, Hasura, Form API,
PostgreSQL, queue, object and secret storage with backups and network policy.
Steampipe is deployed only when a validated live-source workflow requires it.

### Test method

- Build the environment from version-controlled infrastructure definitions in a
  clean account or isolated stack.
- Run smoke, tenant-isolation, upload, extraction, import, load, failover, backup,
  restore, rolling-deploy, and secret-rotation tests.
- Terminate API, extraction, agent, and database connections during active tasks.

### Success

Deployment is repeatable; health checks prevent bad activation; interrupted
tasks recover to a safe state; backups restore verified metadata and transactions;
uploaded files follow retention policy; no service is publicly reachable unless
explicitly required.

### Failure

The environment depends on undocumented manual steps, one instance loss destroys
durable state, restore is unverified, or internal databases and workers are
publicly exposed.

## 23. Run a closed beta with design partners

### Expected result

Three to five qualified design partners sign explicit beta terms, connect real
sources, attempt the target workflow repeatedly, attend scheduled feedback, and
receive support through a defined process.

### Test method

- Use a readiness checklist before admission.
- Record onboarding sessions, workflow attempts, support incidents, useful
  results, failures, security concerns, and willingness-to-pay checkpoints.
- Review evidence weekly against predeclared partner success criteria.

### Success

At least three partners reach first value, at least two repeat the workflow in a
later week without the original operator driving it, and at least one becomes a
paying customer or signs a paid pilot.

### Failure

Partners are unqualified, real data cannot be connected safely, usage occurs only
during assisted calls, or no partner accepts a paid continuation.

## 24. Measure activation, agent cost, retention, and paid conversion

### Expected result

A verified product analytics and unit-economics report calculates acquisition,
connection, first value, time to value, task success, p50/p90/p95 cost, five-hour
and weekly usage, retention, conversion, refunds, and contribution margin by
cohort without exposing customer content.

### Test method

- Test event schemas at producers and reject invalid or duplicate events.
- Recompute dashboard metrics from raw fixtures and compare with expected values.
- Reconcile task costs with the quota ledger and provider invoices.
- Manually audit a sample of funnel records against operational events.

### Success

Metric definitions from Task 2 are reproducible, duplicate events do not alter
counts, funnel totals reconcile, and unexplained cost variance remains below the
defined threshold.

### Failure

Dashboards cannot be reproduced from raw data, funnel stages are missing,
conversion cannot be tied to cohorts, or reported cost omits material spend.

## 25. Fix the largest onboarding, reliability, and cost failures

### Expected result

Beta evidence produces a ranked list of failures by customer impact, frequency,
risk, and cost. The smallest changes addressing the highest-ranked failures are
implemented and compared with a baseline.

### Test method

- Preserve a regression test or reproducible evidence case for each selected
  failure before changing behavior.
- Run automated unit, integration, end-to-end, load, or cost tests appropriate to
  the cause.
- Compare post-change beta metrics with the recorded baseline over a defined
  observation period.

### Success

Every addressed failure has a passing regression test and the target metric
improves by the declared amount without violating security, reliability, or
cost ceilings.

### Failure

Work is prioritized by anecdote without evidence, a fix lacks regression
coverage, or improvement in one metric creates an unaccepted regression in
another.
