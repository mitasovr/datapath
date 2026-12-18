# Resource events and SQLite attachments

A SQLite resource can expose an event view by naming it in `eventSource` in
its `index.json`. The view returns `event`, `unique_key`, and `payload`.
`payload` is a JSON object encoded as text. Publish an event only when its
data is readable, and keep it visible so that polling can discover it.

The runtime records one event per source resource, event type, and unique key
in the instance's `resource-events.sqlite`. It dispatches new events to the
current subscribers and logs failures in `resource-events.log`. A failed dbt
run does not prevent other subscribers from running. There is no automatic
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

The Hacker News dashboard keeps its live Steampipe queries and adds a shared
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

1. The dashboard posts `{"type":"dashboard_refresh","feed":"front_page"}`
   to the Form API. The server UUID identifies one manual request.
2. The resource's persistent `resource_events` view emits `airbyte.sync`
   with that key and `{"sync":"front_page"}`. Keep requests visible until
   acknowledged. The optional `config` object supplies connector parameters.
3. The host poller serializes Airbyte jobs in one background worker per
   instance. It runs the compiled `dbt/airbyte/<sync>.yaml` with PyAirbyte
   in a temporary directory, with a 180 second subprocess timeout.
4. The resource provides the `airbyte_runs` table shown in
   [the dashboard](../examples/ui-vega/.datapath/resources/dashboard/dbt/models/airbyte_runs.sql).
   The worker commits the result, last protocol state and request key together.
   A replay checks this key before making another request. A failed read
   records a failed receipt. Another click creates a new request.
5. The dbt view `front_page` projects the newest request status and latest
   successful snapshot immediately. No dbt rebuild is needed per refresh.
   All tabs share that status. The UI polls GraphQL while waiting.

This contract targets small single-stream snapshots. The example requests
one page of up to 100 Algolia front_page hits, keyed by objectID. A read
stores the declared fields as a JSON array in memory before commit. Empty,
duplicate-key, invalid or failed reads keep the previous snapshot visible.
The example uses full refresh and emits a no-cursor state. Incremental
merging, multiple streams, arbitrary destination tables, scheduled runs
and snapshot retention policies are outside this contract.
