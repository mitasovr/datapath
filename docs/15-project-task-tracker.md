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
3. Before implementation, append a `status = in_progress` event with an
   `effective_at` timestamp.
4. Append changes to title, parent, dates, description, or source as events;
   never rewrite historical rows.
5. After verification, append `status = verified` and a `source` event that
   identifies the verification evidence. Use `blocked` or `rejected` when those
   states describe the outcome.
6. Do not claim completion if the final tracker event was not accepted by the
   Form API.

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
