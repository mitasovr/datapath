# Form API contract

The Form API is the schema-driven write boundary for Datapath resources. A
resource registers a discriminator, JSON Schema, SQLite table, and storage
location. Clients submit complete entities to `/api/forms`; the API validates
them and persists the schema properties without assigning domain meaning to
their names.

This document defines the portable contract implemented by the shared Rust
Form API and the declarative form components that submit to it. The runtime
supports a single JSON object, transactional JSON entity arrays, multipart
CSV, TSV, XLS, XLSX, and native-text PDF uploads, `UUIDInput`, and client-side `FieldGroup` composition. Multipart
batches remain intentionally unsupported until a concrete resource defines
their file-to-entity mapping.

## Entity contract

A JSON entity must be an object with a non-empty string `type` property. The
value selects a registered data type. All remaining properties are defined by
that data type's JSON Schema.

```json
{
  "type": "project_task_event",
  "task_uuid": "9198ce2f-7ca2-4d59-ba3d-ff385b34f91a",
  "field": "status",
  "value": "verified"
}
```

The Form API does not require names such as `task_uuid`, `container_uuid`,
`record_uuid`, `field`, or `value`. Those names belong to resource schemas and
optional modeling conventions.

The runtime owns two storage columns:

- `uuid` is the generated identity of the inserted entity;
- `created_at` is the generated immutable event timestamp.

Resource schemas must not declare those names. `type` is the runtime-wide data
type discriminator and is not stored as a user column.

## SQLite contract for resource authors

Declare the target in the resource's `index.json`:

```json
{
  "storage": {"driver": "sqlite", "path": "todos.sqlite"},
  "dataTypes": [{
    "type": "todo_action",
    "schema": "schemas/todo-action.schema.json",
    "table": "todo_list",
    "writeCheck": "todo_write_violations"
  }]
}
```

The resource's dbt project lives in `dbt/` and uses the `datapath_sqlite` profile.
For a persistent form table, import the shared local package
`{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse` in `packages.yml`.
A table model contains the SQLite column definitions. For `todo_list.sql`:

```sql
{{ config(materialized='datapath_table') }}

uuid TEXT PRIMARY KEY NOT NULL,
created_at TEXT NOT NULL,
field TEXT NOT NULL,
task_uuid TEXT,
value TEXT
```

Create one writable column for each top-level schema property except `type`, using
the exact property name. The table also requires the two runtime columns shown
above. Integer and boolean properties use `INTEGER` (false/true become 0/1).
Numbers use `REAL`; strings, arrays and objects use `TEXT` (containers are
JSON-encoded). A string enum can omit the explicit type. A property is
`NOT NULL` when it is both required and excludes null. Missing optional values
and explicit nulls are written as SQL NULL. For Todos, `value` is required in
the request but permits null. Column order is immaterial. Validation compares
the complete set of columns, their types, primary key and nullability.

Use dbt views with `ref()` dependencies for projections. A deployment creates
missing persistent tables, checks existing columns, and builds views before
the Form API opens its database. Form API validates the table and optional
check view at startup. Incompatible definitions require a resource change or
an explicit database reset. Ordinary restarts preserve form rows. The project
author declares each GraphQL model and its reader permissions independently.

## Request bodies

### One entity

An `application/json` request may contain one complete entity:

```json
{
  "type": "record_field_event",
  "container_uuid": "91f56594-4b0a-46d8-ae95-afdc2c71e032",
  "record_uuid": "0f6f43e8-7cf6-47b4-9789-c1ce86bf24a3",
  "field": "product",
  "value": "MVP1"
}
```

The response is the persisted entity, including `uuid` and `created_at`.

### Entity batch

An `application/json` request may contain an array of complete entities:

```json
[
  {
    "type": "record_field_event",
    "container_uuid": "91f56594-4b0a-46d8-ae95-afdc2c71e032",
    "record_uuid": "0f6f43e8-7cf6-47b4-9789-c1ce86bf24a3",
    "field": "product",
    "value": "MVP1"
  },
  {
    "type": "record_field_event",
    "container_uuid": "91f56594-4b0a-46d8-ae95-afdc2c71e032",
    "record_uuid": "0f6f43e8-7cf6-47b4-9789-c1ce86bf24a3",
    "field": "price",
    "value": "10.00"
  }
]
```

