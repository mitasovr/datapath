# Project task tracker

The repository owns a file-defined Datapath task-tracking resource in
`/.datapath/resources/main`. It stores an append-only SQLite event journal and
renders the current or historical project state as a Gantt chart.

## Task hierarchy

Use at most four levels:

1. `milestone` — roadmap milestone or phase;
2. `user_story` — user outcome or ordered roadmap item;
3. `feature` — independently testable product or engineering capability;
4. `task_bug` — implementation task, verification task, or defect.

Intermediate levels may be absent. A task may omit planned dates.

## Required agent workflow

For every repository-development task:

1. Find the most specific existing tracker node that covers the requested work.
2. If no node exists, create one under the nearest valid parent and assign the
   correct hierarchy level.
3. Give every development task a meaningful `description` event before work
   begins. The description must record the intended outcome, scope, important
   constraints, and a concrete `Test plan` in enough detail that a later
   session can continue the work without reconstructing the plan from chat
   history.
4. Before implementation, follow the test-driven development workflow below.
5. Append a `status = in_progress` event with an
   `effective_at` timestamp.
6. Append changes to title, parent, dates, description, or source as events;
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

## Task descriptions

Task descriptions are long-form planning records, not short labels. Store them
as `field = "description"` events. SQLite stores the event `value` in a `TEXT`
column, so the task schema does not impose a separate character limit on
descriptions. The Form API still limits the complete JSON request body to 1 MiB.

Every development description must contain an explicit `Test plan` before the
task enters `in_progress`. If scope changes, update both the plan and expected
results before continuing implementation.

The current description at a historical point is exposed through
`main__tasks__task_timeline` and appears in the Gantt tooltip. Updating a
description appends another event; it never rewrites the previous text.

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
  "value": "verified",
  "effective_at": "2026-10-28T12:00:00Z"
}
```

Creation omits `task_uuid` and writes the initial `title` event. Query
`main__tasks__task_timeline` through `/graphql` to resolve the generated UUID,
then append `kind`, `parent_uuid`, `status`, `source`, `order_key`, and optional
date events.

The journal's `effective_at` is the project-history timestamp. The system-owned
`created_at` remains the ingestion audit timestamp.

## Historical view

The Gantt visualization selects the latest snapshot at or before the slider's
chosen time. The orange vertical rule marks that time on the chart. Status color
therefore reflects the selected historical moment rather than only the current
state.

## Runtime limitation

The current compiler incorrectly requires at least one Steampipe plugin across
an instance, even for SQLite-only projects. This is a runtime defect, not a
resource requirement. Do not add a fake Steampipe dependency to this resource.
