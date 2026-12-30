# Publishing a table in the browser

The table browser reconstructs SQLite and DuckDB rows and columns from the `browse_table` model. The database owner selects which relations to expose. The same browser resource works across projects and supports an empty catalog.

## Add a table to a connected database

1. Open the resource's `dbt/models/browse_table.sql`. Choose a unique key for each row, or an event key for each row in a journal.
2. Add one macro call per relation and combine them with `union all`. Pass a dbt model name as a string or the result of `source()` for an external relation. Pass composite keys as a list.

   ```sql
   {{ datapath_browse.browse('stock_orders', 'uuid') }}
   union all
   {{ datapath_browse.browse(source('warehouse', 'stock_events'), ['delivery_id', 'line_number']) }}
   ```

   Check key uniqueness and rebuild the provider models.
3. Open the configured browser route. Check that the columns, order, and row count agree with the source relation. Even an empty table has a `kind = table` catalog entry.

## Provider access

Publish the database's `browse_table` model through its Hasura subgraph.
The standalone browser starts with an empty catalog. Declaring a dependency
does not grant the browser access to the provider.
Where the browser has access, check that the role can see the exact
`<subgraph>__<scope>__browse_table` root field, its arguments and its result
fields. A visible field alone does not grant access.

See the [table browser contract](../../../docs/131-table-browser.md) for access rules and provider requirements.

For [DuckDB providers](../../../docs/131-table-browser.md#duckdb-providers),
declare the collection and its filter and ordering types in Hasura.
Verify the published relations under the provider in the catalog.
The browser formats multiword IDs for display and keeps the original ID in links.

The browser uses `__type` to check for the optional `row_cells` relationship
before filtering by text. Introspection exposes the current role's metadata
to all Workers. The catalog still requires explicit Worker grants.

## Wide layout

Assign four different columns to the row key, field name, version, and value roles. Select **Wide**. For each row key and field name, the browser shows the highest-version value. Ties use the last event in source order. Filters apply before the pivot and page size counts pivoted rows.

The URL preserves the layout (`layout=wide`) and assignments (`pivotRow`, `pivotField`, `pivotVersion`, and `pivotValue`). Fields appear in first-seen order by default. Repeat `pivotOrder` to place specific fields first, for example `pivotOrder=status&pivotOrder=title`.
