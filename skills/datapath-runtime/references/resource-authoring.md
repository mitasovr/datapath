# Resource authoring

Read this reference when creating or changing a Datapath project or resource.

## Source boundary

A repository owns `.datapath/project.json` and one or more indexed resource
directories. One runtime instance binds one project. That project may reference
resource directories in other repositories with absolute paths. Keep resource
declarations portable and do not commit machine-specific instance state.

Start an absent project with:

```sh
datapath init <repository>
```

Inspect the versioned schemas and a nearby working resource before adding new
declaration kinds. Prefer native formats where Datapath already delegates to a
platform: GraphQL documents, SQL, Vega-Lite specifications, and Hasura OpenDD.

Resource authoring is declaration work. Limit edits to the resource directory
and, for a new resource, the owning `.datapath/project.json` resource entry. Do
not modify `/runtime`, shared contracts, the compiler, connectors, generic UI
components, generated files, or another resource. Existing runtime behavior is
the vocabulary available to the declaration. When that vocabulary is
insufficient, describe the unsupported capability and keep the runtime change as
a separate, explicitly authorized task.

Durable storage is resolved by the project. `project.data.path` provides a
default root and `resources[].data.path` may override one resource. The resource
keeps only its relative `storage.path`; do not encode an instance name in a
resource declaration. Treat existing databases as user data and back them up
before changing either project-level path.

## Resource index

### Page state and server-side sorting

Use route query parameters as the source of truth for shareable state: sorting,
filters, pagination, and selected entities. Declare parameter types, defaults,
and allowed values in the resource route schema. UI actions dispatch
`updateSearch`; derive GraphQL variables through `parameterBindings` or
`variables` expressions reading the typed `search` context. Derive active UI
state from that same context, so direct links, reload, and browser Back/Forward
restore both the query and its controls. Preserve unrelated query parameters.
Keep temporary hover, focus, and open-menu state local.

For table sorting, the intended flow is column-header action -> `updateSearch`
-> typed route search -> GraphQL `order_by` variables and the header's direction
indicator/`aria-sort`. Sort the full dataset on the server and declare stable
tie-breakers, numeric/date types, and null ordering. Do not use an independent
component sort state or silently sort just the loaded rows. Allowlist sort
fields and directions; URL input must not become arbitrary SQL or GraphQL text.

Compose interactive tables with `Table`, `TableHead`, `TableBody`, `TableRow`,
`TableHeader`, and `TableCell`. Use `Query` and `ForEach` for rows, and put
`ActionButton` children in headers or action cells. `TableHeader.sort` resolves
to `none`, `ascending`, or `descending` and controls `aria-sort`;
`TableCell.value` resolves a context expression and accepts an optional `format`.
The legacy DataTable remains available, but its columns do not expose header
actions. Prefer composition when the declaration must own header behavior.

Value expressions support `$context`, lazy `$if: [condition, then, else]`,
`$eq: [left, right]`, and `$object: [[key, value], ...]`. Build GraphQL order
objects from allowlisted typed route values, e.g.
`{"$object": [[{"$context": ["search", "sort"]}, {"$context": ["search", "direction"]}]]}`.
Use the same search expressions in header actions, indicators, and query
variables; neither the table nor the button owns an independent sort state.

Verify direct URL entry, invalid parameter handling, each sort direction,
active header state, GraphQL variables, reload, Back/Forward, and preservation
of unrelated search parameters.

The resource `index.json` is the inventory. Add a file to the index only when it
exists and is part of the resource. Keep ids lowercase and stable. Resource,
subgraph, connection, query, interface, and visualization identities must remain
collision-safe inside the project.

For the currently supported UI path:

1. Declare the GraphQL operation in the resource index.
2. Declare a visualization that names that query and references its Vega-Lite
   specification.
3. Reference the visualization from the json-render interface tree.
4. Keep data extraction or transformation explicit in the visualization
   declaration rather than hiding it in the renderer.

For Steampipe and Hasura:

1. Pin the external plugin version.
2. Keep credentials out of committed config.
3. Put repeatable relational preparation in SQL views.
4. Give the Hasura subgraph a valid `graphql.scope`.
5. Expect GraphQL entities to be composed under
   `resource__scope__entity` naming.

Run JSON diagnostics after every coherent edit:

```sh
datapath validate --project <repository>/.datapath --json
```

Do not reproduce compiler output in source files and do not infer that a valid
declaration is operational until the runtime health and requested query pass.

## Declare a writable form resource

A writable resource is still assembled entirely from declarations. Use a nearby
working resource, currently `examples/ui-vega/.datapath/resources/todos`, as the
shape reference and adapt identifiers and fields rather than copying generated
metadata.

The normal resource-local files are:

```text
<resource>/
  index.json
  ui/<interface>.json
  schemas/<data-type>.schema.json
  dbt/dbt_project.yml
  dbt/packages.yml
  dbt/models/<table-or-view>.sql
  graphql/<query>.graphql
  hasura/subgraph.json
```

Declare their relationships in `index.json`:

- `entrypoint.interface` selects an id from `interfaces`.
- `queries` indexes each GraphQL document used by UI components.
- `storage` declares `driver: "sqlite"`, a resource-relative database `path`. Keep the path portable; never write an absolute path.
- `dataTypes` contains inline declarations with `type`, `schema`, `table` and optional `writeCheck`.
- `hasura` points to the resource-owned OpenDD declaration.
- `visualizations` remains an array even when the resource has none.

The `type` discriminator is runtime-wide, not merely resource-local. Namespace
it when a generic name could collide with another installed resource.

Each data-type declaration maps an incoming discriminator to validation and
storage:

```json
{
  "type": "todo_action",
  "schema": "schemas/todo-action.schema.json",
  "table": "todo_list"
}
```

The Form API validates the request, maps properties by exact name and supplies
`uuid TEXT PRIMARY KEY NOT NULL` and `created_at TEXT NOT NULL`. Reserve these
names for the runtime. Author the physical SQLite columns in a dbt model using
`datapath_table`, the profile `datapath_sqlite` and the shared package
`datapath_browse`. The runtime checks the actual table before accepting writes.
Mark a required property NOT NULL only when its schema excludes null. Use
INTEGER for integers and booleans, REAL for numbers and TEXT for strings,
arrays and objects. Include all schema properties except the discriminator
`type`. An optional `writeCheck` names a dbt view returning one text `message`
per violation; any row rolls back the whole submission.

Select Hasura models, fields, role permissions and relationships from actual
consumer queries. Run a query under the consumer role after deployment.
A view used only for Form API integrity checks needs no GraphQL model.

Use JSON Schema Draft 2020-12 and make action variants explicit. In particular:

- set `type: "object"` and normally `additionalProperties: false`;
- constrain the discriminator with `properties.type.const`;
- put universally required input names in `required`;
- use `oneOf`, `const`, `enum`, `format`, length limits, and patterns to encode
  legal action/field/value combinations;
- use `format: "uuid"` for entity references;
- include `"null"` in a property's type only when clearing a value is a valid
  event;
- remember that HTML form controls submit strings, so stored action values such
  as flags should be represented consistently with the schema.

Only the schema's top-level properties become table columns. Supported logical
types are string, integer, number, boolean, UUID-formatted string, object, and
array; objects and arrays are stored as JSON. Do not depend on conditional
subschemas to introduce columns absent from top-level `properties`.

Build the UI as a json-render element tree. Every element has a stable id, a
supported `type`, `props`, and a `children` array. For a basic form, compose
`Form`, named `TextInput` fields, `HiddenInput` values for `type` and fixed action
fields, and `SubmitButton`. Use `TwoColumnLayout.columns` with two `px` or `%`
sizes when fields should share a desktop row; the runtime provides the responsive
mobile layout. Do not invent component types or props that are absent from the
installed UI schema/catalog.

For a writable list, declare the GraphQL read operation separately and give the
list component its `queryId`, `/graphql` endpoint, `/api/forms` mutation endpoint,
and exact `resultPath`. A successful write should be followed by the declared
query again so the database read model, rather than optimistic local state,
remains authoritative. Verify create, update, reload, empty state, and error
behavior in the running UI.

For file ingestion, use a declared `FileInput`. The form automatically switches
to `multipart/form-data`; each uploaded file field is replaced with the tables
returned by its registered parser before JSON Schema validation. The current
spreadsheet parser accepts XLSX. It treats each non-empty worksheet as one table,
removes leading empty rows and columns, promotes the first remaining row to the
`columns` array, and returns the remaining cells in `rows`. This normalization is
spreadsheet-specific and must not be assumed for CSV, JSON, PDF, or other future
parsers. Original files are stored only after the transformed payload validates,
and table source metadata carries their resource-relative stored path.

## Model changes as an event journal

For inline editing, compose `Details` and `Form` in a `TableCell`. Seed
`Form.initialValues`; descendants can read the live `form.values` context for
defaults and previews. Use `SelectInput` for enum choices. `MatchPreview` supports
SQLite `like` matching (`%`, `_`, backslash escape, ASCII case folding), literal
exact/prefix matching, an optional `label`, and scopes over a complete supplied
dataset; never preview global changes against only one loaded page.
Declare `Form.onSuccess` as `refreshQueries` with the affected `queryIds` to
refresh results after a successful Form API write. Keep persisted corrections
in resource-owned event tables and apply them in views above source data.