Every array element is already a complete entity. The HTTP API does not expand
an envelope named `records`, `rows`, or `events`, and it does not infer shared
domain fields.

The server resolves and validates every entity before writing. A batch may
target only one SQLite storage transaction. If validation, storage resolution,
or insertion fails for any entity, the server writes none of them. A successful
response is an array in request order, with generated `uuid` and `created_at`
on every entity.

Empty arrays are invalid. The complete JSON body is limited to 1 MiB unless a
future runtime version documents another limit.

## Multipart requests

`multipart/form-data` is used when a declarative form contains file inputs.
Text parts form the entity properties. Registered parsers replace supported
file parts with normalized values before JSON Schema validation. Original files
are stored only after parsing and validation succeed.

Binary BIFF `.xls` and OOXML `.xlsx` files use the same shared Rust workbook
parser. The parser detects the workbook representation from its contents; the
extension controls whether the upload is eligible and how the original is
stored, but does not select a second parsing implementation. Cell strings,
numbers, booleans, dates, and nulls remain typed JSON values in the normalized
tables.

CSV and TSV use the same Table IR and processing queue as spreadsheets.
Files must use UTF-8, with an optional BOM. CSV uses commas and TSV uses tabs.
A matching MIME type or a generic upload type (`text/plain` or
`application/octet-stream`) is accepted for a `.csv` or `.tsv` filename.
A canonical MIME type can identify an extensionless file. Conflicting
descriptors return `file_type_conflict`. The first record supplies the headers,
and cell values remain strings until a format declaration converts them.

Native-text `.pdf` files use the shared Rust PDF provider and become a
serializable Layout IR document containing pages and normalized text
observations. XLS/XLSX sheets similarly become normalized Table IR. When the
compiled extraction registry is configured, Form API matches each Layout/Table
IR against the resource-declared formats and runs the uniquely selected DSL
before form validation. Unrelated workbook sheets are ignored once another
sheet has a unique match. An ambiguous match, or a file with no matching table,
returns `202` and adopts the original into the durable processing queue; the
queue record retains the normalized IR, candidates, resolution, and content
hash for agent analysis. Repeated bytes reuse the existing queued job.

## Processing attention

`GET /api/processing/attention` is the read-only discovery boundary for files
that require agent work or user clarification. It returns only jobs whose
domain stage is `needs_agent` or `needs_input`:

```json
{
  "status": "ok",
  "items": [
    {
      "jobId": "opaque-job-id",
      "resourceId": "incoming_files",
      "mediaType": "application/pdf",
      "stage": "needs_agent",
      "diagnosticCode": "unknown_format",
      "createdAt": 1000,
      "updatedAt": 1300,
      "revision": "sha256-of-safe-attention-state"
    }
  ]
}
```

The response deliberately excludes original names, paths, hashes, extracted
values, evidence, document text, and error messages. `revision` changes when
the safe attention state changes, allowing a session host to suppress repeated
offers without claiming or mutating the queue item. An empty array means the
configured queue is currently healthy and has no attention items. A runtime
without a configured processing queue returns `503 processing_unavailable`;
clients must not reinterpret that response as an empty queue.

After the user explicitly selects an attention item,
`GET /api/processing/context?jobId=<uuid>` returns its authoring projection.
The job must still be active in `needs_agent` or `needs_input`; unknown jobs
return `404`, stale/non-actionable jobs return `409`, and an unconfigured queue
returns `503`. The response contains the resource/media/source/import context,
the current attention revision, and only the allowlisted version-1 artifacts:
`extractedDataset`, `semanticResolution`, `mappingResolution`, and
`submissionEnvelope`. When a guarded resume supplied source settings, the
sanitized `resolutionInput` snapshot is also returned.

The projection recursively removes source hashes, stored paths, and original
file names. It never returns raw bytes, leases, idempotency keys, arbitrary
internal artifacts, or error messages. Reading context does not claim the job
or change its transport state, domain stage, timestamps, artifacts, or
attention revision.

