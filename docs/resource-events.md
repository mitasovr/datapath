# Resource events and SQLite attachments

A SQLite resource can expose an event view by naming it in `eventSource` in
its `index.json`. The view returns `event`, `unique_key`, and `payload`.
`payload` is a JSON object encoded as text. Publish an event only when its
data is readable, and keep it visible so that polling can discover it.

The runtime records one event per source resource, event type, and unique key
in the instance's `resource-events.sqlite`. It dispatches new events to the
current subscribers and logs failures in `resource-events.log`. A failed dbt
run does not prevent other subscribers from running. For file.ready there is no automatic
retry or historical event dispatch to newly installed resources.

A consumer declares its dependencies and selector in its own `index.json`:

```json
{
  "storage": {
    "driver": "sqlite",
    "path": "personal-budget.sqlite",
    "attachments": ["uploader"]
  },
  "triggers": [
    {"event": "file.ready", "action": "dbt", "attributes": {"select": "tag:upload+"}}
  ]
}
```

This example runs `dbt build --select tag:upload+`. Models can read the
`event`, `source_resource`, `unique_key`, and `payload` dbt variables.
An attachment is read-only and available to dbt as `uploader.<table>`.
Views in a file intended for attachment should use unqualified references to
relations within that file, for example `{{ ref('uploaded_files').identifier }}`.
A stored `main.` qualifier can make a view invalid when that file is opened
under another name. A consumer that reads an attached database can
materialize the result locally, or use an ephemeral model to embed the query
in a downstream materialization.

The uploader form submits `type=uploader_file` with a multipart `file`.
The Form API includes a SHA-256 digest of the original bytes at `file.meta.sha256`.
Identical bytes keep the same key even when the file is renamed. The uploader
rejects duplicate uploads and publishes `file.ready` for persisted files.
Personal Budget scans the uploader history and appends newly recognized iCard
XLS statements, transaction field events, and account events using stable
keys. A newly added consumer can process historical files on the next event.

## Personal Budget banking models

Organize models under `personal_budget/dbt/models/banking` by bank, statement format,
and block. Apply the same naming and dependency rules to each block.

```text
banking/
  <bank>/
    <bank>_<block>.sql
    statements/
      <statement_type>/
        <bank>_<statement_type>_blocks.sql
        blocks/
          <block>/
            <models that extract and unpack this block>
        <bank>_<statement_type>_<block>.sql
```

1. **Statement storage.** Add `<bank>_<statement_type>_blocks` when the format needs
   to persist extracted blocks passed in a dbt variable. The iCard monthly PDF
   uses this model. The iCard XLS already stores worksheet rows and reads them
   directly.
2. **Block extraction.** Keep extraction declarations, schemas, and unpacking
   models in `blocks/<block>/`. Their output retains the structure of the source
   block and includes the upload ID and fields derived during unpacking. Block
   models depend on the input file data or persisted blocks.
3. **Statement-level models.** Put one model per block at the root of its
   statement format. It reads the unpacked blocks, performs format-specific
   enrichment, and emits field journal events. For iCard, the transaction model
   joins data from other blocks on `upload_id`. The monthly PDF adds
   `holder_name`, `iban`, and `account_number`. The XLS adds `holder_name`.
   Other banks define their own enrichment rules.
4. **Bank-level models.** Put one union model per block directly under
   `banking/<bank>/`. It reads the statement-level journal models for its block
   using `ref()`. For example, `icard_transactions` combines
   `icard_monthly_pdf_transactions` and `icard_xls_transactions`. Keep models
   shared across banks and their supporting folders directly under
   `personal_budget/dbt/models/`. They consume the bank-level journals.

Dependencies flow from unpacked blocks through statement-level journals to
bank-level unions. A model under `blocks/` does not reference its statement-level
journal. Use the same layout for other blocks as their journals are added or moved.

## Manual Airbyte snapshots

Install the optional runtime dependency once on the host from the repository
root before using YAML or packaged Airbyte CDK sources. Live DuckDB REST
resources do not use this runner.

