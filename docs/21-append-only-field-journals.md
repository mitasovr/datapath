# Append-only field change journals

## Required approach for all journaled tables

Use the predefined [dbt macros](#dbt-macros-for-projections-and-overrides) for
every table with a change history, including typed events, imported snapshots,
and single flags. This also applies to work without a UI. Before implementing,
map each operation to a shared macro and check support for the chosen adapter,
ordering, nulls and overrides. Resource SQL may prepare inputs, join the result
to its source and select the public columns.

If the macros cannot meet the requirement for **any reason**, stop that part
of the work. Explain the missing capability, compare the possible solutions
and their consequences, and ask the human to choose before implementing one.
This includes an absent adapter, a failed build or a semantic mismatch.
Obtain approval before extending the package, implementing equivalent logic
locally, changing storage, or introducing a deployment path. Approval of a
feature, driver or Form API change covers only that decision. Technical
feasibility and reviewer agreement cannot grant approval.

## User changes to source data

Every persistent user change enters through the [Form API](16-form-api.md)
and an append-only journal owned by the resource. This applies to small
choices such as read flags, ratings and favorites as well as corrections,
overrides, deletion and restoration. Only the shape of the journal is optional.
Transient interactions such as opening a menu or changing pages stay in React.

1. Identify a stable key in the source, including account or container when
   necessary. Decide who shares the result. A per-user flag needs a trusted
   identity and an appropriate partition key. A browser-generated ID cannot
   establish identity.
2. Submit the key and desired change to an exclusively owned form type.
   Record explicit values including undo or clear. Preserve earlier events.
   Keep REST data live and keep imported data under its original owner.
3. Use the shared journal macros in a resource dbt model over the source table and the journal. Resolve
   current values by key and, for partial edits, by field. Use deterministic
   insertion order for ties. A left join keeps untouched rows. Define defaults,
   clearing, visibility, and what happens when source rows disappear or return.
4. Publish the resulting model with explicit Hasura fields and permissions.
   The Worker reads this projection in one GraphQL operation. Never reconstruct
   current state by joining separate source and edit queries in React, granting
   extra Worker access for that purpose, or using browser storage as a journal.
   After acknowledgement re-read the projection. If that read fails, show the
   last confirmed result and retry the read without resubmitting the change.

If the current driver cannot combine the inputs, identify the missing server
capability before choosing another design. A read-only feed does not turn a
persistent choice into session state.

In [Hacker News](../examples/ui-vega/.datapath/resources/hacker_news/dbt/models/front_page.sql),
`live_stories` scans REST and `read_events` stores only user actions and event
metadata. The public `front_page` view chooses the latest value by event order
and defaults to unread. Returning stories recover their previous state.
The read flag is shared by the resource. A refresh never appends an event.

## Field journal convention

The flexible field layout is an optional modeling convention for resources
that need flexible records, field-level history, and deterministic projections.
It is not enforced by the Form API. The API validates complete entities against
the selected resource schema and does not assign domain meaning to property
names.

## Recommended coordinates

The convention addresses one field value with four resource-owned properties:

```text
container_uuid -> record_uuid -> field -> value
```

- `container_uuid` identifies the collection that owns records;
- `record_uuid` identifies one record inside that collection;
- `field` identifies the record property being changed;
- `value` stores the value supplied by that event.

Each change appends a complete entity. It does not update or remove an earlier
event. The event's runtime-owned `uuid` identifies that particular change, and
`created_at` is its immutable journal timestamp. Clients cannot supply an
alternate chronology; delayed, backfilled, offline, and future-dated events are
outside this convention.

## Task tracker example

In a task tracker, the project is the container and the task is the record. A
title change and a status change are separate events with the same project and
task coordinates:

```json
[
  {
    "type": "project_task_event",
    "container_uuid": "5c48189a-b56d-4ec0-940d-d6476b77ba54",
    "record_uuid": "ee59ded8-f2f4-4e72-a9be-b09358c17b69",
    "field": "title",
    "value": "Import receipts"
  },
  {
    "type": "project_task_event",
    "container_uuid": "5c48189a-b56d-4ec0-940d-d6476b77ba54",
    "record_uuid": "ee59ded8-f2f4-4e72-a9be-b09358c17b69",
    "field": "status",
    "value": "in_progress"
  }
]
```

The task tracker's domain may call these coordinates `project_uuid` and
`task_uuid`. The generic names describe the same roles but are not required by
the runtime.

## Extracted table example

For an extracted table, the table is the container and a row is the record.
Every detected cell becomes one field event. Events for all cells can be sent
as one atomic JSON array:

```js
async function saveRow(container_uuid, record_uuid) {
  const events = Object.entries({product: "MVP1", price: "10.00"}).map(
    ([field, value]) => ({type: "cell_update", container_uuid, record_uuid, field, value})
  );
  const response = await fetch("/api/forms", {
    method: "POST",
    body: JSON.stringify(events)
  });
  if (!response.ok) throw new Error("Could not save row");
  return response.json();
}
```

Use the same record identifier for all cells of one row. The resource
owns the identity and grouping rules for its JSON array.

## Editing tables through the Form API

Use the table UUID as `container_uuid`, the row UUID as `record_uuid`, and a
stable column key as `field`. Keep those identifiers across edits; display
labels and row positions can change independently. The resource schema
defines the allowed columns and values. The journal is the write model; the
table displayed in the UI is a projection.

| Operation | Submission to `POST /api/forms` | Effect on the current table |
| --- | --- | --- |
| Create a row | Allocate a new row UUID and submit its initial field events as one atomic batch. | The row appears with all committed initial values. A failed batch creates no partial row. |
| Edit a cell | Append one event with the existing table, row, and field keys and the new value. | The edited cell shows the new value; other cells keep their values. |
| Clear a cell | Append an explicit clear value defined by the schema, such as JSON `null` if allowed. | The cell is empty. Omitting an event leaves the previous value unchanged. |
| Delete a row | Append `deleted = true` using the same row UUID. | The row disappears from the current view and remains in history. |
| Restore a row | Append `deleted = false` using the same row UUID, if the resource supports restoration. | The row appears again with its latest field values. |

Reserve `deleted` as a lifecycle key when using this convention. Apply its
latest value to the whole row after resolving the latest event per field.
For example, `price = 10` followed by `price = 12`, deletion, and restoration
leaves four events in history and shows `12` in the restored row.

On success, refresh the authoritative GraphQL projection. On validation or
storage failure, report the error and keep the last confirmed table state.
When two events have the same `created_at`, use a stable, resource-defined
event order to resolve which wins. A timestamp alone is insufficient. If the
projection uses last write wins, a later event for the same cell supersedes an
earlier one; preventing stale edits requires a separate concurrency contract.

These are recommended semantics for editable tables. The
[Form API contract](16-form-api.md) defines submission, validation, and batch
behavior; the resource defines table identities, lifecycle, and projections.

## Current and historical projections

A current-state projection groups events by `container_uuid`, `record_uuid`,
and `field`, then selects the latest event using the resource's declared
chronology and a deterministic tie-breaker. Pivoting those latest values can
produce one row per record.

A historical projection returns all events in chronological order. It can show
how one field changed, reconstruct a record at a point in time, or audit the
origin of a value. Keep the original events immutable so current and historical
views are derived from the same evidence.

## Deletion and visibility

Deletion can be represented by an artificial `deleted` field. The current
projection hides a record when its latest `deleted` value is true, while the
historical projection keeps the deletion event and all earlier values. A later
false value may restore the record if the resource explicitly supports that
transition.

This is a domain convention, not special Form API behavior. A resource may use
a tombstone entity, a dedicated boolean column, or another lifecycle model.

## Ordering

First-seen order is often sufficient for imported tables: order containers,
records, and fields by the earliest event that introduced each identity. It
preserves the source order when events are submitted deterministically.

First-seen order has limitations. It cannot represent later reordering without
additional events, concurrent ingestion needs a deterministic tie-breaker, and
deleting then recreating an identity normally retains its original position.
A resource that supports explicit rearrangement should declare position or
ordering events instead of relying only on storage or ingestion order.

## Alternative schemas

Alternative schemas are valid and sometimes preferable. A resource may use
`project_uuid` and `task_uuid`, store a conventional wide row, append complete
record snapshots, model values with typed columns, or use dedicated event types
for each operation. It may also combine several approaches.

Choose the field-journal convention when field-level history and flexible
schemas justify the extra projection work. The Form API only requires complete
entities that satisfy the registered schema.


## dbt macros for projections and overrides

Use the [SQLite and DuckDB journal macro reference](../runtime/data/dbt_packages/datapath_browse/README.md)
for dependency configuration, signatures, adapter and JSON value semantics, and
a Form API request example.

For a new resource, start from the shape of the input:

- For a Form API journal, declare the event schema and a `datapath_table`,
  then expose a view with the event row key, field, comparable version and
  value. Use `wide` directly when the latest value should always win.
- For snapshots that your resource actually receives, run `to_journal` on
  their wide relation. It emits one row per selected cell, including JSON
  null for empty cells. Combine this output with any Form API events using
  the same keys, versions and JSON representation.
- For overrides, include an ordinary value, `set`, or `release` in the
  event schema. Require unique versions per row and field across producers.
  Apply `with_priority` to the combined journal. Read the full result in
  history, and filter to `effective_version is not null` before using
  `wide` with that version. Declare `column_order` for fields the UI needs
  on an empty database.

Validate the schema and dbt models on an empty database. Exercise an ordinary
write, a pin, a newer ordinary write, release, and duplicate version rejection.
Query history by the original version and compare the selected value with the
wide view. Test a JSON null and an empty string separately if the field accepts
both. Publish the views through the resource's Hasura subgraph when callers
need them through GraphQL.