The `extractedDataset` projection exposes table and column structure for
authoring, but omits row and cell arrays. Raw extracted values may contain PII
and remain available only to the guarded processing pipeline, not this HTTP
context endpoint.

`POST /api/processing/resume` replays one explicitly selected attention item
after declarations or required source settings have changed:

```json
{"jobId": "opaque-job-id", "revision": "revision-from-attention-or-context"}
```

When the only unresolved mapping diagnostics are `SUBJECT_REQUIRED` and
`PROVIDER_REQUIRED`, the same guarded request may reference a durable source
instance:

```json
{
  "jobId": "opaque-job-id",
  "revision": "revision-from-attention-or-context",
  "sourceInstanceId": "source-instance-uuid"
}
```

Form API resolves provider and subject fields from the declared source-instance
data type in the same resource SQLite storage; it never trusts client-supplied
copies of those fields. An unknown UUID is rejected before the queue changes.
The resolved snapshot is written only after the revision guard succeeds. It is
a derived, replaceable resolution checkpoint; the immutable original
submission envelope and extracted dataset are not rewritten. A mapping with
any other unresolved diagnostic remains in `needs_input` even when this id is
present.

After a resolved job reaches `completed`, an equivalent multipart upload is
matched to that canonical job by resource, import field, content hash, durable
source-instance id, and publication checkpoint. The cached publication is
returned synchronously without another raw import. A failed legacy duplicate
with the newer source-context key does not override the completed canonical
job; it remains available as diagnostic history.

The revision is an optimistic concurrency guard. Unknown jobs return `404`;
stale revisions and non-actionable jobs return `409`; an unavailable processing
runtime returns `503`. A successful replay keeps the immutable extracted
dataset, discards only derived semantic/mapping/publication checkpoints, and
runs the same shared extraction, matching, validation, and publication path as
a new upload. It returns `200 completed` or `202 needs_input`/`needs_agent`.

When compiled contract registries are configured, a semantic match is not
completion by itself. Form API resolves the source format against
`contractMappings`. Missing, ambiguous, or `needs_confirmation` mappings stop
at `needs_input` without a `publication_result`. A single
`needs_confirmation` mapping whose only diagnostics request provider and
subject identity may proceed when a complete source-instance snapshot is
present. An active or context-confirmed mapping materializes
its resource-owned SQLite view, validates every row against the selected
`stableContracts` schema, evaluates `contractAssertions`, and atomically
publishes `transactions/v1`. Queue SHA-256, source table identity, and physical
row index are attached to extracted records by the runtime rather than supplied
by resource SQL.

A matched extraction or form-schema failure leaves neither a persisted entity
nor an original file in resource storage. Only successfully validated records
and their original are published synchronously.

The initial portable batch contract applies to JSON requests. Multipart batch
semantics must be specified together with a concrete resource requirement; the
server must not guess how one file part maps to several entities.
Banking accepts one statement per request. If a request contains several
statements, the API returns `400 multiple_statement_files` before adopting any
file into the processing queue.

## Declarative Form behavior

`Form` owns one random UUID namespace for the current submission attempt. It
collects inputs and submits either one entity or an array of complete entities.

When a form has no `FieldGroup` children, all successful controls form one
entity, preserving existing behavior.

When a form contains one or more `FieldGroup` children:

1. controls directly under `Form` are common fields;
2. each `FieldGroup` collects its descendant controls into one entity;
3. common fields are copied into every grouped entity;
4. the form submits the resulting entity array in declaration order.

A common field and grouped field must not use the same name. The renderer must
report the collision instead of silently choosing one value. Nested
`FieldGroup` components are not supported in the initial contract.

## Inline editing and draft preview

`Form.initialValues` declares the initial draft as value expressions. Descendants
read `{"$context": ["form", "values", "fieldName"]}`; named input changes update
that context without storing the transient draft in URL search parameters.
`TextInput.defaultValue` and `SelectInput.defaultValue` can read the draft.
`SelectInput` declares a name, label, and an array of `{value, label}` options.
Submission still collects successful named controls and posts through Form API.

