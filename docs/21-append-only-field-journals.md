# Append-only field journals

An append-only field journal is an optional modeling convention for resources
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

```jsx
<Form>
  <HiddenInput name="type" value="extracted_field_event" />
  <UUIDInput name="container_uuid" seed="form" />

  <FieldGroup>
    <UUIDInput name="record_uuid" seed="row1" />
    <HiddenInput name="field" value="product" />
    <HiddenInput name="value" value="MVP1" />
  </FieldGroup>

  <FieldGroup>
    <UUIDInput name="record_uuid" seed="row1" />
    <HiddenInput name="field" value="price" />
    <HiddenInput name="value" value="10.00" />
  </FieldGroup>
</Form>
```

`UUIDInput` derives stable identifiers from the form namespace and its seed.
`FieldGroup` only groups controls into complete entities. The components remain
separate so a resource can choose its own identity and grouping rules.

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
