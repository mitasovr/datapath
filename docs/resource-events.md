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

The Hacker News dashboard uses a shared
front-page snapshot. Install the optional runtime dependency once on the host
from the repository root before using this event type.

```sh
python3.12 -m venv .datapath-data/airbyte-env
.datapath-data/airbyte-env/bin/python -m pip install -r runtime/data/requirements-airbyte.txt
```

For another installation path set `DATAPATH_AIRBYTE_PYTHON` to the absolute
path of the environment's Python before starting Datapath. Install only
trusted resource projects. The runner has host network access. Filtering
custom components and passing a minimal environment do not sandbox a project.
Keep credentials out of events, which the queue persists.

### Named connections

Declare connectors and connections in the resource's `index.json`. This is
the [Hacker News example](../examples/ui-vega/.datapath/resources/dashboard/index.json).

```json
{
  "connectors": {
    "hacker_news": {"file": "connectors/hacker_news.yaml"}
  },
  "connections": {
    "front_page": {"connector": "hacker_news", "destination": "airbyte_runs"}
  }
}
```

A connector names a declarative Airbyte YAML file. Multiple connections
can reference it. Each destination is a table in the publishing resource's
own SQLite database. The compiler snapshots the declaration and its revision
with the event registry. The trusted backend packager includes only declared
connector files. No user parameters are supported yet. Do not put credentials
in a manifest. This version supports PyAirbyte declarative sources only.

The dashboard posts `{"type":"dashboard_refresh","feed":"front_page"}` to
the Form API. The server UUID identifies a single request. The SQLite view
publishes the following event, with payload encoded as JSON text.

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
The runner uses a temporary directory, an empty configuration and a 180 second
timeout. Freshly queued jobs use the pinned revision and load the most recent
committed checkpoint at execution time.

### Results and recovery

Create the destination as a persistent dbt table with `request_id TEXT PRIMARY KEY`,
`sync TEXT` (the connection name), `status TEXT`, `records TEXT` and `finished_at TEXT`.
See [airbyte_runs](../examples/ui-vega/.datapath/resources/dashboard/dbt/models/airbyte_runs.sql).
Its nullable legacy state column is retained for existing installations.
The runtime neither reads it nor populates it. The first run after migration
starts without a cursor and preserves older snapshots. A pending unversioned
request must be resubmitted. Completed requests keep their original receipts.

The instance's private `resource-events.sqlite` stores checkpoints by project,
resource and connection. STREAM messages replace the entry for one namespace
and stream. GLOBAL or LEGACY replaces the whole state. Payloads stay opaque.
Changing the connector name, YAML contents, destination table or database path
invalidates the previous checkpoint. A missing successful receipt also forces
a fresh read. Reusing an old request key cannot refresh the data.

The worker uses a single SQLite transaction across the resource
database and the attached queue database. Both must use rollback journals (DELETE,
PERSIST or TRUNCATE). A receipt makes replay safe after commit and before queue
acknowledgement. Persistence failures are retried after a delay. A failed
read produces a failed receipt and leaves the prior checkpoint unchanged.
The dashboard shows the last successful result until another succeeds.

The destination receives one JSON array per successful run. Single-stream
records are flat for compatibility. Multi-stream records carry `namespace`,
`stream` and `data`. Empty batches, duplicate primary keys within a stream
and invalid records fail the read. This is intended for small in-memory
batches. Incremental merging, scheduled runs and retention policies are
outside this contract. The example uses full refresh and emits a no-cursor
state. It reads one page of up to 100 Algolia front_page hits keyed by objectID.
