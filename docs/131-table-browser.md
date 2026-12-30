# Physical table browser

The [Table Browser](../examples/basic/table_browser/ui/app.tsx)
runs in a React ResourceWorker. Rebuild both the browser and uploader with
`node examples/basic/build-resource-ui.mjs`.

The standalone browser has no provider grants and starts with an empty catalog.
The route examples below assume a browser mounted at `/tables` with access to
the named models. The page shows published relations in a tree. Expand a resource to load its root relations, then expand a relation to load its immediate children. The URL records expanded paths in repeated `browseOpen` parameters and restores them on reload. For example, `/tables/sources/tasktracker/task_timeline` shows task events as individual rows with the original SQLite column names and order. To browse a precomputed task snapshot, open `task_browser_snapshot`.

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

Use the [dbt package](../runtime/data/dbt_packages/datapath_browse/README.md) to list relations and keys in `dbt/models/browse_table.sql`. Publish the resulting model through Hasura. The task tracker lists its relations in [browse_table.sql](../examples/basic/tasktracker/dbt/models/browse_table.sql).

The launcher gives each Worker access to its own subgraph. Placing a provider
beside the browser or declaring a dependency does not give the browser access.
There is currently no package declaration for granting another resource's
query root to the browser. The following discovery rules describe the Worker
contract when the host supplies grants.

The catalog lists the granted fields matching `<resource>__<scope>__browse_table`.
Use the resource ID as the subgraph name and the standard generated GraphQL
type names. Verify each grant against the deployed schema. A stale grant
produces a query error. No grants means an empty catalog. All Workers may query `__schema` and
`__type` for role-visible metadata. Only granted roots populate this catalog. Each grant exposes all rows accessible through that field.

## DuckDB providers

Managed DuckDB resources can publish the same model through their existing
DuckDB Service. Follow the [Hacker News dbt model](../examples/basic/hacker_news/dbt/models/browse_table.sql)
and [Hasura metadata](../examples/basic/hacker_news/hasura/subgraph.json).
Declare equality operators and the filter and order types for the browser.
The provider publishes `hacker_news__hackernews__browse_table`.
Access to that field includes all columns and DDL of
the following objects, including the shared history of edits.

| Relation | Key | Contents |
| --- | --- | --- |
| `live_stories` | `id` | Current REST response |
| `read_events` | `uuid` | Persistent Form API events |
| `read_journal` | `row_id, field, version` | One change per field and revision |
| `read_state` | `row_id` | Latest read flag per story |
| `front_page` | `id` | Current stories with read flags |

With access to the field, expand **Hacker News** in the catalog or open `/tables/sources/hacker_news/front_page` to see the joined rows.
Listing the catalog, inspecting columns and browsing local journal relations
do not fetch the feed. A live row count and a page of cells use separate
requests. If the feed changes between them, reopen the table to refresh it.

## How pages are read

The catalog filters each level with `parent_table._eq` and requests relation
names and types. Use the empty string for root relations. Opening a relation
queries its metadata, columns and cells by its own name.

The client reconstructs rows from cells in source column order. Page size counts rows. Filters across columns match the same assembled row. Sorts run in header selection order before pagination. Some filters and sorts require scanning the entire relation. With a changing live source, successive GraphQL requests may see different data.

On the first eligible text filter for the selected provider, the browser
queries `__type` for the granted model's fields. If the optional `row_cells`
relationship is present, the browser requests the cells of matching rows
grouped by table and row key. Otherwise it reads flat cells and filters
locally. A successful lookup is reused while the provider remains selected.
An empty catalog, ordinary browsing and filters that cannot use this
relationship do not need introspection.

A failed lookup, missing type or invalid field list displays an error.
A failed data query also remains visible. The browser never interprets
validation messages as field availability or retries a failed query as
a full scan.

## Explore and share

- Select a cell value to filter by that value. Select a value in another column to add a condition.
- Values longer than 1,024 characters open in segments. Their exact filter stores
  the source row key and column in the URL. If the source cell changes, the
  filter follows its current value. A deleted source row matches no rows.
- Click a column header to cycle descending, ascending, and unsorted. Click several headers in priority order to sort by multiple columns.
- Use the header buttons to hide or show columns. Use the controls above and below the table to set page size and navigate.
- Copy the URL to share filters, ordering, and visible columns. For a row link, first select the arrow in its first visible cell. Repeat `column` in the URL to specify several visible columns.

See the [browser declaration](../examples/basic/table_browser/index.json) and the [runtime ownership boundary](05-resource-model.md#runtime-ownership).
