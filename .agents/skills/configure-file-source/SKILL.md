---
name: configure-file-source
description: Configure a Datapath resource to accept CSV, TSV, XLS, XLSX or native-text PDF samples through the synchronous Form API. Use when defining or repairing an upload data type, its schema and receiving table.
---

# Configure a file upload

Identify the target resource, the supplied samples and the intended multipart field names. For live verification, use the selected instance and its bound project. A successful POST writes data. Use synthetic fixtures for repeatable checks and keep sensitive file contents out of logs and committed fixtures.

## Describe the parsed POST

Inspect representative files using the same parser as Form API. For an unfamiliar shape, exercise the shared parser with a fixture in repository test infrastructure. The [HTTP implementation](../../../runtime/rust/datapath-form-api/src/lib.rs) defines the envelope around the parser output; the [HTTP tests](../../../runtime/rust/datapath-form-api/tests/http_api.rs) show complete multipart requests.

Design the schema against the whole flat object after parsing. Text parts remain strings. Each named file part becomes a property with its original name. For example, a CSV uploaded under `items` alongside a text field `title` produces this object before validation:

```json
{
  "title": "Office supplies",
  "items": {
    "meta": {"fileName": "stock.csv", "mediaType": "text/csv"},
    "tables": [{"name": "", "columns": ["SKU", "Count"], "rows": [["P1", "3"]]}]
  }
}
```

XLS and XLSX use the same table structure and may carry typed cells. TSV uses the delimited table structure. Native-text PDF yields `{meta, layout}`. Two different file field names produce two properties. One file under a name yields one object; several under the same name yield an ordered array of file objects.

## Declare the data type and storage

1. In the resource's `index.json`, add a `dataTypes` entry with `type`, `schema` and `table`. Reuse an existing entry when its schema already describes the input. The [Uploader resource](../../../examples/ui-vega/.datapath/resources/uploader/index.json) is a working example.
2. Write a Draft 2020-12 object schema for the text fields and file envelopes. Constrain the parts that identify this resource's data, such as required sheet headers, row shapes or PDF layout properties. For a field accepting one or several files, declare its top-level property type as `["object", "array"]` and constrain both alternatives. For a single file, see the [Uploader schema](../../../examples/ui-vega/.datapath/resources/uploader/schemas/file.json).
3. Create the receiving SQLite table with a resource dbt model. Include server-owned `uuid` and `created_at`, and one column per top-level data property. The selector `type` has no storage column. Store nested objects and arrays as JSON text. Follow the [Form API storage contract](../../../docs/16-form-api.md) for types and nullability. Add a resource-owned dbt view for nested rows only when a consumer needs it.
4. For a business rule that needs database state, optionally declare a `writeCheck` view returning the violating event's `uuid` and a text `message`. It runs after insertion and before commit. For a single object, a violation rolls back this destination. Other matching destinations can accept the same submission.

## Separate file ingestion from resource UI

Use [create-react-resource-ui](../create-react-resource-ui/SKILL.md).
For a uniquely owned type, read the selection key from a React file input
and call `window.uploadFile(type, field, key)`. The host sends multipart.
Keep the input mounted until the request finishes. See the [Uploader example](../../../examples/ui-vega/.datapath/resources/uploader/ui/app.tsx).

## Verify through the normal entry point

Validate the target project and apply its declarations before testing the running service. Submit representative multipart fixtures to `POST /api/forms`. An explicit text field `type` selects declarations with that name across resources. Omitting it tries all registered schemas. Check each accepting destination for the generated UUID, timestamp and stored file fields. HTTP 201 means the transaction committed.

For a multi-file type, verify one POST creates one record per accepting declaration and preserves each file's name, structure and position. Submit an invalid second file and check the row count stays unchanged. Check schema rejection (422) and unsupported media (415). When testing inference, cover zero matches (422 `no_matching_type`), multiple accepted schemas, partial acceptance, and rejection by every write check (422 `no_matching_type`). Use a test registry for intentional overlap. If the resource declares a write check, verify rejection against an otherwise schema-valid object and confirm rollback.
