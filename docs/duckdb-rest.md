# Live REST tables for DuckDB

The Rust extension maps trusted REST manifests to DuckDB tables. Use it through
Datapath or load it in the DuckDB CLI.

## Datapath driver

Choose the source in a resource’s `index.json`. Both examples use the existing
Hasura model declarations. The compiler points the single DataConnectorLink at
the internal DuckDB reader and gives it the declared collections and fields.

For a live table use this declaration.

```json
{"storage": {"driver": "duckdb", "manifest": "rest.yaml"}}
```

The [Hacker News resource](../examples/ui-vega/.datapath/resources/dashboard/index.json)
uses [rest.yaml](../examples/ui-vega/.datapath/resources/dashboard/rest.yaml).
Its NDC collection name matches the YAML table `front_page`. Opening the page or
refreshing runs a read in an in-memory DuckDB process. The source returns one
Algolia front page of up to 100 stories. No Airbyte installation, SQLite table,
dbt model or refresh form is required. The table, chart and NEW markers share
one response in browser memory. Reloading clears arrival history. The startup
probe requests zero rows so the runtime can start while Algolia is offline.

For an existing database file use this declaration.

```json
{"storage": {"driver": "duckdb", "path": "catalog.duckdb"}}
```

Put a closed, checkpointed database under the resource data root. The file
must be readable by the container user (UID 65534 on Linux). The runtime mounts
only this file read-only for that resource. Each collection names a table or
view in the file. The reader disables external access for file queries.
The database stays outside the resource package.

The optional Compose service `duckdb-connector` runs for DuckDB projects. It
has no published port. Install only trusted backend packages and review every
URL. The REST reader can make outbound requests, including to internal hosts.
The server accepts column projections, aliases, limit and offset. Other query
operators are unsupported. Four concurrent reads are allowed, with a 30 second
deadline and a 16 MiB DuckDB output limit per read. An oversized result fails.
Use SQLite for Form API writes, attachments, dbt and Airbyte syncs.

Rebuild the images from source when adding the driver for the first time.
Existing SQLite data is left on disk. A managed upload cannot remove existing
SQLite storage. Use the source deployment path for this migration.

## Build and run