`Details` supplies a native inline disclosure. `MatchPreview` counts SQLite
`like` matches (backslash escape, ASCII case folding), or literal case-sensitive
`exact` or `prefix` matches in a supplied complete `items` array,
using `field`, `pattern`, `matchType`, and optional `scope` field/value pairs.
An empty scope value means unrestricted. Do not supply a paginated or filtered
subset when previewing an operation that affects the complete dataset.

Use `Form.onSuccess: {"type": "refreshQueries", "queryIds": [...]}` to refetch
declared queries in the current resource after a successful write. Omitting
`queryIds` refreshes every mounted query in that resource. This action does not
change route parameters or reload the document.

## SQLite write checks

A data type may set `writeCheck` to the name of a dbt-managed SQLite view
in its own resource. The view returns a text column named `message`, with one
row for each violation. The Form API runs the check after all records in the
submission have been inserted and before committing. A violation returns
`constraint_violation` and rolls back the submission. A failed check query
also rolls back the submission. Each check runs once per batch, even when
several submitted types refer to the same view. All new records in a batch
share one server timestamp.

## Banking transaction tags

The banking resource journals tags, pattern rules, and links between tags.
A tag's `tag_kind` is a journaled attribute with value `merchant` or `group`.
Rules and links append complete versions under stable IDs. A link points from
a child tag to a parent group. The banking write check rejects missing
references, duplicate links, and cycles in the final state of a submission.

Rules match the original bank descriptor with SQLite LIKE and keep their bank
scope. Multiple matching rules for the same merchant resolve to one merchant.
Matching different merchants produces a visible conflict with no assigned
merchant. Direct group rules still apply. Parent groups are inherited and a
transaction is included at most once in each group. These computations leave
the stable transaction contract and the original descriptor intact.

The transaction table edits patterns and tag targets in place. Creating a
tag and its first rule submits one atomic batch. The Tag groups screen manages
membership separately.

For a historical data slice, use a common UTC cutoff for
`tag_state_history`. Select intervals where `valid_from <= cutoff` and
`valid_to` is either null or greater than the cutoff. Use the selected tag
attributes, rules, and links after applying their deletion states, and evaluate
the rules against the retained stable transaction inputs. At equal timestamps,
the last appended event wins for the same attribute or record.

## UUIDInput

`UUIDInput` is an ordinary field component that renders an HTML hidden input:

```jsx
<UUIDInput name="container_uuid" seed="form" />
```

Its value is a deterministic UUID derived from the form namespace and `seed`.
Equal seeds in one form namespace produce equal UUIDs. Different seeds or form
namespaces produce different UUIDs.

The namespace remains stable while a submission is retried after validation,
network, or storage failure. After a successful submission, the form creates a
new namespace before the next submission.

`UUIDInput` has no knowledge of containers, records, rows, or events. A resource
chooses the field name and seed convention.

## FieldGroup

`FieldGroup` only establishes one entity boundary. It has no `name`,
`uuidSeed`, or event-specific properties. UUID generation is composed through
an explicit child `UUIDInput`:

```jsx
<Form>
  <HiddenInput name="type" value="record_field_event" />
  <UUIDInput name="container_uuid" seed="form" />

  <FieldGroup>
    <UUIDInput name="record_uuid" seed="row1" />
    <HiddenInput name="field" value="product" />
    <HiddenInput name="value" value="MVP1" />
  </FieldGroup>

  <FieldGroup>
    <UUIDInput name="record_uuid" seed="row1" />
    <HiddenInput name="field" value="price" />
    <TextInput name="value" label="Price" />
  </FieldGroup>
</Form>
```

The two groups produce two complete entities with the same `container_uuid`
and `record_uuid`. The Form API sees only the resulting array and remains
unaware of `FieldGroup`.

A future `RecordGroup` may combine `FieldGroup` with a conventional
`record_uuid` input as optional syntactic sugar. It is not part of the initial
component set or protocol.

## Recommended field-journal convention

For the complete modeling guide, including projections, deletion, ordering,
and examples, see
[Append-only field journals](21-append-only-field-journals.md).

