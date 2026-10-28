# Phase 1 — Market validation and architecture

## Exit criterion

The initial customer, paid workflow, MVP boundary, security model, and hosted
architecture are supported by recorded evidence and are precise enough to guide
implementation without unresolved structural decisions.

## 1. Validate the initial customer segment and first paid workflow

### Expected result

A falsifiable hypothesis names one customer segment, its bank-statement analysis
problem, supported input formats, useful output, current alternative, and
expected willingness to pay for continued analysis. At least 15 qualified
interviews and three concierge workflow trials provide structured evidence for
or against it.

### Test method

- Audit interview notes for problem frequency, severity, current process,
  decision authority, and budget.
- Run statement extraction, column mapping, the ready-made financial resource,
  and the proposed insight analysis on real or securely sanitized statements
  for at least three prospects.
- Record inputs, manual steps, elapsed time, compute cost, result, customer
  response, and a concrete paid offer.

### Success

At least five qualified prospects independently report the problem as useful,
at least three test the workflow with representative data, at least two say the
result reveals or accelerates a real decision, and at least one accepts a
specific paid continuation offer after the included insight.

### Failure

The result requires explaining the solution before customers recognize the
problem, no prospect will test real data, results are not actionable, or nobody
accepts a priced next step. Failure rejects or revises the hypothesis; it does
not justify implementing a broader product.

## 2. Define hosted product scope and success metrics

### Expected result

An approved MVP specification defines the first integrations, guided workflow,
mobile journey, agent capabilities, billing, trial, operational support, explicit
non-goals, and a metric dictionary for acquisition, activation, first value,
retention, conversion, reliability, latency, and unit economics.

### Test method

- Trace every MVP capability to evidence from Task 1.
- Walk the complete user journey and identify an owner for every step.
- Calculate every metric from a synthetic event fixture using automated analytics
  query tests where possible.
- Review scope for speculative integrations or omitted dependencies.

### Success

Every in-scope item supports the validated workflow; deferred items do not block
the first paid result. Every metric has an event source, formula, denominator,
owner, review cadence, and initial target, and fixture calculations match the
expected results.

### Failure

The scope serves unrelated workflows, omits a required journey step, depends on
undefined capabilities, or contains metrics that cannot be reproduced from
available events.

## 3. Define the multi-tenant security and privacy model

### 3.1 Threat and authorization model

**Expected result:** A threat model and machine-testable authorization decision
table cover identities, organizations, resources, queries, MCP tools, agents,
Steampipe, secrets, logs, backups, administrators, and vendors.

**Test method:** Review cross-tenant access, credential theft, prompt injection,
excessive agency, revoked users, data retention, and insider access. Convert each
authorization invariant into positive and negative examples for later automated
tests.

**Success:** Every high-risk path has an enforcement point, control, owner, and
verification method. Every protected operation has an explicit allow and deny
case.

**Failure:** Any operation relies only on UI hiding, naming conventions, or
model-generated identifiers, or a high-risk path has no enforceable control.

### 3.2 Data handling model

**Expected result:** A data-flow and retention specification states what Datapath,
OpenAI, infrastructure providers, local runtimes, and administrators can see,
store, and delete.

**Test method:** Trace prompts, MCP results, credentials, artifacts, telemetry,
billing records, backups, and deletion requests through every component.

**Success:** Every data class has a purpose, processor, encryption rule,
retention period, deletion mechanism, access policy, and user-facing disclosure.

**Failure:** Data ownership is unclear, deletion cannot cover all durable copies,
content is unnecessarily required in logs or billing, or marketing claims exceed
technical behavior.

## 4. Define the hosted system architecture and service boundaries

### 4.1 Architecture and decisions

**Expected result:** Diagrams, service contracts, and architecture decision
records cover the mobile client, API, identity, agent gateway, MCP server, quota
gateway, query router, Hasura, Form API, PostgreSQL, Steampipe pool, queue,
secrets, object storage, deployment platform, and initial non-use of Kubernetes.

**Test method:** Walk create-run, resume-run, query, subscription-change,
dependency-failure, recovery, and deletion sequences. Review each decision for
alternatives, consequences, reversal cost, and reconsideration trigger.

**Success:** Every state transition has one authoritative owner; durable state,
trust boundaries, synchronous calls, asynchronous messages, retries, and
idempotency requirements are explicit.

**Failure:** Two services own the same state, critical state exists only in
memory, a security boundary can be bypassed, or Phase 2 requires an undocumented
structural choice.

### 4.2 Thin architecture prototype

**Expected result:** A disposable vertical slice authenticates one tenant, routes
one allowed query through the intended boundaries, and returns a result.

The implementation scope and ordered work are defined in
[Thin vertical slice](./06-thin-vertical-slice.md).

**Test method:** Run an automated smoke test, a negative cross-tenant request,
and a dependency-failure injection.

**Success:** The valid request succeeds, the cross-tenant request is denied
without leakage, and the injected failure is bounded, observable, and retryable
according to the design.

**Failure:** The prototype bypasses a planned boundary, exposes another tenant,
or requires manual state repair after the injected failure.
