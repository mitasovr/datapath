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