Resources that need flexible fields and history may use this coordinate:

```text
container_uuid -> record_uuid -> field -> value
```

For a project tracker, a project can be the container and a task the record.
For extracted data, a table can be the container and a row the record. Each
field change is an appended entity, and a view selects the latest value for a
container, record, and field.

This is a recommendation, not a Form API constraint. A resource may use other
property names, store non-journal entities, or define another identity model.

## Errors and atomicity

The portable API must distinguish these failures:

- malformed JSON or multipart input: `400`;
- unsupported content type: `415`;
- unknown discriminator or schema validation failure: `422`;
- incompatible storages in one batch: `422`;
- runtime initialization or storage failure: `500`.

Validation responses identify the failing array index. Storage failures do not
leave a partially written batch. Error bodies contain a stable machine-readable
error code and a human-readable message; schema diagnostics remain structured.

## Implementation ownership

The shared implementation belongs in Rust and is used by desktop and mobile
runtimes. The former TypeScript Form API was removed completely after parity
verification; there is no compatibility adapter or duplicate implementation.

### Publish a declarative stable contract

A resource declares the extraction format, semantic source format, stable
contract schema, active mapping, and SQL assertions. The mapping view exposes
the raw submission UUID as `id`; both the contract check and the assertions
see only that import. Include the source provenance in the mapping view and
contract schema when consumers need to trace published rows to a file.

For general contracts the Form API and worker publish accepted rows to the
resource's SQLite `published_contract_rows` table. Each row records its
contract ID and version, import UUID, mapping revision, and validated JSON
payload. Republishing one import replaces only that import's rows for that
contract version in a single transaction. Failed validation leaves public rows
unchanged and preserves the raw submission for diagnosis. Expose a resource
view over this table filtered by contract and version; avoid exposing the
staging view as the stable GraphQL collection.

The `inventory` resource in the UI Vega example demonstrates this path with
CSV columns `SKU,Item,On hand`. This publication policy is idempotent per
import. Domain-specific reconciliation across different imports remains a
separate policy, as demonstrated by `transactions/v1`.

### Rebuild transaction history

Use the Form API executable's maintenance mode to publish reviewed raw imports
that predate the publication gate or to revalidate selected inputs under a new
mapping revision. Run it with the same storage mount and compiled registries as
the Form API service:

```sh
datapath-form-api --rebuild-transaction-history RESOURCE:MAPPING:VERSION IMPORT_UUID [IMPORT_UUID ...]
```

Supply the exact revision from the compiled registry and the raw import UUIDs
for that mapping. Include only reviewed imports. Raw storage may contain
failed or unresolved uploads, so absence from the publication inputs is not
sufficient to select an import. Run a separate batch for each mapping.

Rehearse against a SQLite backup with the declarations for the target revision.
The command validates each import separately and publishes one reconciled
snapshot in a single SQLite transaction. A rejected import, empty mapping
result, or removal of an already published key aborts the batch. A revision
that changes transaction identity needs a separate migration policy. Inputs
outside the batch stay in the reconciliation set.

An ordinary repeat upload can return the original receipt. Receipts describe
the publication accepted at the time of processing. The maintenance command
does not rewrite queue receipts or raw data. Use a new mapping version for
changed mapping logic and this command to apply it to reviewed historical
inputs. Compare GraphQL keys and rows before and after the rehearsal.

### Banking statement time zones

Set `statement_timezone` on a bank source to an IANA name such as
`Europe/Sofia`. A file upload can supply the same field to override the
source default. iCard defaults to `Europe/Sofia`. The import and queue
envelope retain the effective zone. Local statement times are converted
using that zone and its rules for the date of each transaction. Ambiguous
and nonexistent local times require correction before publication.

The banking time zone upgrade runs before Form API starts serving requests
or processing worker jobs. It revalidates accepted historical imports and
replaces the transaction snapshot and migration marker in one transaction.
The migration checks that the number of transactions and their business
fields are preserved. Promotion tests the change on a SQLite backup and
keeps a separate backup for restoring the banking database if activation fails.
