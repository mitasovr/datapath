# Form API contract

Persistent user input always appends to a resource journal. Read the
[server-side projection](21-append-only-field-journals.md#user-changes-to-source-data)
through Hasura after acknowledgement.

For new resource UI, [submit JSON from React in ResourceWorker](24-resource-ui.md#write-to-a-resource-journal).
Workers must name an exclusively owned type. For one file, use
[host-mediated upload](24-resource-ui.md#worker-permissions).

The Form API is the schema-driven write boundary for Datapath resources. A
resource registers a discriminator, JSON Schema and journal table. The compiler
resolves the storage location. Clients submit complete entities to `/api/forms`; the API validates
them and persists the schema properties without assigning domain meaning to
their names.

The shared Rust service accepts one JSON object, a transactional JSON
array or a single multipart submission containing a CSV, TSV, XLS, XLSX
or native-text PDF file. Multipart batches are unsupported.

## Entity contract

A single POST object can be stored by several resource data types. With an
explicit `type`, the server evaluates every declaration with that name. Without a selector,
the server evaluates every registered schema. A name is unique within its
resource. For schemas that declare a `type` property, validation supplies the
candidate discriminator during inference.

Each schema match is a destination. Its optional `writeCheck` runs against the
inserted row before commit. A violation discards that destination's write.
A destination without a check accepts a schema-valid record when insertion
succeeds. HTTP 201 means at least one destination accepted the object.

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

The server replaces any submitted values of these fields before validation. Resource schemas must not declare those names. `type` is the runtime-wide data
type discriminator and is not stored as a user column.

For both storage drivers, follow the [required journal macro workflow](21-append-only-field-journals.md#required-approach-for-all-journaled-tables).
If the predefined macros cannot implement the requested behavior, agree on
the solution with the human before changing the implementation.

## DuckDB contract for resource authors

Use a [managed DuckDB file](duckdb-rest.md#datapath-driver) with nonempty `dataTypes` and a dbt journal model. Omit `storage`. REST is optional. Form submissions work without `hasura`. Declare it only for GraphQL publication.
Declare the table in a dbt model with `{{ config(materialized='datapath_table', sequence='revision') }}`. Supply `uuid VARCHAR
PRIMARY KEY`, `created_at VARCHAR NOT NULL`, and `event_order BIGINT NOT NULL
DEFAULT nextval('revision')` with a persistent sequence declared by the resource.
The latter orders events even within one batch. Keep these out of the input
schema. Use INTEGER for integer and boolean values, DOUBLE for numbers and
VARCHAR for text and serialized arrays or objects. The same nullability rules
as SQLite apply. The service validates table columns at startup.

Use one exclusive form type per destination. A single event must resolve to
one destination when DuckDB is involved. A batch writes to one owner schema in a
transaction. DuckDB rejects fan-out and `writeCheck`. SQLite retains its
existing routing and check behavior.

### Internal DuckDB transport

Clients continue to submit to `/api/forms`. Form API validates the JSON
schema and routing and generates UUIDs and timestamps. Its startup schema
checks and validated submissions use an authenticated HTTP endpoint on
the internal DuckDB service. The gateway has no route to this endpoint.
The service resolves the project file, owner schema, tables and columns from its compiled registry.
A mismatch between the registered schema, filename, table or columns and the form
contract rejects the operation. Only the service builds parameterized SQL.
There is no direct file fallback or automatic retry of an ambiguous append.

For managed databases the runtime creates a random bearer token in
`<instance-state>/duckdb-service.token` with mode 0600. On restart it
checks file ownership, permissions and token format. If the file was
exposed, stop the runtime, remove the token and restart to generate a
new one. The runtime mounts the file
read-only in those two services. Compose carries the service URL and file
path. Keep the token outside resource packages. REST source credentials
are independent. The transport uses HTTP on the trusted internal Docker
network. There is no host port or TLS for this private endpoint.

## SQLite contract for resource authors

Declare the target in the resource's `index.json`:

```json
{
  "storage": {"driver": "sqlite", "path": "journal.sqlite"},
  "dataTypes": [{
    "type": "journal_action",
    "schema": "schemas/journal-action.schema.json",
    "table": "journal_entries",
    "writeCheck": "journal_write_violations"
  }]
}
```

The resource's dbt project lives in `dbt/` and uses the `datapath_sqlite` profile.
For a persistent form table, import the shared local package
`{{ env_var('DATAPATH_DBT_PACKAGES_ROOT') }}/datapath_browse` in `packages.yml`.
A table model contains the SQLite column definitions. For `journal_entries.sql`:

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
and explicit nulls are written as SQL NULL. In this example, `value` is required in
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

When one destination accepts the object, the response is the persisted entity,
including `type`, `uuid` and `created_at`. When several accept it, the
response is an array containing `{"resourceId": "...", "entity": {...}}`
for each accepted destination. Each entity carries its own generated UUID.
Results are ordered by resource ID and type. This also applies to a multipart
object after its file fields are parsed.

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

A JSON array is an atomic batch. Each element must resolve to one destination
and all elements must share one database. Overlaps within a database
return 422 `unsupported_batch_routing`. Crossing databases returns 422
`incompatible_storage`. Only SQLite accepts multi-destination routing, using a single JSON object outside ResourceWorker.
If validation, storage resolution, or insertion fails for any entity, the server writes none of them. A successful
response is an array in request order, with generated `uuid` and `created_at`
on every entity.

Empty arrays are invalid. The complete JSON body is limited to 1 MiB unless a
future runtime version documents another limit.

## Multipart requests

Each named text part becomes a string property. Each file is parsed synchronously
and replaced in its original field before schema selection and validation.
CSV and TSV produce a file object of this form:

```json
{"meta":{"fileName":"example.csv","mediaType":"text/csv"},"tables":[{"name":"","columns":["Name","Value"],"rows":[["Example","42"]]}]}
```

XLS and XLSX also produce an object with `meta` and `tables`. Each
entry is a sheet in workbook order with `name`, `kind`, `visibility`,
`origin`, `rows`, and `formulas`. The first row is included in `rows`.
`origin` gives the zero-based coordinates of the first cell in the
extracted range. An empty sheet has a null origin and empty rows. Formulas
carry their text and absolute zero-based row and column coordinates. Cell
errors and Excel dates are represented as typed objects, and a date retains
its serial value. Resource declarations interpret headers and choose which
rows to use.

Native-text PDF produces an object with `meta` and `layout`. The layout
preserves whitespace in extracted text. Its `source.pageContents` includes
each page's decoded content streams in order, hex-encoded. With two
different file field names, each property holds its own object. Repeating a
file field places its file objects in an array in upload order. One occurrence
produces one object. Use an object-or-array schema for fields that support
both. A text and file part with the same name is invalid. All parsed file
fields and text properties form one submission. A failure in any file
prevents the entire write. File bytes are used only for parsing.

To register a file input, inspect representative parser output and describe
that structure under the appropriate property of the resource JSON Schema.
Create the target table through dbt. A query over its stored JSON can use
SQLite JSON functions to project nested rows.

## SQLite write checks

A data type may set `writeCheck` to the name of a dbt-managed SQLite view
in its resource. Return the violating event's `uuid` and a text `message`.
The runtime scopes the check to the submitted UUIDs. Legacy message-only
views check the entire relation. For a single POST object, checks decide
which destinations keep the record. If all candidates reject it, the API
returns HTTP 422 with `no_matching_type`. A broken check query is a storage
error. JSON batches use the transaction rules above.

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

The resource chooses its identity model and property names. Every persistent
user change still goes through Form API into the owning journal.

## Errors and atomicity

A successful POST returns HTTP 201 after a write commits. Unsupported formats
return 415. An unknown selector or an explicit schema validation failure returns
422. An inferred object with zero matches, or a single object rejected by every
candidate's write check, returns 422 with `no_matching_type`.

Each SQLite database evaluates its views on its own connection. During routing,
writes stay pending until all candidates have been evaluated. A storage error
during insertion or check evaluation rolls back pending writes. Commits to
separate database files are independent. On a commit error the server logs the
affected resource, attempts the remaining commits, and returns only confirmed
writes. If every commit fails, it returns a storage error. If the process or
host stops during commit, some databases may already contain the submitted data.
