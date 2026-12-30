# Resource authoring

Read this reference when creating or changing a Datapath project or resource.

## Choose a resource directory

Create a directory such as `resource/` and put `index.json` directly inside
it. Keep the existing layout when updating a package. A local application
consists of the selected root package and its reachable dependencies.
For CLI publication follow the [standalone workflow](publishing.md).

For local development, create a resource store or use an existing one.
The store can be empty for a standalone resource. For each dependency the
CLI reads `<store>/<id>/<version>/index.json` using the exact version in
the consuming package's `dependencies`. Validate after each coherent edit.

```sh
mkdir -p store
datapath validate --resource ./resource --resource-store ./store --json
```

Keep the installation's working directory outside the packages and store.
Only SQLite declares a relative `storage.path` in the resource. Preserve the existing
working directory and root ID when updating an installation. Back up user
data before a migration. See [runtime diagnostics](diagnostics.md) for
instance checks and restart options.

Inspect the versioned schemas and a nearby working resource before adding new
declaration kinds. Prefer native formats where Datapath already delegates to a
platform, such as GraphQL documents, SQL and Hasura OpenDD.

Keep the data layer declarative. For any UI work follow
[React resource UI](react-resource-ui.md). Store JSX or TSX, styles and built
worker assets in the resource. Keep build helpers and tests outside it.
Do not change runtime contracts or other resources to make the UI work.

## Resource index

Keep local interactions in React state. For paginated tables, use allowlisted
sort fields and directions, stable tie-breakers and GraphQL variables for
server-side sorting. Use Worker location and history within the resource prefix for deep links,
Back/Forward navigation and shared filters.

The resource `index.json` is the inventory. Add a file to the index only when it
exists and is part of the resource. Keep ids lowercase and stable. Resource,
subgraph, connection and query identities must remain
collision-safe inside the project.

For managed DuckDB, omit `storage`. Put SQL models in `dbt/models/` and
CSV seeds in `dbt/seeds/`. Either works independently. Use `ref()` between
nodes. The runtime supplies the project configuration, `datapath_duckdb`
profile and standard `datapath_browse` dependency in disposable builds.
Use an optional `dbt/dbt_project.yml` only for supported overrides. Keep
the generated schema and file binding. Use top-level `restMounts` with
`restConnectors` and `restConnections`. Keep journals separate from seeds.
Verify a second deployment preserves existing events. Database setup grants
no GraphQL access. Existing SQLite resources keep their explicit declarations.

For a resource with SQLite and Hasura, follow these steps.

1. Declare the SQLite database and dbt models.
2. Keep credentials out of committed config.
3. Put repeatable relational preparation in SQL views.
4. Give the Hasura subgraph a valid `graphql.scope`.
5. Expect GraphQL entities to be composed under
   `resource__scope__entity` naming.

Do not reproduce compiler output in source files and do not infer that a valid
declaration is operational until the runtime health and requested query pass.

## Declare a writable form resource

The following example uses SQLite. Declare the data contract in the resource. Build its UI with React in
ResourceWorker. See the [included example](../assets/pricing/index.json) and its
[Hasura subgraph](../assets/pricing/hasura/subgraph.json).

The normal resource-local files are:

```text
<resource>/
  index.json
  ui/app.jsx
  ui/app.module.css
  ui/bundle.js
  ui/bundle.css
  schemas/<data-type>.schema.json
  dbt/dbt_project.yml
  dbt/packages.yml
  dbt/models/<table-or-view>.sql
  graphql/<query>.graphql
  hasura/subgraph.json
```

Declare their relationships in `index.json`:

- In `index.json`, declare {"ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}}. Omit `styles` for an unstyled screen.
- `queries` indexes each GraphQL document used by UI components.
- `storage` declares `driver: "sqlite"`, a resource-relative database `path`. Keep the path portable; never write an absolute path.
- `dataTypes` contains inline declarations with `type`, `schema`, `table` and optional `writeCheck`.
- `hasura` points to the resource-owned OpenDD declaration.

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
`type`. An optional `writeCheck` names a dbt view returning `uuid` and text `message` per violation. For a single object, a violation for its UUID rolls back the write to that destination. Legacy message-only views check the entire relation.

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
- send JSON values matching the schema, including numbers and booleans.

Only the schema's top-level properties become table columns. Supported logical
types are string, integer, number, boolean, UUID-formatted string, object, and
array; objects and arrays are stored as JSON. Do not depend on conditional
subschemas to introduce columns absent from top-level `properties`.

Use the worker fetch bridge to post typed JSON and refresh the GraphQL
projection on success. Report missing controls or upload support to the author.
Server-side file ingestion via multipart is separate from the Worker API.

## Model changes as an event journal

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

Use a disposable test fixture for mutations and failure scenarios. Only write
to live data with authorization. Verify the complete path:

1. Exercise the React action that submits a valid JSON entity.
2. Confirm `/api/forms` returns the transformed request payload and the stored
   row receives a generated `uuid` and `created_at`.
3. Confirm an invalid action receives a validation error and writes no row.
4. Execute the indexed GraphQL query through the running Hasura endpoint.
5. Reload the UI and confirm the projection is unchanged.
6. Exercise every declared state transition, including nullable clear events,
   rename, and tombstone behavior when present.
7. Confirm a storage or view initialization failure is reported as a server
   failure rather than a validation error.

Correct failures in resource sources and rebuild affected UI assets. If verification shows that a
component, schema feature, connector behavior, or projection mechanism is not
supported by the installed runtime, stop at that boundary and report the needed
runtime capability separately.
