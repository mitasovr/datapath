# Datapath data runtime

The runtime combines resource-owned Hasura subgraphs, serves SQLite and DuckDB collections and accepts typed form submissions. See [live REST tables](../../docs/duckdb-rest.md) for the Hacker News read path.

## Compile configuration only

```sh
python3 runtime/data/scripts/manage.py compile
```

The low-level command defaults to `runtime/data/.runtime`. The public CLI passes
an instance directory outside the source project with `--state`.

## Start

```sh
python3 runtime/data/scripts/manage.py start
```

The command compiles all declared resources, deploys dbt models, combines
resource subgraphs into one OpenDD document and starts the SQLite connector,
Form API, Hasura GraphQL Engine and frontend gateway. Projects declaring DuckDB
storage also start the DuckDB connector. It owns the managed project file,
serves read-only NDC queries and accepts authenticated journal appends.
Existing installations require [offline migration](../../docs/duckdb-rest.md#offline-migration-and-recovery). Existing
images are reused by default, and Docker Compose fetches only missing images.
Pass `--build-images` to rebuild local images or `--pull-images` to refresh
versioned images explicitly.

The application is available at `http://127.0.0.1:3281/` and GraphQL at
`http://127.0.0.1:3281/graphql`.

Every resource subgraph declares `graphql.scope`. The compiler namespaces resource-owned GraphQL root fields as `resource__scope__table`. For example, the `hacker_news` resource, `hackernews` scope, and `front_page` model expose `hacker_news__hackernews__front_page`. Generated GraphQL types use the same namespace with PascalCase segments. The [Hacker News query](../../examples/basic/.datapath/resources/hacker_news/graphql/front-page.graphql)
returns individual rows with `id`, `title`, `author`, `points`, `created_at`, `url`
and `is_read`. The latter comes from the dbt journal projection. Refreshing
the page issues a query without submitting a form.

## Stop or inspect

```sh
python3 runtime/data/scripts/manage.py status
python3 runtime/data/scripts/manage.py stop
```

Pass another project explicitly with `--project /absolute/path/to/.datapath`.

## SQLite resource deployment

Install dbt Core with the SQLite adapter on the host that runs `datapath`.
The verified combination is dbt Core 1.11.17 and dbt-sqlite 1.10.0 on Python 3.12.
For example, create a Python virtual environment, then run
`python -m pip install dbt-core==1.11.17 dbt-sqlite==1.10.0` inside it.
Expose its `dbt` on PATH or set `DATAPATH_DBT` to the absolute executable.
User commands installed under `~/.local/bin` are also detected.
At startup the CLI runs dbt against each resource database before starting services.
The deployed dbt projects are part of the compiled snapshot.
