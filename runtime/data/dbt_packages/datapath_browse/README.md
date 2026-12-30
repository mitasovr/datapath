# Datapath table browser for SQLite and DuckDB

Managed DuckDB builds include this package automatically. For SQLite add the
local package from `DATAPATH_DBT_PACKAGES_ROOT`. Call
`{{ datapath_browse.browse('entries', 'uuid') }}` once per relation in
`browse_table.sql`, separating calls with SQL `union all`. Pass a dbt model
name or a relation returned by `source()`, and a column name or a list of
columns forming a unique key. The catalog uses the physical relation name.

Use `parent='entries'` to display a relation under another published relation
in the same resource:

```sql
{{ datapath_browse.browse('entries', 'uuid') }}
union all
{{ datapath_browse.browse('entry_events', 'event_uuid', parent='entries') }}
```

Use the parent's physical relation name, including any dbt alias. Each parent
must be published, and the hierarchy must be acyclic. The parent only affects
the catalog. Table URLs, row keys, and queries still use the relation itself.

The model returns `table` rows with physical DDL and row counts, `column` rows
with SQLite names, zero-based ordinals, and declared types, and `cell` rows with
native SQLite storage types and one-based row ordinals in key order. The
type-tagged composite row key distinguishes text, numbers, blobs, and nulls.
Cell values travel as text, with SQL nulls preserved, blobs in hexadecimal, and
numbers encoded without losing SQLite precision. The model exposes every
visible column, including generated SQLite columns, for each registered
relation.

The DuckDB implementation reads the declared schema at dbt build time and
preserves the same output layout. It encodes each cell before combining
columns. Integers and floating-point or decimal values use their text
representations, BLOBs use hex, and other non-null values use text.
The service sets a connection-local list of columns needed for the current
collection, including filter and order targets. This lets the macro skip
a live count when the catalog requests names and types. Direct SQL without
this hint always computes the count. See [DuckDB providers](../../../../docs/131-table-browser.md#duckdb-providers).

## Journal macros on SQLite and DuckDB

Follow the [journal workflow](../../../../docs/21-append-only-field-journals.md#required-approach-for-all-journaled-tables)
for every journaled table. Both adapters provide `datapath_table`, `to_journal`,
`with_priority` and `wide`.

For DuckDB see [Hacker News](../../../../examples/basic/hacker_news/dbt).
The runtime supplies the `datapath_duckdb` profile and local package dependency.
In `datapath_table`, configure `sequence='read_revision'` for a column with
`default nextval('read_revision')`. On redeploy the materialization checks
the declared types, defaults, nullability and constraints and preserves rows.
`to_journal` encodes each selected cell as JSON text before unpivoting.
Pass a unique order column to `wide` for views. Reserve required fields with
`column_order` for an empty table. Discovery reads the journal during dbt
deployment, so keep its inputs local. Join live REST views after projection.

## Persistent SQLite tables

For a table that receives Form API writes, create a dbt SQL model configured
with `{{ config(materialized='datapath_table') }}`. Its body contains SQLite
column definitions. On repeat runs the materialization compares the declared
column names, types, nullability, defaults, primary-key positions and hidden
flags with the existing table. The comparison ignores column order and keeps
existing rows. Other resource models can reference the table with `ref()`.

[Form API table contract](../../../../docs/16-form-api.md#sqlite-contract-for-resource-authors)

## Wide view of a field journal

In a dbt model, call `datapath_browse.wide('events', row_id='entity_id', field='field',
version='version', value='value')`. Each entity gets one row. Text field names
become SQLite columns, with the value from the greatest version in SQLite sort
order. A winning SQL NULL clears the cell. Missing cells are NULL too.

The source order determines first appearance of fields and breaks version ties
(the last source record wins). Ordinary SQLite tables default to rowid order.
For views and WITHOUT ROWID tables pass a unique ordering column with `order_by`.
Use `column_order=['title', 'done']` to reserve columns in that order even for
an empty journal; other observed names follow. Field names must be nonempty and
distinct as SQLite identifiers, including the output row key. An optional
`row_id_fallback` column supplies the entity key when the row_id column is NULL.

A view reflects new rows and values immediately. SQLite fixes column names at
build time: rerun dbt when new field names appear. Publish the result with
`datapath_browse.browse('wide_model', 'entity_id')` in the resource's browser model.

## A journal with overrides

Use `datapath_browse.to_journal('imports', row_id='product_id', version='loaded_at')`
to turn wide SQLite rows into `row_id, field, version, value_json, override`.
The first argument can also be a dbt relation from `ref()` or `source()`.
Pass `fields=['price', 'currency']` to select columns. By default all visible
columns except the two keys are included. Columns are resolved at build time.
Use `fields=[]` for an empty journal with the same output schema. Each input row represents a snapshot:
a NULL cell emits the JSON text `null`. SQL strings, including JSON-looking
strings, are encoded as JSON strings. SQLite's integer flag 1 becomes JSON 1.
For logical booleans or structured values the resource can supply the intended
JSON explicitly. BLOBs and infinities require a resource-specific conversion.

Combine normalized external events and individual edits with `union all`.
Each event must have a non-null version, unique per row and field across all
sources. Use one comparable representation, e.g. fixed-width millisecond UTC
timestamps. Keep the producer and event identity as additional history columns.
Any producer may set or release an override.

```sql
{{ datapath_browse.with_priority('events', row_id='row_id', field='field',
                                  version='version', override='override') }}
```

The first argument can also be a dbt relation. Supply the actual event column
names and reserve `effective_version` and `is_current` for the macro output.
The resource must validate override values and version uniqueness. The macro
preserves the input columns and returns every event. The newest command per
field controls eligibility.
An active `set` wins even over a later ordinary value. After a `release` only
ordinary events (`override` is NULL or empty) are eligible; the most recent
wins. A set followed by release with no ordinary events has no winner.
`effective_version` contains the original version of eligible events and SQL
NULL on all others. `is_current` is 1 on the winner only. Use all rows sorted
by the original version for history, including the rows after a pin.

For a wide model, first filter the history in a dbt model with
`where effective_version is not null`. Pass that model to `wide` with
`version='effective_version'` and `value='value_json'`. The JSON text `null`
and JSON empty string `""` are both valid winning values; a missing field
produces SQL NULL. An entity with no eligible fields has no wide row.

For a resource that registers an `entry_edit` event type, an override request
to `POST /api/forms` might contain this object.

```json
{"type":"entry_edit","row_id":"<task UUID>","field":"title","version":"2026-11-26T10:30:00.000Z","source":"reviewer","override":"set","value_json":"\"Reviewed title\""}
```

For release, use a later version, set `override` to `release` and omit
`value_json`. For ordinary edits or pins, send JSON text produced by one JSON
serialization of the logical value.