Tested on macOS arm64 with Rust, Cargo, libclang for bindgen, Python 3 for the
integration tests, and the [DuckDB 2.0.1 release](https://github.com/duckdb/duckdb/releases/tag/v2.0.1).
The C API v2 is unstable. The build checks both the CLI version and header hashes.
From the repository root on Apple Silicon, run the following in a trusted shell.

```sh
cd runtime/duckdb-rest
export DUCKDB_INCLUDE="$PWD/target/sdk"
export DUCKDB="$DUCKDB_INCLUDE/duckdb"
mkdir -p "$DUCKDB_INCLUDE"
release=https://github.com/duckdb/duckdb/releases/download/v2.0.1
for asset in cli shared-libs; do
  curl -fSL "$release/duckdb-$asset-osx-arm64.tar.gz" -o "$DUCKDB_INCLUDE/$asset.tar.gz"
  tar -xzf "$DUCKDB_INCLUDE/$asset.tar.gz" -C "$DUCKDB_INCLUDE"
done
export LIBCLANG_PATH="$(xcode-select -p)/Toolchains/XcodeDefault.xctoolchain/usr/lib"
cargo build --locked
./target/debug/package
cargo test --locked
python3 -m unittest discover -s tests -v
export REST_MANIFEST="$PWD/../../examples/duckdb-rest/posts.yaml"
"$DUCKDB" -init /dev/null -unsigned -c "
  LOAD '$PWD/target/rest.duckdb_extension';
  CREATE TEMP VIEW posts AS FROM rest_scan('posts');
  SELECT id, title FROM posts WHERE user_id = 1 ORDER BY id LIMIT 3;
"
```

Only use unsigned extensions you built and trust. Use this prototype in a local
process with trusted users, SQL and manifests. Rust reads the file named by
`REST_MANIFEST` at bind time and makes network requests outside the DuckDB filesystem
and network permission system. A SQL filter on a mapped column may send its value
to the configured endpoint. Do not put credentials in the manifest or URLs.

## Examples

Choose one [manifest](../examples/duckdb-rest) per process. Change the name passed
to `rest_scan` when switching examples. The tests use a local HTTP server with
fixed records. Live sources can change independently.

| Manifest | Table | Scope |
| --- | --- | --- |
| [posts.yaml](../examples/duckdb-rest/posts.yaml) | posts | [JSONPlaceholder](https://jsonplaceholder.typicode.com/guide/) posts, optional userId filter and point lookup |
| [products.yaml](../examples/duckdb-rest/products.yaml) | products | [DummyJSON](https://dummyjson.com/docs/products) products returned with limit=0 |
| [news.yaml](../examples/duckdb-rest/news.yaml) | stories | [HN Algolia](https://hn.algolia.com/api) front page, one response with up to 100 hits |
| [pokemon.yaml](../examples/duckdb-rest/pokemon.yaml) | pokemon | [PokéAPI](https://pokeapi.co/docs/v2) first 20 results |
| [objects.yaml](../examples/duckdb-rest/objects.yaml) | objects | [restful-api.dev](https://restful-api.dev/) public objects, including optional nested color |

## Manifest contract

```yaml
base_url: https://api.example.com/v1
tables:
  orders:
    columns:
      id: BIGINT
      status: VARCHAR
      customer: {type: VARCHAR, path: customer.name}
      amount: DOUBLE
      paid: BOOLEAN
    list:
      path: /orders
      records: data
      filters:
        status: {eq: state}
      pagination: {parameter: after, next: meta.next}
    get:
      path: /orders/{id}
      records: data
      not_found: 404
```

- Paths starting with a slash append to the base URL, preserving its prefix.
  `records` selects a dot-separated path in a JSON object and defaults to the root.
  List results must be arrays of objects. Detail results must be a single object.
  Missing or null fields yield SQL NULL. Incompatible values fail the query.
  The four types above are supported. DOUBLE is approximate.
- Declare `get` only when the endpoint returns the same row as filtering this exact
  list by a unique BIGINT `id`. Every list record must then have an ID.
  The returned detail ID must match. Only explicit `not_found: 404` maps a detail
  404 to no rows. A front-page list, for example, cannot use a global item lookup.
- DuckDB can offer top-level BIGINT and VARCHAR equality comparisons as hints.
  A mapped filter must never exclude matching rows. DuckDB checks all predicates
  again, including ones sent over HTTP. Unsupported expressions run locally.
  SQL LIMIT and ordering are local. A scan may read more pages than the result size.
- Without pagination, one response defines the whole table. With cursor pagination,
  the first request omits the cursor. Every page supplies a nonempty string at
  `meta.next` or explicit null to finish. The next request retains the filters and
  appends the URL-encoded token as `after`. Empty pages can continue. A missing,
  malformed or repeated cursor fails the scan. Each new scan starts over.
- Limits per scan are 100 pages, 8 MiB per response and 15 seconds per HTTP request.
  Only HTTP 200 is accepted apart from the configured detail exception. Redirects
  are disabled. The connector assumes the source reports errors through HTTP status
  and follows the declared response shape. It provides no snapshot isolation across
  requests. There is no authentication, retry, shared rate limiter, cache, persistent
  cursor, automatic catalog attachment or cancellation of an in-flight HTTP call.

## Implementation

The extension and packager are Rust programs. [build.rs](../runtime/duckdb-rest/build.rs)
checks the official DuckDB 2.0.1 header hashes and uses bindgen to generate the
C API v2 function table. The [adapter](../runtime/duckdb-rest/src/ffi.rs) exports
`rest_init_c_api_v2` from the Cargo cdylib, registers the function, reads
expression nodes and fills DuckDB vectors. [The scan implementation](../runtime/duckdb-rest/src/lib.rs)
validates YAML, builds requests and decodes records one page at a time.
The [packager](../runtime/duckdb-rest/src/bin/package.rs) copies the built cdylib
and appends the unsigned DuckDB metadata. Run `cargo build --locked` before
packaging after every code change. The Rust integration test checks the packaged
bytes and loads the extension in the CLI.

Scans are single-threaded and decode all declared columns. The adapter passes
validated values as text for DuckDB conversion. Benchmark before large scans.
