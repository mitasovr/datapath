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
