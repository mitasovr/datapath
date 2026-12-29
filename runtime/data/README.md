# Datapath data runtime

The runtime combines resource-owned Hasura subgraphs, serves SQLite and DuckDB collections and accepts typed form submissions. See [live REST tables](../../docs/duckdb-rest.md) for the Hacker News read path.

## Validate and start

Use the [application CLI](../cli/README.md) to supply the root, store,
working directory and port. The internal manager has no default state path.

```sh
mkdir -p .datapath-data/resource-store
datapath validate --resource examples/basic/.datapath/resources/uploader --resource-store .datapath-data/resource-store
datapath start --resource examples/basic/.datapath/resources/uploader --resource-store .datapath-data/resource-store \
  --work-dir .datapath-data/upload-example --instance uploads --port 8080 --base-path /
```

The command compiles the reachable packages, deploys dbt models, combines
resource subgraphs into one OpenDD document and starts the SQLite connector,
Form API, Hasura GraphQL Engine and frontend gateway. Applications declaring
DuckDB storage also start the DuckDB connector. It owns the managed application
file, serves read-only NDC queries and accepts authenticated journal appends.
Pass `--build-images` to rebuild local images or `--pull-images` to refresh
versioned images explicitly. Find the application and GraphQL under the
chosen mount at the requested port.

Every resource subgraph declares `graphql.scope`. The compiler namespaces resource-owned GraphQL root fields as `resource__scope__table`. For example, the `hacker_news` resource, `hackernews` scope, and `front_page` model expose `hacker_news__hackernews__front_page`. Generated GraphQL types use the same namespace with PascalCase segments. The [Hacker News query](../../examples/basic/.datapath/resources/hacker_news/graphql/front-page.graphql)
returns individual rows with `id`, `title`, `author`, `points`, `created_at`, `url`
and `is_read`. The latter comes from the dbt journal projection. Refreshing
the page issues a query without submitting a form.

## Stop or inspect

```sh
datapath status --instance uploads --json
datapath stop --instance uploads
```

## SQLite resource deployment

Install dbt Core with the SQLite adapter on the host that runs `datapath`.
The verified combination is dbt Core 1.11.17 and dbt-sqlite 1.10.0 on Python 3.12.
For example, create a Python virtual environment, then run
`python -m pip install dbt-core==1.11.17 dbt-sqlite==1.10.0` inside it.
Expose its `dbt` on PATH or set `DATAPATH_DBT` to the absolute executable.
User commands installed under `~/.local/bin` are also detected.
At startup the CLI runs dbt against each resource database before starting services.
The compiled configuration links to dbt sources in the selected packages.
