---
name: project-task-tracker
description: Track every Datapath repository work item in the project SQLite task journal. Use for any project analysis, implementation, documentation, review, or runtime operation in this repository.
---

# Project task tracker

Keep all repository work attached to a known project task and keep its journal
state accurate. Read [`docs/15-project-task-tracker.md`](../../../docs/15-project-task-tracker.md)
for the hierarchy, allowed states, Form API payload, and write-path rules.

## Select the task before work

1. Query `main__tasks__task_timeline` through the local `/graphql` endpoint and
   reduce the event history to the latest snapshot for each UUID.
2. Select the most specific existing task whose scope clearly covers the user
   request. Prefer semantic scope over title similarity.
3. If multiple existing tasks are plausible and choosing between them would
   change scope, history, or ownership, ask the user which task to use. Include
   the short IDs and titles in the question. Do not guess.
4. If no existing task fits, create one through `/api/forms` under the nearest
   clear parent at the correct hierarchy level. If the parent or level is
   materially ambiguous, ask the user before creating it.
5. Resolve the created UUID and short task ID from GraphQL. Never invent an ID
   or edit SQLite directly.

## Tell the user

Before substantive project work, state the selected short ID and title in a
commentary update, for example: `Working under DP-12345 — Task title.` If a new
task was required, say that it was created and name its parent. Repeat the task
ID in the final handoff together with its persisted final state.

An initial read-only lookup needed to identify the task is allowed before this
announcement. Do not begin implementation, edits, or runtime mutations until
the task is selected, announced, and persisted as `in_progress`.

## Maintain the journal

- Append `status = in_progress` before substantive work begins.
- Append title, parent, kind, dates, description, source, and ordering changes
  as events when those facts change; never rewrite history.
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
