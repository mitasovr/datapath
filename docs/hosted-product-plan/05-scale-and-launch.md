# Phase 5 — Scale and public launch

## Exit criterion

The product can grow within explicit capacity, cost, security, support, and
acquisition limits. Public availability proceeds only if measured readiness
criteria pass; Kubernetes is adopted only from demonstrated need.

## 26. Add shared live-source deployment and automated capacity management

### Expected result

After customer evidence requires live external sources, the platform produces
immutable resource bundles, deploys them remotely, provisions tenant-scoped
connections in a shared Steampipe pool, routes authorized queries, creates or
registers capacity, drains unhealthy shards, and prevents placement beyond CPU,
memory, connection, plugin, regional, and risk thresholds.

### Test method

- Reproducibility and tamper tests verify immutable bundles and remote rollback.
- Query-router security tests attempt cross-tenant schemas and unsafe SQL.
- Run scheduler unit and property tests for placement invariants, retries,
  conflicting events, capacity reservations, dedicated tenants, and drain state.
- Simulate scale-out, scale-in, shard loss, regional constraints, partial
  provisioning, and mass reconnect with a deterministic fake infrastructure API.
- Run production-like load and chaos tests against multiple real shards.

### Success

Identical source produces the same bundle identity; failed deployment rolls back;
queries cannot cross tenants; no tenant is simultaneously active on conflicting
placements; new demand gains capacity before the defined saturation threshold;
draining causes no unauthorized or lost routing.

### Failure

Bundles activate partially, the query boundary is bypassed, the scheduler
overcommits capacity, drops assignments, routes to unhealthy shards, or requires
routine manual database corrections.

## 27. Add integrations only when required by validated workflows

### Expected result

Each new integration has recorded customer demand, a named workflow, owner,
security review, credential model, supported operations, cost and rate-limit
profile, operational runbook, and deprecation policy.

### Test method

- Apply an integration admission checklist requiring multiple qualified requests
  or a signed commercial need.
- Run contract tests against recorded fixtures and provider sandbox accounts.
- Test credential expiry and rotation, pagination, rate limiting, schema drift,
  retry, deduplication, least privilege, and tenant isolation.
- Run the associated workflow end to end before release.

### Success

The demand threshold is met; supported operations pass deterministic contract and
live acceptance tests; provider failures are bounded; the workflow reaches its
declared result within cost and latency limits.

### Failure

The integration exists only for catalog breadth, requires excessive permissions,
cannot handle provider limits safely, or has no validated workflow and customer.

## 28. Prepare App Store release, support, billing, privacy, and incident processes

### 28.1 App Store and billing readiness

**Expected result:** Production metadata, screenshots, subscriptions, entitlement
mapping, restore purchase, account deletion, reviewer instructions, legal terms,
and privacy disclosures are complete and consistent with product behavior.

**Test method:** Run StoreKit and RevenueCat sandbox purchase, renewal, billing
issue, cancellation, refund, restore, family/account edge cases where applicable,
and clean-device onboarding. Perform a policy checklist review against the exact
submitted build.

**Success:** Every supported billing transition converges correctly, disclosures
match observed data flows, reviewer credentials and instructions work, and no
placeholder or debug environment remains.

**Failure:** Entitlement differs between Apple, RevenueCat, and Datapath; restore
or deletion fails; subscription terms are unclear; or the submitted build uses
undisclosed collection or behavior.

### 28.2 Support and incident readiness

**Expected result:** Support intake, severity classification, response targets,
on-call ownership, status communication, security escalation, rollback, provider
outage, data incident, billing dispute, and post-incident processes are documented.

**Test method:** Conduct tabletop exercises for cross-tenant exposure, OpenAI
outage, Steampipe saturation, database restore, incorrect quota charges, leaked
credential, and failed mobile release rollback.

**Success:** Participants detect, classify, contain, communicate, recover, and
record each scenario within declared targets; missing access or tooling becomes
tracked release-blocking work.

**Failure:** Incident ownership is ambiguous, recovery requires undocumented
credentials, customers cannot be notified appropriately, or data impact cannot
be determined.

## 29. Launch the public beta with a controlled acquisition budget

### Expected result

A staged public beta admits users through explicit daily, trial-cost, support,
and infrastructure budgets. Acquisition experiments use integration-specific
messages and are attributable to activation, paid conversion, retention, and
contribution margin.

### Test method

- Dry-run admission caps, waitlist behavior, kill switches, trial global budget,
  rollback, and status communication.
- Release to progressively larger cohorts and compare observed metrics with
  launch thresholds after each stage.
- Verify campaign attribution using synthetic conversions before spending.
- Reconcile acquisition and trial spend with finance records.

### Success

No configured budget is exceeded; the service stays within SLO and support
capacity; first-value, retention, conversion, and unit-economics thresholds pass;
and the next cohort is opened only from recorded evidence.

### Failure

Admission cannot be stopped, unattributed spend occurs, support or infrastructure
capacity is exceeded, or growth continues despite missing activation, retention,
or acceptable contribution margin.

## 30. Evaluate Kubernetes only after worker-pool scale creates operational need

### Expected result

A written decision compares the current scheduler and deployment platform with
Kubernetes using measured shard count, deployment frequency, recovery effort,
autoscaling latency, regional requirements, reliability, staffing, and total
cost. The outcome may explicitly be to retain the current platform.

### Test method

- Collect at least one representative operating period of production metrics and
  incident effort.
- Define migration acceptance criteria and run a time-boxed proof of concept only
  if thresholds indicate a likely benefit.
- Replay representative provisioning, rolling update, drain, secret rotation,
  autoscaling, and node-failure scenarios on both approaches.
- Compare infrastructure cost and engineering/operational time.

### Success

The decision is based on measured thresholds and total cost. If Kubernetes is
chosen, the proof of concept meets security, recovery, deployment, and cost
criteria and has an incremental migration path. If it is rejected, the current
platform has documented capacity and reconsideration triggers.

### Failure

Kubernetes is adopted for anticipated scale without measurements, its control
plane becomes a new single point of operational failure, or the comparison omits
engineering effort and migration risk.