Use an append-only field journal when entities need flexible attributes, history,
or reversible state without generating a table or update operation for every
form. A minimal journal row has:

```text
uuid        system-generated event id
created_at  system-generated event time
entity_uuid nullable reference to the affected entity
field       attribute name
value       nullable encoded attribute value
```

Creation omits `entity_uuid`; the inserted event's `uuid` becomes the new entity
id. Later events set `entity_uuid` to that id. For example, a title event creates
or renames an entity, a `done = "1"` event marks it complete, `done = null`
clears that mark, and `deleted = "1"` is a tombstone. Restrict allowed fields and
field/value combinations in JSON Schema rather than accepting arbitrary state
changes.

Produce the current entity projection in a resource-owned SQLite view:

1. Normalize the entity id with `coalesce(entity_uuid, uuid)`.
2. Rank events per normalized entity id and field by `created_at DESC`, with a
   deterministic tie-break such as `rowid DESC`.
3. Keep rank 1 for each field.
4. Pivot known fields into columns with conditional aggregation.
5. Derive creation/update timestamps from the journal.
6. Filter tombstoned entities in the view or query while retaining their events.
7. Order the final GraphQL query by entity creation time when UI order must stay
   stable across updates.

SQLite does not provide a dynamic pivot that creates arbitrary output columns,
so the read-model view must explicitly enumerate the fields the UI queries. This
is intentional: the journal can remain generic while the read contract stays
typed and predictable.

When the base entities come from an external connector, never update, copy over,
or otherwise mutate the source rows merely to attach user-owned state. Store the
same append-only attribute events in the resource's SQLite database, using a
stable external entity key in place of `entity_uuid`. Build a read model that
combines the latest user attributes with the external entities through the
composition mechanisms already exposed by the installed runtime. If cross-source
composition is not currently declarable, keep the datasets separate and report
that missing runtime capability; do not implement a connector or UI-side join as
part of resource authoring. Keep provenance clear: external fields remain
source-owned, journal fields remain user-owned, and a missing or deleted source
entity does not erase the user's event history.

Choose the reference key carefully. Prefer an immutable upstream id namespaced
by source or connection. If no stable id exists, define a documented deterministic
key from stable source fields and acknowledge that source identity changes may
orphan annotations. Enforce the key shape and allowed attribute events in JSON
Schema just as for locally created entities.

### Use the SQLite dbt journal macros

Declare `datapath_browse` as a local dbt package from
`DATAPATH_DBT_PACKAGES_ROOT`. The package README documents the full macro
contracts and Todos shows the Form API wiring in its resource declarations.

- Use `datapath_browse.wide('events', row_id='entity_id', field='field',
  version='version', value='value', column_order=['title', 'done'])` for the
  latest value per field. Reserve columns needed by the UI in `column_order`.
  On a view, supply a unique `order_by` column to break ties.
- When the resource receives wide snapshots, normalize them with
  `datapath_browse.to_journal('snapshots', row_id='entity_id',
  version='version', fields=['title', 'done'])`. It emits `row_id`, `field`,
  `version`, `value_json`, and `override`. A SQL NULL snapshot cell becomes
  JSON text `null`. Encode direct form edits in the same JSON representation.
- For overrides, apply `datapath_browse.with_priority('events', row_id='row_id',
  field='field', version='version', override='override')`. Declare ordinary
  events (NULL or empty override), `set` (pin), and `release` in the write
  schema. Enforce unique non-null versions per row and field across inputs.
  Read all rows ordered by the original version for history. A pin wins until
  released or superseded by a newer pin. For the wide view, filter to
  `effective_version is not null` and use it as the version. `is_current`
  identifies the winning event.

Keep event examples in test fixtures, and submit resource data through the
declared Form API types. Build against empty storage first and test ordinary
writes, pin, newer ordinary writes, release, and history before publishing.

## Verify writable resources

After validation, verify the complete declared path rather than only the form
endpoint:

1. Open the resource UI and submit a valid form.
2. Confirm `/api/forms` returns the transformed request payload and the stored
   row receives a generated `uuid` and `created_at`.
3. Confirm an invalid action receives a validation error and writes no row.
4. Execute the indexed GraphQL query through the running Hasura endpoint.
5. Reload the UI and confirm the projection is unchanged.
6. Exercise every declared state transition, including nullable clear events,
   rename, and tombstone behavior when present.
7. Confirm a storage or view initialization failure is reported as a server
   failure rather than a validation error.

Use only source declarations to correct failures. If verification shows that a
component, schema feature, connector behavior, or projection mechanism is not
supported by the installed runtime, stop at that boundary and report the needed
runtime capability separately.
