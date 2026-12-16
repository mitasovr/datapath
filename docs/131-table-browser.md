# Physical table browser

This is a reference for the existing host table browser and its data providers.
For new resource tables, use [React in ResourceWorker](24-resource-ui.md).
Worker queries are scoped to the resource's own subgraph.

The `/tables` page shows published relations in a tree. Expand a resource to load its root relations, then expand a relation to load its immediate children. The URL records expanded paths in repeated `browseOpen` parameters and restores them on reload. For example, `/tables/sources/main/task_timeline` shows task events as individual rows with the original SQLite column names and order. To browse a precomputed task snapshot, open `task_browser_snapshot`.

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

Use the [dbt package](../runtime/data/dbt_packages/datapath_browse/README.md) to list relations and keys in `dbt/models/browse_table.sql`. Publish the resulting model through Hasura. The task tracker lists its relations in [browse_table.sql](../.datapath/resources/main/dbt/models/browse_table.sql).

In `discover` mode, `TableBrowserQuery` exposes the provider list under `as`. In `query` mode, it resolves the resource and returns records to child components. This example reads the selected table's columns.

```json
{
  "type": "TableBrowserQuery",
  "props": {
    "mode": "query",
    "resource": {"$context": ["parameters", "resource"]},
    "table": {"$context": ["parameters", "table"]},
    "variables": {"where": {"kind": {"_eq": "column"}}},
    "as": "columns"
  },
  "children": ["columnList"]
}
```

A child `ForEach` can read `{"$context":["columns"]}`. The canonical route is `/tables/sources/<resource-id>/<table-name>`. Unambiguous GraphQL scope names also work.

## How pages are read

The client discovers GraphQL root fields, argument types, and result fields through introspection. Project metadata maps the field prefix to a resource. The catalog filters each level with `parent_table._eq` and requests relation names and types. The empty string identifies root relations. Providers without the parent filter appear as flat resource branches. Opening a relation queries its metadata, columns, and cells by its own name.

The client reconstructs rows from cells in source column order. Page size counts rows. Filters across columns match the same assembled row. Sorts run in header selection order before pagination. Some filters and sorts require scanning the entire relation. With a changing live source, successive GraphQL requests may see different data.

## Explore and share

- Select a cell value to filter by that value. Select a value in another column to add a condition.
- Click a column header to cycle descending, ascending, and unsorted. Click several headers in priority order to sort by multiple columns.
- Use the header buttons to hide or show columns. Drag a header border to resize it. Use the controls above and below the table to set page size and navigate.
- Copy the URL to share filters, ordering, and visible columns. For a row link, first select the arrow in its first visible cell. Repeat `column` in the URL to specify several visible columns.

See the [browser declaration](../examples/ui-vega/.datapath/resources/table_browser/index.json) and the [runtime ownership boundary](05-resource-model.md#runtime-ownership).
