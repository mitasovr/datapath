# Physical table browser

The [Table Browser](../examples/ui-vega/.datapath/resources/table_browser/ui/app.tsx)
runs in a React ResourceWorker. Rebuild both the browser and uploader with
`node examples/ui-vega/build-resource-ui.mjs`.

The `/tables` page shows published relations in a tree. Expand a resource to load its root relations, then expand a relation to load its immediate children. The URL records expanded paths in repeated `browseOpen` parameters and restores them on reload. For example, `/tables/sources/tasktracker/task_timeline` shows task events as individual rows with the original SQLite column names and order. To browse a precomputed task snapshot, open `task_browser_snapshot`.

For a wide view of `task_timeline`, assign `uuid` as the row identifier, `field` as the field name, `created_at` as the version, and `value` as the value. In `task_events`, task creation stores the identifier in `uuid` and leaves `task_uuid` empty. The timeline view normalizes the identifier across creation and subsequent events.

## What a database publishes

Each database exposes a `browse_table` model with three record types.

| Kind | Cardinality | Fields |
| --- | --- | --- |
| `table` | One per relation | `table_name`, `relation_type`, `relation_sql`, `row_count`, `parent_table` |
| `column` | One per column, including columns of empty tables | `table_name`, `column_name`, zero-based `column_ordinal`, `declared_type` |
| `cell` | One per cell, including SQL NULL | Table, column, `row_key`, one-based `row_ordinal`, `cell_type`, `cell_value` |

For example, the cells for `field = 'status'` and `value = 'verified'` share a row key. A subsequent status event has its own row. Supply a unique key per event even when other values match. Row position can change after updates.

Declared column types and actual cell types travel separately. Integers use decimal text to preserve 64-bit values. BLOBs use hexadecimal text. The contract distinguishes SQL NULL, the text `NULL`, and the empty string.

## Connect a table

Use the [dbt package](../runtime/data/dbt_packages/datapath_browse/README.md) to list relations and keys in `dbt/models/browse_table.sql`. Publish the resulting model through Hasura. The task tracker lists its relations in [browse_table.sql](../.datapath/resources/tasktracker/dbt/models/browse_table.sql).

The project owner grants access through the browser entry in `project.json`.
For example, to publish only task tracker tables, use

```json
{
  "path": "resources/table_browser",
  "prefix": "tables",
  "workerQueryFields": ["tasktracker__tasks__browse_table"]
}
```

The catalog lists the granted fields matching `<resource>__<scope>__browse_table`.
Use the resource ID as the subgraph name and the standard generated GraphQL
type names. Verify each grant against the deployed schema. A stale grant
produces a query error. No grants means an empty catalog. The Worker cannot
introspect the schema. Each grant exposes all rows accessible through that field.

## How pages are read

The catalog filters each level with `parent_table._eq` and requests relation
names and types. Use the empty string for root relations. Opening a relation
queries its metadata, columns and cells by its own name.

The client reconstructs rows from cells in source column order. Page size counts rows. Filters across columns match the same assembled row. Sorts run in header selection order before pagination. Some filters and sorts require scanning the entire relation. With a changing live source, successive GraphQL requests may see different data.

## Explore and share

- Select a cell value to filter by that value. Select a value in another column to add a condition.
- Values longer than 1,024 characters open in segments. Their exact filter stores
  the source row key and column in the URL. If the source cell changes, the
  filter follows its current value. A deleted source row matches no rows.
- Click a column header to cycle descending, ascending, and unsorted. Click several headers in priority order to sort by multiple columns.
- Use the header buttons to hide or show columns. Use the controls above and below the table to set page size and navigate.
- Copy the URL to share filters, ordering, and visible columns. For a row link, first select the arrow in its first visible cell. Repeat `column` in the URL to specify several visible columns.

See the [browser declaration](../examples/ui-vega/.datapath/resources/table_browser/index.json) and the [runtime ownership boundary](05-resource-model.md#runtime-ownership).
