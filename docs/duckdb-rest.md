# Live REST tables for DuckDB

The Rust extension maps trusted REST manifests to DuckDB tables. Use it through
Datapath or load it in the DuckDB CLI.

## Datapath driver

Choose the source in a resource’s `index.json`. Publication uses the existing
Hasura model declarations. The compiler points the single DataConnectorLink at
the internal DuckDB service and gives it the declared collections and fields.

For live tables, declare [REST connections](#rest-connections) and a managed
DuckDB file with a dbt project. Mounts also work without user forms or Hasura.

For a **journal without REST**, declare a filename and a nonempty `dataTypes`
array. Include the dbt project and use the same journal macros as Hacker News.
Here is a resource fragment.

```json
{
  "storage": {"driver": "duckdb", "path": "notes.duckdb"},
  "dataTypes": [{"type": "note_event", "table": "note_events", "schema": "schemas/note.json"}]
}
```

### Project storage and ownership

Every managed DuckDB resource shares one project file. Its physical schema
is `dp_<resource_id>`, including for a resource named `main`. The compiler
reserves these names, the catalog name `project`, system namespaces and
each declared REST mount schema. Duplicate mount aliases fail compilation.
The managed `storage.path` filename identifies the legacy input during
migration. It no longer selects a separate writable file. A declaration
without forms or REST continues to select an existing read-only file.

The file is `<project-data>/.duckdb-<sha256(project-id)>/duckdb/project.duckdb`.
The digest uses the UTF-8 project ID. The project data root is the project's
resolved `data.path` or the system project data directory. A project instance
is identified by that root and project ID. Changing CLI launch names preserves
the binding. Use a distinct data root for each independent installation of the
same project, including distinct roots for private connection settings.
Per-resource overrides still locate legacy files, read-only files and grants.
Keep the project directory separate from every resource data mount.

Deploy producers before consumers in project manifest order. Trusted dbt
models can join schema-qualified published relations in the same file.
Use project-authorized bindings and public contracts. Do not hard-code
private peers in reusable packages. This storage change supplies no new
dependency resolver, Worker grant or GraphQL root. Read-only data packages
can bind the same immutable versioned file in multiple projects through
their existing read-only file declarations. They remain separate NDC sources.
They are neither copied into the managed file nor attached for dbt joins.

The [Hacker News resource](../examples/basic/.datapath/resources/hacker_news/index.json)
declares an exclusive [form type](../examples/basic/.datapath/resources/hacker_news/schemas/read.json).
The [dbt project](../examples/basic/.datapath/resources/hacker_news/dbt) uses
`profile: datapath_duckdb` and the local `datapath_browse` package.
Follow the [mandatory journal macro workflow](21-append-only-field-journals.md#required-approach-for-all-journaled-tables).
`datapath_table` preserves the sequence and the event table. `to_journal`
selects just the read flag. `wide` resolves that flag by event order.
`live_stories` selects from `hn.front_page`, mounted from the
[Algolia connector](../examples/basic/.datapath/resources/hacker_news/rest/algolia.json).
The instance suggests `hn.algolia.com`. It cannot contact this host until
you allow a test. Live queries require a separate activation.
`front_page` joins each current story with its latest user decision. Hasura
publishes this view for the feed and a separate [table browser model](131-table-browser.md#duckdb-providers)
for inspecting the five underlying relations. GraphQL metadata is declared by the author.
REST rows are never copied into the journal. Refresh and startup never write
events. The startup GraphQL probe uses limit zero and skips the external API.

### Offline migration and recovery

Upgrade the Form API and DuckDB connector images together. Build the new
connector image before migration. A previous image cannot produce the
required validation receipt. Keep the prior release and project manifest
available for recovery. Never run two instances over the same files.

1. Inventory managed resources and their original
   `<resource-data>/duckdb/<storage.path>` files. Resolve renamed resources
   and unmatched files explicitly. Preserve original IDs, bindings, dbt
   declarations, secrets and data. A file-only read-only database is excluded.
2. Disable automatic promotion, stop the bound instance and confirm
   `datapath status --instance "$INSTANCE" --json` reports `stopped`.
   Confirm all other writers are stopped. Recover any WAL with the prior
   engine before proceeding. Allow space for backups, staging and comparison
   copies of the combined file.
3. From the checkout, set `PROJECT` to the bound manifest directory,
   `STATE` to the existing instance state directory and `INSTANCE` to its
   CLI name. Use the same image namespace and version as for deployment.

```sh
python3 runtime/data/scripts/manage.py migrate-duckdb \
  --project "$PROJECT" --state "$STATE" --instance "$INSTANCE"
```

The command takes exclusive locks and saves verified copies beside the
managed directory under `migration/`. It stages the new file with the final
catalog name. The existing dbt macros create journal tables and projections.
The importer copies all event columns in insertion order, preserves the next
sequence value including gaps and rebuilds projections. It compares column
types, row contents, chronology and sequence positions, then binds derived
views offline. Unmapped tables, incompatible layouts, nonstandard sequences,
uncheckpointed files and changed inputs require manual reconciliation.
The command records source and destination digests in `migration/cutover.json`
before atomic replacement. An interrupted migration can be retried with the
same arguments. The command never replaces an unrecognized project file.

Before admitting writes, verify the expected journal counts, latest state
and next sequence positions. Retain the originals and backups. To revert an
unchanged cutover, keep the instance offline and run

```sh
python3 runtime/data/scripts/manage.py rollback-duckdb \
  --project "$PROJECT" --state "$STATE" --instance "$INSTANCE"
```

Rollback archives the combined file and leaves the original databases in
place for the prior release. A WAL, a changed source or a changed project
file blocks automatic rollback. Even a redeploy can change the file digest.
Preserve all versions, reconcile accepted events by UUID, timestamp, order
and sequence position, then verify the merged history before reverting.
Never discard the WAL or restore an older snapshot over new writes.

### Normal deployment and locking

The runtime runs each trusted dbt project in a network-disabled container.
Keep REST scans in views and perform field discovery only on local events.
The exclusive project lock covers the initial snapshot, all schema builds,
validation and a single atomic replacement. Validation compares peer objects
and protected rows after each build and binds active views again at the end.
Failed builds leave the active file intact. This check is for trusted backend
packages and does not sandbox arbitrary dbt code. Retained schema adoption
requires explicit reconciliation. A build stops if retained tables or views
would remain accessible without an active binding. Management uploads cannot automatically
attach a new owner to an existing project database.

The Rust `duckdb-connector` service runs for the lifetime of the runtime.
It links the pinned DuckDB shared library. During normal operation it alone
opens the managed database. The Form API and SQLite reader have no mount of
its dedicated `duckdb/` directory. Do not overlap that directory with any
other resource mount. With managed databases, the service runs as the host
operator's UID and GID. Allow that user to read the registry and credentials
and write the managed database directory. Projects with only read-only
DuckDB sources use the image default UID 65534.

Overlapping requests share one DuckDB instance for the project. Each
operation opens its own connection. NDC queries run in read-only transactions.
The service serializes journal submissions for that file. A slow REST scan
may see an earlier snapshot of the journal while an append commits. Read
again after confirmation. A successful write advances the cache revision
across all schemas so an earlier scan cannot repopulate the current cache.
Each NDC session receives only its owner's REST snapshot. A mount token
contains the owner schema, alias and table. A foreign or missing binding
cannot borrow credentials from another session.

The last operation closes the file while holding a shared maintenance lock.
Offline dbt deployment and backup take the exclusive lock. An operation
waits up to 5 seconds for read access or 31 seconds for journal access
during maintenance. Normal termination drains active requests before exit.
Backups require a closed, checkpointed file. Preserve the WAL after an
abnormal shutdown and recover the database before redeployment.

Rebuild both the Form API and DuckDB service images when upgrading.
See the [internal write contract](16-form-api.md#duckdb-contract-for-resource-authors).

For an existing read-only database file omit `dataTypes` and use this declaration.

```json
{"storage": {"driver": "duckdb", "path": "catalog.duckdb"}}
```

Put a closed, checkpointed database under the resource data root. The file
must be readable by the service user. The runtime mounts
only this file read-only for that resource. Each collection names a table or
view in the file. The reader disables external access for file queries.
The database stays outside the resource package.

The optional Compose service `duckdb-connector` runs for DuckDB projects. It
has no published port. Install only trusted backend packages and review every
connection. The runtime permits public HTTPS domains on port 443 only.
The server accepts projections, aliases, direct scalar equality, null tests,
logical combinations (and, or, not), multi-column ordering, limit and offset.
The registry must declare every column, including those used only for filters
or ordering. The service binds filter values as parameters. Nested fields,
relationship paths, variable sets, grouping and aggregates are unsupported.
Expose only the supported operations in each model's Hasura declaration. Four concurrent reads are allowed, with a 30 second
deadline and a 16 MiB DuckDB output limit per read. An oversized result fails.
Use SQLite for attachments, write checks and Airbyte syncs.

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
python3 -m venv target/dbt
target/dbt/bin/pip install dbt-core==1.11.17 dbt-duckdb==1.12.0 duckdb==2.0.1
export DATAPATH_DUCKDB_DBT="$PWD/target/dbt/bin/dbt"
python3 -m unittest discover -s tests -v
export REST_MANIFEST="$PWD/tests/fixtures/posts.yaml"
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

The [REST client](../runtime/duckdb-rest/src/http.rs) never follows HTTP
redirects, including redirects to the same host. A redirect could bypass
destination checks by pointing a validated URL at a different server.
Use the final endpoint directly. See the [OWASP SSRF Prevention Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Server_Side_Request_Forgery_Prevention_Cheat_Sheet.html).

## Standalone CLI examples

Choose one [manifest](../runtime/duckdb-rest/tests/fixtures) per process. Change the name passed
to `rest_scan` when switching examples. The tests use a local HTTP server with
fixed records. Live sources can change independently.

| Manifest | Table | Scope |
| --- | --- | --- |
| [posts.yaml](../runtime/duckdb-rest/tests/fixtures/posts.yaml) | posts | [JSONPlaceholder](https://jsonplaceholder.typicode.com/guide/) posts, optional userId filter and point lookup |
| [products.yaml](../runtime/duckdb-rest/tests/fixtures/products.yaml) | products | [DummyJSON](https://dummyjson.com/docs/products) products returned with limit=0 |
| [news.yaml](../runtime/duckdb-rest/tests/fixtures/news.yaml) | stories | [HN Algolia](https://hn.algolia.com/api) front page, one response with up to 100 hits |
| [pokemon.yaml](../runtime/duckdb-rest/tests/fixtures/pokemon.yaml) | pokemon | [PokéAPI](https://pokeapi.co/docs/v2) first 20 results |
| [objects.yaml](../runtime/duckdb-rest/tests/fixtures/objects.yaml) | objects | [restful-api.dev](https://restful-api.dev/) public objects, including optional nested color |

## Standalone CLI manifest contract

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
  For BIGINT columns, map one or more comparisons, for example
  `quantity: {eq: qty, gt: above, gte: min, lt: below, lte: max}`.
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
  requests. There is no persistent cursor, automatic catalog attachment or
  cancellation of an in-flight HTTP call.

## Credentials and caching

For standalone CLI tests, set `REST_SECRET_FILE` to a protected JSON file
containing `origin` and `token`. Use a canonical HTTPS origin without a
trailing slash. The CLI accepts `auth: {type: bearer}` or
`auth: {type: api_key, header: X-API-Key}` in its trusted manifest.
In Datapath enter the key only in the runtime setup dialog.

The optional top-level `cache_ttl_seconds` (0–3600, default 0) caches successful
SQL responses in the NDC process. Standalone scans always go to the API.
Entries expire on access and are discarded on restart. The reader keeps
up to 16 results of at most 1 MiB each. Keys include the resource, manifest,
SQL, credential digest when applicable and the managed file's identity,
size and change timestamps under the read lock. A WAL bypasses caching.
Use a TTL only where stale upstream data and time-dependent SQL are acceptable.
Hacker News leaves caching off.

## Request policy and pagination

The following example uses the native Rust reader. It requires no Airbyte
runtime. Configure the top-level options on a trusted REST manifest.

```yaml
base_url: https://api.example.com
requests_per_second: 5
retries: 2
tables:
  orders:
    columns:
      id: BIGINT
      quantity: BIGINT
    list:
      path: /orders
      records: data
      filters:
        quantity: {gte: min_quantity}
      pagination: {type: page, parameter: page, start: 1, size_parameter: limit, size: 50}
```

- The first request includes `page=1&limit=50`. Each full page advances the
  page number by one. For offsets use `type: offset` and `start: 0` and
  map `parameter` to the offset key. A full page advances by `size` records.
  The default start is zero. Both strategies require stable ordering.
  The default `stop: short` ends on fewer records than requested. With
  server-side size caps use `stop: empty` to continue until an empty
  page. Offsets advance by the actual row count. An exact multiple needs
  an extra empty page. Cursor mode remains available
  for providers with explicit continuation tokens.
- By default a GET has one attempt. Set `retries` from 0 to 5 to retry
  connection errors, incomplete transfers, timeouts and HTTP 408, 429, 500, 502, 503 or
  504 on the identical URL. A valid Retry-After (seconds or HTTP date)
  takes precedence. A wait above five seconds fails the scan. Absent or
  malformed hints use exponential backoff starting at 100 ms. Authentication
  errors, malformed bodies and decoding failures stop the scan.
- Optional positive integer `requests_per_second` spaces attempts including
  retries within **one scan**. Separate scans and processes have independent
  budgets. The NDC deadline still covers the entire query.
- SQL pushdown applies to predicates DuckDB exposes to the extension.
  The service applies filtering and ordering before pagination. REST pushdown depends on the manifest and DuckDB query plan.

## Infer columns from sample records

Pipe a local JSON array to `target/debug/query infer` or give the dotted
path to the array, for example `target/debug/query infer data.items < sample.json`.
The command takes up to 8 MiB and emits a JSON fragment usable in YAML.
It reads no network or credentials and never generates Hasura metadata.
Review the inferred columns before adding them to a manifest. Nested fields
use underscore aliases with explicit paths. Mixed numeric types widen to
DOUBLE when within the safe integer range. Oversized numbers, null-only fields, conflicting types, arrays and ambiguous aliases
require an explicit modeling choice. Sample coverage determines what can
be discovered. Bind and deployment still use fixed declared column types.

## Implementation

[The Rust service](../runtime/duckdb-rest/src/bin/query.rs) uses the
[embedded engine](../runtime/duckdb-rest/src/engine.rs) for reads and
parameterized journal appends. Its query adapter streams bounded JSON from
DuckDB chunks. Only the CLI examples and SDK tests require a CLI executable.
The standalone extension and packager are Rust programs. [build.rs](../runtime/duckdb-rest/build.rs)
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

## REST connections

Airbyte keeps its existing `connectors`
and `connections` fields and sync behavior. The REST fields below
describe live tables. They do not enable Airbyte sync in DuckDB.

### Resource index

Include `dbt/dbt_project.yml` and use the standard dbt build. The runtime
installs an offline hook in the temporary dbt project that creates the
mounted views before models run. Declare each connection once, under a
distinct schema. JSON connector files work with the standalone Python CLI.
YAML requires PyYAML as for Airbyte catalogs.

This `index.json` excerpt reuses one REST description for two connections.
Each mount exposes tables in a separate schema, giving `crm_north.orders`
and `crm_south.orders`. Resolve references only within the REST declarations.
Reject unknown references and conflicting table names before making requests.

```json
{
  "restConnectors": {
    "crm": { "file": "rest/crm.yaml" }
  },
  "restConnections": {
    "north": {
      "restConnector": "crm",
      "prefill": { "domain": "north.example.com" }
    },
    "south": {
      "restConnector": "crm",
      "prefill": { "domain": "south.example.com" }
    }
  },
  "storage": {
    "driver": "duckdb",
    "path": "sales.duckdb",
    "restMounts": [
      { "restConnection": "north", "schema": "crm_north" },
      { "restConnection": "south", "schema": "crm_south" }
    ]
  }
}
```

The runtime supplies the editable `domain` field. Optional `prefill` values
only initialize the form. They cannot supply secrets, grant access or replace
confirmed settings. Connections have separate credentials, approvals and caches
even when they share a domain.

### REST description

In `rest/crm.yaml`, the required `check` selects an existing operation.
This prevents a separate test endpoint from hiding the actual destination.
The runtime owns the test limits and permission controls.

```yaml
parameters:
  api_key: { type: secret, label: "API key", required: true }

auth:
  type: api_key
  header: X-API-Key
  parameter: api_key

check:
  table: orders
  operation: list

tables:
  orders:
    columns:
      id: BIGINT
      customer_id: BIGINT
      amount: DOUBLE
    list:
      path: /api/orders
      records: items
      filters:
        customer_id: {eq: customer_id}
```

Reject a connector that declares `domain`, `base_url`, another address
parameter or a way to construct an origin. Allow paths such as `/api/orders`
only under the HTTPS origin selected in the runtime. Reject absolute URLs,
authority-relative paths such as `//other.example` and host overrides.
Check the final destination before every request, including pagination.

### Test and activation

1. **Review locally.** Show the exact destination, method, path, headers,
   query and body in trusted runtime UI. Explain possible data transfers
   during later queries. For example, a SQL filter may send `customer_id`
   even though the setup request has no filter. Opening the form or
   installing a resource sends no request to the API.
2. **Allow one request.** After explicit consent for the displayed test,
   issue one real, uncached GET to the selected domain using the supplied
   credentials. No retries, redirects or subsequent pages. A second attempt
   requires fresh consent. SQL access stays disabled.
3. **Inspect the exchange.** Show the raw HTTP request and response, including
   status, headers and bodies, with secrets masked on both sides. Render as
   inert text. Keep the payloads out of persistent logs and journals. For
   this example require HTTP 200 and a JSON `items` array that decodes as
   orders. A redirect, timeout, invalid response or failed authorization
   blocks activation. A successful check only verifies the sampled operation.
4. **Activate separately.** Show the domain and all allowed operations and
   outbound fields. Require explicit approval for ongoing access after
   a successful test. Bind approval to the resource, connection and tested
   configuration. Changing the domain, credentials or allowed operations
   invalidates the result and requires a new test and approval. Revocation
   blocks further requests.

Setup is owned by the runtime. Neither Form API submissions nor resource
SQL can authorize network access. The resource worker receives no setup
tickets, HTTP exchanges or API keys. Approval permits data transmission.
Review the resource and connector before enabling access. A successful
test cannot verify how a remote operator uses the data.

### Where connection settings live

For projects with REST mounts, the gateway forwards the host's setup requests
to a separate Rust service, `rest-setup`. It shares the DuckDB container image
and runs a different executable. It has no published port or database mount.
The runtime UI posts to `/api/rest-connections` on its own origin. The
endpoint requires `Content-Type: application/json` and accepts
`Sec-Fetch-Site` only when absent or equal to `same-origin`. It does not
check the publication host, origin or port. ResourceWorkers cannot call it.

These request checks do not authenticate users. Clients outside the browser
can omit Fetch Metadata. Keep the local gateway bound to loopback. For remote
access, use a trusted HTTPS proxy that restricts hosts, authenticates every
request including the setup endpoint and disallows cross-origin requests.
Anyone with access to that endpoint can manage shared connections. The
gateway strips browser credentials before forwarding requests to the setup
service. Outbound REST domain approval remains mandatory.
Host processes running as the operator can still read operator-owned files.

Activation replaces one file per connection in the resource data root.
For Hacker News, `rest-connections/algolia.json` stores the approved HTTPS origin,
connector revision, a random activation identifier and the optional credential.
**Credentials are plaintext.** Keep the directory private (0700) and each
file owner-readable and writable only (0600). The setup service owns writes.
DuckDB gets a read-only mount. The database, dbt deployment, Form API, Hasura,
resource bundle and database backup contain no copy of this configuration.
Pending tests expire in memory after five minutes. There is no approval log.

Keep data roots outside all resource packages and runtime directories.
The `rest-connections` directory is reserved. Before reusing a data root for
SQLite, revoke access and move the directory outside all mounted paths.
Restoring the same binding and matching permission file restores access.
Changing the connector definition requires a new test. A prefill change alone
does not override the approved domain. Revoke removes the file. New scans,
pages and retries check the current grant. A request already sent cannot be
recalled. The response cache uses a fresh identity after each activation.
The client rejects responses containing the literal credential or its common
JSON and query encodings. This check cannot detect every transformation by
an untrusted server.