```sh
python3.12 -m venv .datapath-data/airbyte-env
.datapath-data/airbyte-env/bin/python -m pip install -r runtime/data/requirements-airbyte.txt
```

For another installation path set `DATAPATH_AIRBYTE_PYTHON` to the absolute
path of the environment's Python before starting Datapath. This also applies
when launching from a separate Git worktree. The default is relative to the
checkout containing the event worker, even with custom storage roots.
Before launching from that worktree, export the path to the installed interpreter
and check it with `"$DATAPATH_AIRBYTE_PYTHON" -I -c 'import airbyte'`.
A healthy gateway does not prove that the event worker can launch a connector.
After a failure, inspect `resource-events.log` for the first exception. Once the
environment is corrected, submit a fresh refresh through the resource form and
verify the matching request ID and success status through GraphQL. Install only
trusted resource projects. The runner has host network access. Filtering
custom components and passing a minimal environment do not sandbox a project.
Keep credentials out of events, which the queue persists.

### Python source registry

The instance owner installs trusted Python Airbyte console scripts. The
[Python sources](../connectors/) are independent packages. Build both wheels
from the repository root with the shared PyAirbyte environment installed.
When upgrading an instance with a legacy SQLite entry, install its replacement
first. This also restores access to the registry for other commands.

```sh
work=$(mktemp -d)
cp -R connectors/source-sqlite connectors/source-codex "$work/"
.datapath-data/airbyte-env/bin/python -m pip wheel --no-deps "$work/source-sqlite" "$work/source-codex" -w "$work"
datapath connectors install source-sqlite --instance local --wheel "$work/datapath_source_sqlite-1.1.0-py3-none-any.whl"
datapath connectors install source-codex --instance local --wheel "$work/source_codex-0.9.0-py3-none-any.whl"
datapath connectors list --instance local --json
```

Run the connector tests from the repository root. The SQLite integration tests
also exercise the Datapath registry, queue and PyAirbyte runner.

```sh
PYTHONPATH=connectors/source-sqlite .datapath-data/airbyte-env/bin/python -m unittest discover -s connectors/source-sqlite/tests
python3.12 -m venv "$work/codex-tests"
"$work/codex-tests/bin/python" -m pip install "$work/source_codex-0.9.0-py3-none-any.whl"
"$work/codex-tests/bin/python" -m unittest discover -s connectors/source-codex/tests
```

For multiple PyPI sources, keep a trusted JSON file outside the resource project.
Replace the illustrative package, version and script with a reviewed distribution.

```json
{
  "source-example": {
    "provider": "pypi",
    "package": "example-airbyte-source",
    "version": "1.2.3",
    "entrypoint": "source-example"
  }
}
```

```sh
datapath connectors apply sources.json --instance local
# Equivalent single-package install or a local wheel
datapath connectors install source-example --package example-airbyte-source --version 1.2.3 --instance local
datapath connectors install source-example --wheel ./example_airbyte_source-1.2.3-py3-none-any.whl --instance local
```

The package and console script default to the source ID. Use a lowercase
`source-...` ID and script. The installer uses Python 3.12 when available
or the CLI interpreter, with an optional `--python` override. It creates a
separate venv for each installation, runs pip check, checks the distribution
version and script metadata, then runs Airbyte `spec`. Only a successful batch
replaces the generated instance `connectors.json`. Apply keeps unlisted
sources and reuses matching installs. Wheel installs always create a fresh
environment. Previous environments remain on disk for running jobs.

During installation Datapath reads an optional `x-datapath` object from
`spec.connectionSpecification` and stores it in the instance registry.
Only the installed package supplies these settings.

- `fileInputs` lists top-level file parameters. The worker expands `~/` before
  switching to a temporary home and rejects paths overlapping its write targets.
- `defaultNamespace` allows a configured namespace for unqualified discovered streams.
- `requireStreamState` requires a fresh STREAM checkpoint per configured stream.

A resource selects an installed ID with `{"type":"source-example"}` in
its connectors map and supplies config and configuredCatalog as usual.
Offline validation checks declaration structure. The package checks source-specific rules during sync. Missing installs fail at
sync time. Jobs never install packages. Changing the active environment
invalidates queued revisions and starts new syncs without the old checkpoint.
YAML sources continue to use the shared PyAirbyte environment.

