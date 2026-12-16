---
name: project-task-tracker
description: Track every Datapath repository work item in the project SQLite task journal. Use for any project analysis, implementation, documentation, review, or runtime operation in this repository.
---

# Project task tracker

Keep all repository work attached to a known project task and keep its journal
state accurate. Read [`docs/15-project-task-tracker.md`](../../../docs/15-project-task-tracker.md)
for the relationship graph, allowed states, Form API payload, and write-path rules.

## Select the task before work

1. Query `tasktracker__tasks__task_timeline` through the local `/graphql` endpoint and
   reduce the event history to the latest snapshot for each UUID.
2. Select the most specific existing task whose scope clearly covers the user
   request. Prefer semantic scope over title similarity.
3. If multiple existing tasks are plausible and choosing between them would
   change scope, history, or ownership, ask the user which task to use. Include
   the short IDs and titles in the question. Do not guess.
4. If no existing task fits, create one through `/api/forms`. Set
   `related_uuid` only when a clear existing task should be connected to it.
   If the relationship is materially ambiguous, ask the user before setting it.
5. For every development task, append a meaningful `description` event before
   setting it in progress. Record the intended outcome, scope, important
   constraints, and an explicit `Test plan` so another session can continue
   without reconstructing the plan from chat history. Do not use the title as
   the description.
6. Resolve the created UUID and short task ID from GraphQL. Never invent an ID
   or edit SQLite directly.

## Tell the user

Before substantive project work, state the selected short ID and title in a
commentary update, for example: `Working under DP-12345 — Task title.` If a new
task was required, say that it was created and name its related task when one
was set. Repeat the task ID in the final handoff together with its persisted
final state.

An initial read-only lookup needed to identify the task is allowed before this
announcement. Do not begin implementation, edits, or runtime mutations until
the task is selected, announced, and persisted as `in_progress`.

## Enforce test-driven development

For each development task in every session:

1. Write a `Test plan` in the task description before `status = in_progress`.
   State scenarios, observable expected outcomes, boundaries, and regression
   coverage.
2. Write the tests before production code.
3. Run the new or changed tests and record the expected failing result. If a
   regression test covers behavior that already exists, record why it cannot
   produce a red result.
4. Implement only what is needed to make the tests pass.
5. Run focused tests and relevant regression suites and persist the evidence.

Documentation, investigation, and operational tasks use executable verification
checks in their test plan; do not add artificial unit tests.

For resource UI, use [$create-react-resource-ui](../create-react-resource-ui/SKILL.md).
React source and compiled ResourceWorker assets belong in the resource.
The following restriction applies to verification and tooling. Never add executable
tests, runners, or helpers under `.datapath/resources/**`. Keep executable
verification in repository-level test infrastructure and prefer supported
declarative contracts for resource invariants. If no declaration can preserve
an important invariant, record and discuss the missing runtime capability as a
separate task before adding infrastructure.

## Maintain the journal

- Append `status = in_progress` before substantive work begins.
- Append title, relationship, dates, description, and source changes
  as events when those facts change; never rewrite history.
- Treat `description` as the durable long-form planning record. Update it when
  the agreed scope or verification criteria materially change. The task schema
  does not impose a description-specific character limit; the complete Form API
  JSON request remains limited to 1 MiB.
- Persist a meaningful status change promptly. Use `blocked` when the work
  cannot proceed, and `rejected` when the task is deliberately abandoned or
  found invalid.
- After verification, append a `source` event that names the concrete evidence,
  then append `status = verified`.
- Do not claim completion unless both final events were accepted by the Form
  API. If persistence fails, tell the user that the work is not yet recorded as
  complete.

All journal mutations must use the supported Form API. Treat direct SQLite
writes, generated connector state, and compiled runtime files as read-only.
