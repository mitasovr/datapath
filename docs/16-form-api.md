# Form API contract

The Form API is the schema-driven write boundary for Datapath resources. A
resource registers a discriminator, JSON Schema, SQLite table, and storage
location. Clients submit complete entities to `/api/forms`; the API validates
them and persists the schema properties without assigning domain meaning to
their names.

This document defines the portable contract implemented by the shared Rust
Form API and the declarative form components that submit to it. The runtime
supports a single JSON object, transactional JSON entity arrays, multipart
XLSX uploads, `UUIDInput`, and client-side `FieldGroup` composition. Multipart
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
  "value": "verified",
  "effective_at": "2026-10-28T12:00:00Z"
}
```

The Form API does not require names such as `task_uuid`, `container_uuid`,
`record_uuid`, `field`, or `value`. Those names belong to resource schemas and
optional modeling conventions.

The runtime owns two storage columns:

- `uuid` is the generated identity of the inserted entity;
- `created_at` is the generated ingestion timestamp.

Resource schemas must not declare those names. `type` is the runtime-wide data
type discriminator and is not stored as a user column.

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

The initial portable batch contract applies to JSON requests. Multipart batch
semantics must be specified together with a concrete resource requirement; the
server must not guess how one file part maps to several entities.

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
