# UI and Vega example

A minimal resource with a credential-free live data source. It demonstrates:

- a json-render interface with a two-level navigation tree in the left column;
- a main column that occupies all remaining width;
- a platform visualization declaration;
- a Vega-Lite specification with local demonstration data;
- a pinned Hacker News Steampipe plugin;
- a SQL view exposed by a native Hasura OpenDD subgraph;
- a reusable GraphQL operation.

Resource-owned GraphQL entities use the `resource__scope__table` namespace. This example therefore queries `dashboard__hackernews__hackernews_top`.

Run from the frontend workspace:

```sh
cd runtime/frontend
pnpm install
pnpm dev
```

Run another resource with `DATAPATH_RESOURCE=/absolute/path/to/resource pnpm dev`.

Compile and start the shared data runtime from the repository root:

```sh
python3 runtime/data/scripts/manage.py compile
python3 runtime/data/scripts/manage.py start
```
