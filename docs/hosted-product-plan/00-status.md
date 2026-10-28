# Hosted product execution status

This is the canonical handoff document for continuing hosted-product work in a
new session. Update it whenever a task starts, completes, becomes blocked, or
produces a decision that affects later work.

## Current state

- **Last updated:** 2026-10-27
- **Overall status:** Planned
- **Active phase:** Phase 1 — Market validation and architecture
- **Active task:** Task 1 — Validate the initial customer segment and first paid workflow
- **Next action:** Identify the first customer segment and validate the bank-statement workflow with representative files
- **Current blocker:** None

## Progress

| Phase | Tasks | Status | Evidence |
| --- | --- | --- | --- |
| 1 — Market validation and architecture | 1–4 | Not started | — |
| 2 — Bank-statement data platform | 5–10 | Not started | — |
| 3 — Agent, metering, and billing | 11–17 | Not started | — |
| 4 — Product experience and closed beta | 18–25 | Not started | — |
| 5 — Scale and public launch | 26–30 | Not started | — |

Allowed task states are `Not started`, `In progress`, `Blocked`, `Verified`, and
`Rejected`. `Verified` requires links to the evidence that satisfies the task's
success criteria.

## Decisions carried forward

- Use RevenueCat for App Store subscription lifecycle management.
- Keep an authoritative Datapath quota ledger; RevenueCat is not the usage meter.
- Keep the application PostgreSQL separate from Steampipe query engines.
- Share Hasura and Form API across tenants.
- Use a tenant-aware pool of Steampipe shards rather than one runtime per user.
- Put a query router and authorization boundary in front of Steampipe.
- Start with PostgreSQL as the system of record; evaluate ClickHouse only for
  demonstrated analytical volume.
- Do not adopt Kubernetes until measured worker-pool operations justify it.
- Offer a bounded, outcome-oriented free trial rather than an open-ended free tier.
- Use bank-statement import and analysis as the first hosted workflow hypothesis.
- Include extraction, column mapping, a ready-made financial resource, and one
  bounded AI insight run in the free first-value experience.
- Present both a hosted subscription and self-hosted runtime with MCP as honest
  continuation paths.
- Do not require Steampipe for the first file-import slice; retain it for later
  live external-source workflows.

## Open decisions

- Exact initial customer segment and willingness to pay for continued analysis.
- Supported statement languages, currencies, formats, and initial banks.
- Canonical transaction schema and the confidence threshold requiring confirmation.
- Contract for strict-table detection and the `datapath-extract` skill, DSL,
  validation, and deterministic execution boundary.
- Cloud provider and deployment region for the first hosted environment.
- Identity provider and organization membership model.
- Initial model routing policy and monetary allowance per subscription tier.
- Initial Steampipe shard capacity and tenant placement thresholds.
- Data retention periods and supported privacy modes.

## Known risks

- A broad product scope may delay proof of willingness to pay.
- Steampipe connection isolation may be insufficient without strict query routing.
- Agent token and tool costs may exceed subscription revenue without hard ceilings.
- A free trial may attract abuse or fail to reach a meaningful result.
- Agents API data handling may not satisfy every customer's privacy requirements.
- App Store review may reject unclear subscription or data-handling behavior.

## Product evidence

Record links or identifiers for interview notes, workflow hypotheses,
demonstrations, activation reports, cost reports, and design-partner agreements.

| Date | Evidence | Related task | Finding |
| --- | --- | --- | --- |
| — | — | — | No evidence recorded yet |

## Verification evidence

Record test commands, CI runs, reports, dashboards, security reviews, load-test
results, recovery exercises, and release artifacts.

| Date | Evidence | Related task | Result |
| --- | --- | --- | --- |
| — | — | — | No evidence recorded yet |

## History

Append entries; do not rewrite earlier entries except to correct factual errors.

### 2026-10-26 — Plan created

- Split the hosted-product backlog into five phases and 30 ordered tasks.
- Added an expected result and explicit verification criteria to every task.
- Set Task 1 as the next task; no implementation work has started.

### 2026-10-27 — Thin vertical slice defined

- Added a separately testable minimum architecture slice linked from Task 4.2.
- Kept Task 1 as the active task because customer and workflow validation should
  precede implementation of the slice.

### 2026-10-27 — Bank-statement workflow selected

- Replaced the generic connected-source slice with bank-statement upload,
  extraction, schema mapping, PostgreSQL import, and a reusable financial resource.
- Initially described PDF handling too broadly; this was superseded by the
  deterministic workflow clarification below.
- Added one included insight run followed by relevant next actions, hosted
  subscription, or a transparent self-hosted runtime and MCP option.
- Removed Steampipe from the minimum slice while retaining it in the broader plan.

### 2026-10-27 — Deterministic extraction workflow clarified

- Directly extract strict tables with deterministic format-specific tools.
- When no strict table exists, use the skill from `datapath-extract` so the agent
  authors a validated, versioned extraction DSL; execute the DSL deterministically.
- Stop with a clear request for another file when no table can be obtained.
- Select transaction-history tables before mapping their columns; request user
  confirmation only when agent confidence is insufficient.
- Added iOS Share Extension intake as an equal entry point to the same workflow.

## New-session checklist

1. Read this file and the active phase file.
2. Inspect repository status and preserve unrelated work.
3. Verify the active task and its dependencies.
4. Review decisions, risks, and evidence from previous sessions.
5. Perform only the work required for the active task or record why priority changed.
6. Run the task's prescribed verification.
7. Update progress, evidence, decisions, risks, next action, and history here.
