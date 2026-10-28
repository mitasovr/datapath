# Phase 3 — Agent, metering, and billing

## Exit criterion

An authorized subscriber or trial user can run bounded, resumable extraction,
mapping, and insight tasks through approved skills and scoped MCP tools while
every billable action is accounted for exactly once and all configured limits
are enforced.

## 11. Implement hosted skill execution, MCP tools, and scoped authorization

### Expected result

When strict table detection produces no table, the hosted agent can use the skill
shipped by `datapath-extract` to write a versioned extraction DSL. The system
validates and executes that DSL separately. A versioned MCP catalog exposes only
the operations required to inspect candidate tables, propose and validate
transaction-table selection and column mappings, query the imported resource,
and return bounded aggregates for insight generation. Every skill and tool call
carries trusted tenant, actor, task, scope, and idempotency context.

### Test method

- Contract-test skill inputs and outputs, MCP discovery, JSON schemas, stable
  errors, version negotiation, and compatibility with selected MCP clients.
- Generate authorization tests from the Task 3 decision table.
- Test malformed arguments, prompt-injected identifiers, duplicate mutations,
  cancellation, deadlines, oversized results, and unavailable dependencies.
- Run strict-table, extraction-DSL, no-table, multiple-table mapping, and insight
  calls against two isolated tenant fixtures.

### Success

Authorized calls return schema-valid bounded results with provenance;
unauthorized and cross-tenant calls fail before side effects; duplicate mutation
identifiers produce one effect; deadlines and cancellation propagate to skills
and tools.

### Failure

The model can choose tenant or credential context, tool results are unbounded,
schemas drift without detection, or repeated requests duplicate an action.

## 12. Implement the agent gateway and OpenAI Agents API integration

### Expected result

The gateway authenticates a user, creates a Datapath task, selects an approved
model and policy, establishes an Agents API session, attaches only authorized
MCP tools, and streams normalized events without exposing provider credentials.

### Test method

- Unit-test request policy, model selection, metadata mapping, MCP scope creation,
  provider error normalization, and secret redaction.
- Use a provider adapter with deterministic fake responses for CI.
- Run a controlled real-API acceptance test for session creation, tool use,
  completion, and usage retrieval.
- Attempt client overrides of model, budget, tenant, tools, and provider key.

### Success

The fake-provider suite is deterministic; the live acceptance path completes;
untrusted overrides are ignored or rejected; provider secrets never reach the
client, logs, or persisted task payload.

### Failure

The mobile client can bypass policy, a session can access undeclared tools, or
provider failures leave an unaccounted active task.

## 13. Implement resumable agent tasks, streaming, cancellation, and recovery

### 13.1 Durable task state and event delivery

**Expected result:** Tasks have a persisted state machine, ordered durable events,
resume cursors, idempotent input submission, and a terminal result independent
of a mobile connection.

**Test method:** State-machine unit tests cover every legal and illegal transition.
Integration tests disconnect and reconnect clients, replay events, duplicate
inputs, and restart gateway processes at each transition.

**Success:** Reconnection resumes without missing or duplicating logical events;
duplicate input has one effect; process restart preserves task progress and
terminal state.

**Failure:** Connection loss cancels valid work, replay changes state, events are
silently lost, or an illegal transition is accepted.

### 13.2 Cancellation and recovery

**Expected result:** User cancellation and budget termination propagate to the
provider and tools. Reconciliation jobs recover tasks left uncertain by crashes,
timeouts, or missed provider notifications.

**Test method:** Inject termination during model generation, MCP calls, result
storage, and usage reconciliation. Simulate duplicated and out-of-order callbacks
and unavailable dependencies.

**Success:** Cancellation reaches a terminal state within the defined timeout,
side effects remain idempotent, reserved quota is reconciled, and recovery jobs
converge without operator database edits.

**Failure:** Cancelled work continues consuming unbounded resources, tasks remain
permanently ambiguous, or recovery double-charges or repeats actions.

