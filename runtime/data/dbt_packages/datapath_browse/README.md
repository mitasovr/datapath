# Datapath SQLite table browser

Add the local package from `DATAPATH_DBT_PACKAGES_ROOT` to a SQLite dbt project. Call
`{{ datapath_browse.browse('todo_list', 'uuid') }}` once per relation in
`browse_table.sql`, separating calls with SQL `union all`. Pass a dbt model
name or a relation returned by `source()`, and a column name or a list of
columns forming a unique key. The catalog uses the physical relation name.

The model returns `table` rows with physical DDL and row counts, `column` rows
with SQLite names, zero-based ordinals, and declared types, and `cell` rows with
native SQLite storage types and one-based row ordinals in key order. The
type-tagged composite row key distinguishes text, numbers, blobs, and nulls.
Cell values travel as text, with SQL nulls preserved, blobs in hexadecimal, and
numbers encoded without losing SQLite precision. The model exposes every
visible column, including generated SQLite columns, for each registered
relation.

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
