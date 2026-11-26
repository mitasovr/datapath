# Datapath data runtime

This directory contains the shared Hasura and Steampipe runtime. Resources do not contain Compose or Docker configuration. They declare plugins, connections, SQL preparation, and Hasura subgraphs; the compiler combines all project resources into one runtime input tree.

The default example uses the credential-free Hacker News Steampipe plugin.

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

The command creates local passwords on first use, compiles all declared resources,
starts one shared Steampipe service, creates SQL views, introspects them through
Hasura NDC PostgreSQL, combines resource subgraphs into one OpenDD document, and
starts Hasura GraphQL Engine and the production frontend gateway. Existing
images are reused by default, and Docker Compose fetches only missing images.
Pass `--build-images` to rebuild local images or `--pull-images` to refresh
versioned images explicitly.

The application is available at `http://127.0.0.1:3281/` and GraphQL at
`http://127.0.0.1:3281/graphql`.

Every resource subgraph declares `graphql.scope`. The compiler namespaces resource-owned GraphQL root fields as `resource__scope__table`. For example, the `dashboard` resource, `hackernews` scope, and `hackernews_top` model expose `dashboard__hackernews__hackernews_top`. Generated GraphQL types use the same namespace with PascalCase segments. Object fields such as `title` and `score` keep their source names.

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
