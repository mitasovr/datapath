# Form API contract

For new resource UI, [submit JSON from React in ResourceWorker](24-resource-ui.md#write-to-a-resource-journal).
The service also supports other clients. Multipart, type inference and shared
types are unavailable to Workers. The declarative components described below
are compatibility documentation for existing interfaces only.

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
and all elements must share one SQLite database. Overlaps within a database
return 422 `unsupported_batch_routing`. Crossing databases returns 422
`incompatible_storage`. Send a single JSON object for multi-destination routing.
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
{"meta":{"fileName":"inventory.csv","mediaType":"text/csv"},"tables":[{"name":"","columns":["SKU","Item","On hand"],"rows":[["P1","Notebook","3"]]}]}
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
SQLite JSON functions to project nested rows. Inventory demonstrates this
with the `items` field.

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
in its resource. Return the violating event's `uuid` and a text `message`.
The runtime scopes the check to the submitted UUIDs. Legacy message-only
views check the entire relation. For a single POST object, checks decide
which destinations keep the record. If all candidates reject it, the API
returns HTTP 422 with `no_matching_type`. A broken check query is a storage
error. JSON batches use the transaction rules above.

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