## 14. Implement usage metering and the authoritative quota ledger

### Expected result

An append-only ledger records grants, reservations, provider usage, tool costs,
releases, adjustments, expiration, and their provenance. Derived balances can be
rebuilt from ledger entries and tied to provider evidence.

### Test method

- Property-test accounting invariants under randomized reserve, settle, cancel,
  retry, refund, expiry, and concurrent request sequences.
- Rebuild balances from an empty projection and compare them with live balances.
- Replay duplicate provider usage records and delayed corrections.
- Reconcile synthetic and controlled live provider invoices against ledger totals.

### Success

Balances never spend the same grant twice, duplicate events do not change totals,
rebuilds match live projections exactly, and unexplained reconciliation variance
stays below the documented threshold.

### Failure

Balances can become negative outside an explicit adjustment, retries double-count
cost, ledger history is mutable, or provider spend cannot be attributed.

## 15. Implement five-hour, weekly, per-run, and concurrency limits

### Expected result

Plan policies translate subscription entitlements into rolling five-hour and
weekly allowances, a per-run reservation ceiling, concurrency limits, model
multipliers, and an internal monetary safety ceiling.

### Test method

- Use a fake clock for boundary, daylight-saving, expiration, overlapping window,
  upgrade, downgrade, and renewal tests.
- Run concurrent authorization requests against one remaining allowance.
- Test reservation, incremental exhaustion, early completion, cancellation, and
  delayed settlement.
- Fuzz policy combinations and assert ledger invariants.

### Success

No race permits overspend or excess concurrency; windows recover at precisely
defined times; users receive consistent remaining-allowance and reset data; a
single run cannot exceed its ceiling.

### Failure

Clock boundaries grant allowance twice, concurrent requests oversubscribe the
ledger, a model bypasses its multiplier, or the displayed balance disagrees with
authorization decisions.

## 16. Integrate RevenueCat subscriptions and webhook reconciliation

### Expected result

RevenueCat entitlements map to internal plans. Signed, idempotent webhook
processing handles purchase, renewal, grace period, billing issue, cancellation,
expiration, refund, transfer, and out-of-order delivery. Periodic reconciliation
repairs missed events.

### Test method

- Contract-test verified webhook fixtures for every supported event and reject
  invalid signatures, stale payloads, and unknown products safely.
- Replay duplicates and permutations of event order.
- Use RevenueCat sandbox purchases and restore flows on iOS.
- Delete a webhook delivery in a test environment and run reconciliation.

### Success

Internal entitlement converges to RevenueCat state; duplicates produce no extra
grant; refund and expiration remove future access according to policy; missed
events are repaired without manual balance edits.

### Failure

Unsigned events change entitlement, event order corrupts state, restore purchase
fails, or subscription and quota grants cannot be traced to source transactions.

## 17. Implement the bounded free trial and global trial budget

### Expected result

Eligible users receive enough time-limited allowance to extract and map one bank
statement, import it, open the ready-made resource, and complete one AI insight
run. Per-user, per-step, and global monetary ceilings apply. Trial exhaustion
offers a hosted subscription or a transparent self-hosted runtime and MCP path.

### Test method

- Test eligibility, claim idempotency, expiration, account recreation, device
  reuse, concurrent claims, and paid conversion.
- Simulate many simultaneous claims near the global budget boundary.
- Run strict-table and `datapath-extract` DSL workflows and measure whether the
  minimum budget can produce the dashboard and included insight; verify that a
  no-table result does not consume the insight allowance.
- Conduct abuse tests using automated account and request creation.

### Success

One eligible person cannot receive duplicate grants through supported flows;
aggregate reservation never exceeds the global ceiling; exhaustion is graceful;
and the trial budget is sufficient for extraction, mapping, visualization, and
one grounded insight in the target success percentile.

### Failure

Trial spend can exceed the configured global maximum, trivial account recreation
repeats grants, legitimate users cannot reach the dashboard and included insight,
self-hosting is hidden, or trial users gain unrestricted agent access.
