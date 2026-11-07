# UI and Vega example

A minimal resource with a credential-free live data source. It demonstrates:

- a json-render interface with a two-level navigation tree in the left column;
- a main column that occupies all remaining width;
- a visualization declaration that binds a GraphQL operation and response path to a renderer;
- a Vega-Lite specification that receives live data from the frontend runtime;
- a pinned Hacker News Steampipe plugin;
- a SQL view exposed by a native Hasura OpenDD subgraph;
- a reusable GraphQL operation.
- a mounted todo resource with declarative list, create, details, and edit routes;
- route exports and cross-resource navigation from the dashboard;
- a `DataTable.rowAction` that navigates with the selected row UUID.

Resource-owned GraphQL entities use the `resource__scope__table` namespace. The chart queries `dashboard__hackernews__hackernews_news_by_day`.

The dashboard is the host resource. `/` renders its index route, while its
dependency mount exposes the todo pages at `/todos`, `/todos/new`,
`/todos/:todoId`, and `/todos/:todoId/edit`. The todo layout owns the shared
navigation and places the matched page at its `Outlet`.

The visualization declaration connects the layers without embedding data in the Vega-Lite specification:

```json
{
  "data": {
    "source": "graphql",
    "queryId": "news_by_day",
    "endpoint": "/graphql",
    "resultPath": ["data", "dashboard__hackernews__hackernews_news_by_day"]
  },
  "spec": {"$file": "news-by-day.vl.json"}
}
```

Start the data runtime from the repository root:

```sh
python3 runtime/data/scripts/manage.py start
```

Then run the frontend workspace:

```sh
cd runtime/frontend
pnpm install
pnpm dev
```

Run another resource with `DATAPATH_RESOURCE=/absolute/path/to/resource pnpm dev`.

To compile the data declarations without starting containers:

```sh
python3 runtime/data/scripts/manage.py compile
```

The inventory example publishes an independent stable contract from a CSV
upload. On an instance serving this project, upload the synthetic fixture:

```sh
curl -fsS -F type=inventory_import \
  -F 'items=@examples/ui-vega/fixtures/inventory.csv;type=text/csv' \
  http://127.0.0.1:3281/api/forms
```

Query `inventory__stock__inventory_items { sku label quantity }` at
`/graphql`. Uploading the same file twice keeps the same published rows.