Install only trusted packages and dependencies. A venv separates Python
dependencies. Installation and execution run with host user privileges.
Any trusted resource in the instance can use an installed source and supply
its configuration. Review the source's file, command and network capabilities
before enabling it. The version pin covers the direct distribution only.

### Named connections

Declare connectors and connections in the resource’s `index.json`. This
example uses the [Airbyte test fixture](../runtime/data/tests/fixtures/airbyte/index.json).

```json
{
  "connectors": {
    "hacker_news": {"file": "connectors/hacker_news.yaml"}
  },
  "connections": {
    "front_page": {
      "connector": "hacker_news",
      "configuredCatalog": "catalogs/front_page.json",
      "destination": "airbyte_runs"
    }
  }
}
```

Every connection requires a `configuredCatalog` file in the
[ConfiguredAirbyteCatalog format](https://docs.airbyte.com/platform/understanding-airbyte/airbyte-protocol).
Replace the old SQLite `catalog` field with `configuredCatalog`. YAML sources
also require an explicit selection. Use JSON with the standalone CLI, or
install PyYAML for both validation and compilation to use YAML catalogs.
The compiler includes the catalog contents in the connection revision.

For both source types, PyAirbyte discovers the available streams at execution time.
The runner checks selected stream identities, sync modes and top-level fields
against discovery. It passes the configured catalog to `read`, validates the
source rows and primary keys, then validates and stores the projected fields.
Use `append` for the snapshot destination. The
[test catalog](../runtime/data/tests/fixtures/airbyte/catalogs/front_page.json)
selects `stories` with `full_refresh`. The YAML source defines the API
request and the `objectID` primary key.

The example names a declarative Airbyte YAML file. Multiple connections
can reference it. Each destination is a table in the publishing resource's
own SQLite database. The compiler snapshots the declaration and its revision
with the event registry. The trusted backend packager includes only declared
connector and catalog files. Keep credentials out of manifests.

An event-producing resource can publish the following event through its
SQLite view, with the payload encoded as JSON text and a unique request ID.

```json
{
  "event": "airbyte.sync",
  "unique_key": "request-uuid",
  "payload": {"connection": "front_page"}
}
```

Only the connection name can appear in the payload. Unknown names, duplicate
fields, extra parameters, inline manifests, destination overrides and caller
state are rejected. A request never expands to other connections. Jobs for
one connection run in queue order. Up to four connections can run concurrently.
The PyAirbyte runner uses a private temporary directory and a 180 second
timeout. The connector registry is offline while YAML HTTP requests still use
the network. Freshly queued jobs use the pinned revision and load the most
recent committed checkpoint at execution time.

### Connection parameters

Set an optional JSON object under `connections.<name>.config` in the resource's
`index.json`. Both YAML and packaged sources use this object by default.
Defaults are distributed with the resource and included in compiled files.
Never put passwords, tokens or other secrets in resource defaults. Installing
a trusted backend resource can give it read access to any supported SQLite
file accessible to the host account. Review paths and catalogs before use.

### Interactive connection setup

Both sources describe fields with Airbyte JSON Schema. Packaged SQLite exposes
`connectionSpecification` through its CDK spec. A declarative source uses
`spec.connection_specification` in YAML, for example

```yaml
spec:
  type: Spec
  connection_specification:
    type: object
    required: [api_key]
    properties:
      api_key:
        type: string
        title: API key
        minLength: 1
        airbyte_secret: true
```

Use the connector's `check` to exercise credentials against a representative
stream. A passing check cannot guarantee every selected stream will read.
See [Airbyte's specification reference](https://docs.airbyte.com/platform/connector-development/connector-specification-reference).

The worker reads packaged connector schemas from the installed executable.
With the Airbyte environment installed the compiler extracts YAML schemas and
validates empty and declared configurations. Offline projects compiled
without that environment fall back to runtime inspection for YAML.
The running event worker inspects effective configuration before a read.
A complete config, including an empty object for a parameterless source,
requires no interaction. For missing required values, the request stays
pending without occupying a read slot. After a successful form submission the host
signals the worker without forwarding form data. The worker also scans
every two seconds to pick up writes from other clients. The shell keeps a
long-poll request open on a loopback endpoint outside ResourceWorker.
Changes to the active prompt release the request immediately. It displays one request at a time
across the instance. Open the runtime on localhost or 127.0.0.1. The form starts with
the public values declared in `connections.<name>.config`, including nested
values. Edit these fields to supply a complete replacement config. The
local setup API requires no owner code. Anyone with local access can submit
a pending setup. Existing private values are never sent back to the browser.

**Validate & Save** validates the schema and invokes PyAirbyte `source.check()`.
For SQLite this opens and inspects the database. For a declarative
`CheckStream` this makes a real source request. Failed checks leave the
form open for another attempt. On success the worker saves the private
override, pins the new revision and resumes the original request. Cancel,
Escape or 15 minutes without a response for the active prompt produce
a failed receipt. Closing a tab alone leaves the prompt available until
timeout. The form supports JSON Schema choices, arrays and nested values,
ordering, hidden fields and multiline input. Passwords and other secret
inputs are visible as plain text while editing. The form does not
implement Airbyte's hosted OAuth flow or all presentation hints.

### Private connection settings

The instance owner can replace the entire default object for a connection in
`connections.json` next to `resource-events.sqlite`. On macOS the default
local path is `~/Library/Application Support/Datapath/instances/local/connections.json`.
Keep it private (mode 0600) and outside the project. Keys are project ID,
resource ID and connection name, respectively. Each leaf holds only `config`,
a JSON object in the connector's own format.

```json
{
  "project": {
    "news": {
      "feed": {"config": {"path": "/absolute/canonical/path/to/source.db"}}
    }
  }
}
```

An explicit private entry wins, including an empty `config`. No keys are
merged. Without an override the runner uses the resource default, then
`{}` if omitted. Removing an override reactivates the default. The runtime
checks input files for overlap with write targets and pins a digest of the
effective parameters at enqueue time. Changes invalidate pending reads and
prior checkpoints. Submit a new request after changes. Private overrides
are reloaded for each request. Redeploy resource changes as usual.

Only configure trusted resources. The resource controls the connector, the
configured catalog and the destination. Review resource changes before running
them because a replacement connector under the same name receives the same
parameters. For SQLite, providing the path authorizes reads of every supported
table and column. The resource can expand its selection without a settings edit.

### Read-only SQLite source

The [source-sqlite package](../connectors/source-sqlite/source_sqlite/source.py)
implements Airbyte Python CDK's `Source` interface. PyAirbyte launches its
local executable from the [trusted registry](../runtime/connectors/__init__.py).
The source ID is the only connector selection a resource can make. It cannot
provide executable paths, package URLs, commands or installation arguments.

- `spec` requires only the absolute database path.
- `check` opens the source read-only and verifies that its schema can be read.
- `discover` lists compatible ordinary tables and stored columns. Column types reflect
  SQLite declarations. The configured catalog validates actual values.
- `read` checks the requested projection in the read transaction, emits Airbyte records,
  and finishes with a fresh STREAM state for each table. The runner rejects
  a partial snapshot even when an old checkpoint exists.

A resource declares the connector once and gives each
connection a [ConfiguredAirbyteCatalog](https://docs.airbyte.com/platform/understanding-airbyte/airbyte-protocol)
file. For example, include these fields in `index.json`:

```json
{
  "connectors": {
    "local_items": {"type": "source-sqlite"}
  },
  "connections": {
    "feed": {
      "connector": "local_items",
      "configuredCatalog": "catalogs/feed.json",
      "destination": "runs"
    }
  }
}
```

Example contents of `catalogs/feed.json`:

```json
{
  "streams": [
    {
      "stream": {
        "name": "items",
        "supported_sync_modes": ["full_refresh"],
        "json_schema": {
          "type": "object",
          "properties": {
            "id": {"type": "integer"},
            "title": {"type": ["string", "null"]}
          }
        }
      },
      "sync_mode": "full_refresh",
      "destination_sync_mode": "append"
    },
    {
      "stream": {
        "name": "tags",
        "supported_sync_modes": ["full_refresh"],
        "json_schema": {
          "type": "object",
          "properties": {
            "item_id": {"type": "integer"},
            "label": {"type": "string"}
          }
        }
      },
      "sync_mode": "full_refresh",
      "destination_sync_mode": "append"
    }
  ]
}
```

This subset supports full refresh with one appended snapshot per request.
Each stream names a distinct ordinary table. Omit the namespace or use
`main`. List the stored columns in `json_schema.properties`. Supported
types are string, integer, number, boolean (SQLite 0 or 1), null and unions
of those types. Unsupported options, duplicate stream names, views, virtual
tables and generated columns are rejected. Table and column names start with
a lowercase letter and contain lowercase letters, digits and underscores.

Create the destination as described below. Publish an `airbyte.sync` event
with payload `{"connection":"feed"}`. Events cannot supply paths or parameters.
Set `config.path` to an absolute path or a path starting with `~/`, expanded
against the host user's home before starting the isolated worker. Choose a
separate file without symlinks. SQL and SQLite URI parameters are unsupported.
For an older installation, move the path into the new connection's `config`
object. Remove the old stream list and destination from the instance settings.
The resource already declares both. The old SQLite-specific file is no longer read.

The connector opens an existing database with `mode=ro`, `query_only=ON` and
`trusted_schema=OFF` and reads a single transaction including committed WAL
data. SQLite can create or update WAL coordination files (`-wal`, `-shm`) in a
writable directory. For filesystem-level write isolation use a read-only
mount with the required readable WAL sidecars already present.

All streams share a read transaction. Each has a no-cursor STREAM checkpoint,
including empty streams. A failure in any stream discards the entire run.
The combined snapshot limit
is 100,000 rows and 16,000,000 bytes of JSON, with SQLite's length limit set
to 8,000,000 bytes. Oversize, entirely empty or non-JSON results (including BLOBs)
fail the whole request and preserve the previous checkpoint.

### Results and recovery

Create the destination as a persistent dbt table with `request_id TEXT PRIMARY KEY`,
`sync TEXT` (the connection name), `status TEXT`, `records TEXT` and `finished_at TEXT`.
Its nullable legacy state column is retained for existing installations.
The runtime neither reads it nor populates it. The first run after migration
starts without a cursor and preserves older snapshots. A pending unversioned
request must be resubmitted. Completed requests keep their original receipts.

The instance's private `resource-events.sqlite` stores checkpoints by project,
resource and connection. STREAM messages replace the entry for one namespace
and stream. GLOBAL or LEGACY replaces the whole state. Payloads stay opaque.
Changing the connector name, manifest, catalog, destination table or database path
invalidates the previous checkpoint. A missing successful receipt also forces
a fresh read. Reusing an old request key cannot refresh the data.

The worker uses a single SQLite transaction across the resource
database and the attached queue database. Both must use rollback journals (DELETE,
PERSIST or TRUNCATE). A receipt makes replay safe after commit and before queue
acknowledgement. Persistence failures are retried after a delay. A failed
read produces a failed receipt and leaves the prior checkpoint unchanged.

The destination receives one JSON array per successful run. Single-stream
records are flat for compatibility. Multi-stream records carry `namespace`,
`stream` and `data`. Empty batches, duplicate primary keys within a stream
and invalid records fail the read. This is intended for small in-memory
batches. Incremental merging, scheduled runs and retention policies are
outside this contract.

### Local Codex sessions

The [Codex resource](../examples/ui-vega/.datapath/resources/codex/index.json) uses one
`codex` connection to `source-codex`. Its [configured catalog](../examples/ui-vega/.datapath/resources/codex/catalogs/codex.json)
combines full snapshots with incremental session history. **Refresh** saves
conversations and activity in the local database. Opening a session reads
the saved data through GraphQL. Review [configuration and privacy](source-codex.md)
before enabling the resource.
