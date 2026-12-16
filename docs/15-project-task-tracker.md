# Project task tracker

The repository owns a file-defined Datapath task-tracking resource in
`/.datapath/resources/main`. It stores an append-only SQLite event journal and
renders the current or historical project state as a Gantt chart.

## Task relationship graph

Tasks form a relationship graph rather than a fixed hierarchy. A task may set
one optional `related_uuid` reference. The timeline treats that reference as
an undirected edge when it expands neighboring tasks, so either endpoint can be
the starting point for a depth search.

Task kind and hierarchy level are not part of the current model. Historical
`parent_uuid` events remain readable as relationship edges for compatibility,
but new writes use `related_uuid`. A task may omit both the relationship and
planned dates.

## Required agent workflow

For every repository-development task:

1. Find the most specific existing task that covers the requested work.
2. If no task exists, create one. Set `related_uuid` only when a clear existing
   task should be connected to it; ask the user when that relationship is
   materially ambiguous.
3. Give every development task a meaningful `description` event before work
   begins. The description must record the intended outcome, scope, important
   constraints, and a concrete `Test plan` in enough detail that a later
   session can continue the work without reconstructing the plan from chat
   history.
4. Before implementation, follow the test-driven development workflow below.
5. Append a `status = in_progress` event. The Form API assigns its immutable
   `created_at` timestamp.
6. Append changes to title, relationship, dates, description, or source as events;
   never rewrite historical rows.
7. After verification, append `status = verified` and a `source` event that
   identifies the verification evidence. Use `blocked` or `rejected` when those
   states describe the outcome.
8. Do not claim completion if the final tracker event was not accepted by the
   Form API.

## Test-driven development workflow

For every development task:

1. Write a `Test plan` in the durable task description before `status = in_progress`.
   It must name scenarios, observable expected results, important boundaries,
   and relevant regression coverage.
2. Write the tests before production code.
3. Run the new or changed tests and preserve the expected failing result in the
   task evidence. When a regression test protects behavior that already exists,
   record why a red result is not available instead of weakening the test.
4. Add the smallest implementation needed to make the tests pass.
5. Run focused tests and the relevant regression suites. Record both the red
   and green evidence in `source` before verification.

Documentation, investigation, and operational work must use the same sequence
with executable verification checks, but does not require artificial unit tests.

[React UI sources and ResourceWorker assets](24-resource-ui.md) belong inside
the resource. Keep verification and build tooling outside it. Never place
an executable test, helper, or test runner under `.datapath/resources/**`.
Express resource invariants with supported declarations where possible and keep
executable verification in repository-level test infrastructure. If no
declarative contract can represent the required invariant, record and discuss
the missing runtime capability as a separate scope before adding infrastructure.

## Task descriptions

Task descriptions are long-form planning records, not short labels. Store them
as `field = "description"` events. SQLite stores the event `value` in a `TEXT`
column, so the task schema does not impose a separate character limit on
descriptions. The Form API still limits the complete JSON request body to 1 MiB.

Every development description must contain an explicit `Test plan` before the
task enters `in_progress`. If scope changes, update both the plan and expected
results before continuing implementation.

The compact `main__tasks__task_timeline` event stream exposes description
changes to the task-tracker client. The client folds them into the current
description shown in the task detail dialog. Updating a description appends
another event; it never rewrites the previous text.

Allowed states are `not_started`, `in_progress`, `blocked`, `verified`, and
`rejected`.

## Supported write path

Start or locate the Datapath instance and use its `/api/forms` endpoint. Never
edit the SQLite database directly. Each write uses the
`project_task_event` discriminator:

```json
{
  "type": "project_task_event",
  "task_uuid": "9198ce2f-7ca2-4d59-ba3d-ff385b34f91a",
  "field": "status",
  "value": "verified"
}
```

Creation omits `task_uuid` and writes the initial `title` event. Query
`main__tasks__task_timeline` through `/graphql` to resolve the generated UUID,
then append `related_uuid`, `status`, `source`, and optional date events.

The system-owned `created_at` is the journal's sole timestamp. Clients cannot
backdate or future-date events; delayed and offline source chronology is outside
the supported task-tracker model.

## Timeline view

The backend timeline view returns exactly one compact row per journal event,
ordered by `created_at` and a deterministic event-order tie-breaker. It does not
materialize historical full-tree snapshots. The task-tracker client folds the
events into current task state, builds the arbitrary-depth relationship tree,
and recursively aggregates child statuses and Gantt spans. Root tasks and
siblings are ordered by creation time, while each descendant subtree remains
immediately after its parent.

Point-in-time reconstruction of an older tree is not supported. Relationship
history remains in the journal, but the interface intentionally renders only
the current tree with each task's own event and status history.

The status legend is a client-side multi-select with every state selected by
default. Status filtering applies only to leaf tasks. A task referenced by any
other visible task remains visible as structural tree context regardless of its
own status selection.

## URL-backed view state

Shareable task-tracker state is owned by the active route search parameters:

- `interval` selects `all`, `24h`, `7d`, or `30d` for the visible timeline;
- repeated `status` keys select the visible task statuses;
- repeated `task` keys select short task IDs such as `DP-0D1D7` for the tree,
  timeline, and task cloud;
- `detail` identifies the open task by its short task ID.

The tracker reads these values from the typed route context and changes them
only through `updateSearch`. Direct links, reload, and browser history therefore
use the same update path as UI interactions. Legacy UUID values remain readable,
while every subsequent tracker action writes the canonical short task ID.
Unknown task IDs are preserved in the URL but ignored by the current projection
until matching data appears.
Unknown query keys are preserved by every tracker action and by navigation to
another resource.

Collapse state, column width, scroll position, hover, tooltip placement, and
measured cloud coordinates remain local because they are temporary presentation
details rather than shareable page state. The task event model currently has no
tag field, so arbitrary tag filtering requires a separate domain-model change;
status filters are not presented as tags.

## Runtime limitation

The current compiler incorrectly requires at least one Steampipe plugin across
an instance, even for SQLite-only projects. This is a runtime defect, not a
resource requirement. Do not add a fake Steampipe dependency to this resource.
