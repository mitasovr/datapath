# Resource model and runtime boundary

Status: MVP 1 contract, version 1, updated 2026-10-14.

For every new resource UI, follow [React in ResourceWorker](24-resource-ui.md).
Interface files reference the React bundle and optional stylesheet directly.

For the schema-driven write protocol,
see [Form API contract](16-form-api.md).
For the optional event-modeling pattern built on that generic contract, see
[Append-only field journals](21-append-only-field-journals.md).
For the shared Rust crates and platform adapter contract, see
[Cross-platform runtime boundary](17-cross-platform-runtime-boundary.md).

## Purpose

The runtime is a universal compiler and executor for file-based declarations. It does not distribute specific user databases, Airbyte connectors, GraphQL operations, or dashboards. These entities are described in the user's project and grouped into resources.

A coding agent follows skills to create and modify resources, invoke the CLI, restart the runtime, and verify the resulting data application. The current MVP has no administrative UI or control panel.

In the [target architecture](17-cross-platform-runtime-boundary.md#project-selection-and-state-ownership),
resources own persistent application state. The stateless runtime executes
one application instance at a time from a root resource and its dependencies.

## Runtime ownership

Resources run on a shared Datapath runtime supplied by the platform. Resource
developers have access only to their resource project and the published
interfaces of the installed runtime. Access to runtime source code, internal
services, deployment configuration, and release controls belongs to the
platform maintainers.

Implement resource features using the installed runtime's supported
declarations and interfaces. For example, declare a resource-owned SQL view
and a Hasura model, then query the model through the shared `/graphql`
endpoint. A new endpoint, operation in a runtime-supplied connector, or UI
primitive is a platform capability that maintainers design and release
separately. Resource developers can use it once the installed runtime exposes
it.

## Resource independence

Each resource owns its UI, SQL, metadata and data. A consumer must not
recognize a particular producer by ID, label, route, query root or private
schema. A producer must not change its behavior for a particular consumer.
This includes optimizations, defaults, display names, errors and fallbacks.
Moving a special case to a shared helper or the runtime preserves the coupling.

Use public contracts for behavior and verify the host’s effective bindings.
The root launcher does not grant cross-resource query access. A grant alone says
nothing about optional fields. Use [GraphQL introspection](24-resource-ui.md#worker-permissions)
to discover published fields. All Workers can see role-visible schema metadata
independently of their data grants. Keep permission failures and incomplete data
visible. Navigation grants no access. The root owns the application's page
routes and decides where to expose dependency contributions.

Before changing either side, check whether substituting a different
implementation of the same contract would require a code edit. Verify a
substitute, a missing binding and unsupported optional features. Inspect
both sources and shipped artifacts. If a capability is missing, describe
the gap and obtain the user's decision before changing a shared contract,
adding permissions or introducing another path.

## Resource data locations

Pass a dedicated working directory with `--work-dir`. Keep it outside the
root package and store. The installation retains data by root ID, including
the data of its dependencies. SQLite resources declare a relative `storage.path`. DuckDB storage is automatic.
To preserve existing data, follow the [ownership and migration rules](09-source-lifecycle.md#ownership-model)
before changing the working directory, storage driver or filename.

## Resource

A resource is a portable package describing a coherent set of related data-application details. Its entry point is an index file. A resource may contain:

- databases and sources, including SQLite databases with resource-owned dbt models;
- Hasura subgraphs, metadata, and permissions;
- GraphQL operations;
- SQL operations and views for data preparation;
- versioned `contractMappings` that bind a recognized source format to a stable
  contract and a resource-owned staging view;
- React UI source, styles and built ResourceWorker assets;
- Airbyte connector and synchronization declarations;
- source-specific proxy and transformation configuration.

Choose a directory for the package and put `index.json` directly inside it.
For example, the [shop root](../examples/shop/app/) contains these files.

```text
app/
  index.json
  ui/
    app.jsx
    shop.module.css
    bundle.js
    bundle.css
```

Pass the root directory to `--resource`. The CLI reads its dependencies from
`<store>/<id>/<version>/index.json`. Keep each dependency in its own
package. See [the shop layout](01-system-overview.md#resource-as-the-entry-point).

A data-only resource can omit the UI entirely.

## Strict declarative boundary

Keep data, connectors and service configuration declarative. The web UI
is the exception. Store React source, imported UI modules, styles and the
built browser bundle in the resource's UI directory. Keep shell scripts,
Python, build helpers, test runners and unrelated programs outside resources.
Use [the React guide](24-resource-ui.md) for the build and verification steps.

Repository tests may validate a resource from outside the resource directory.
They may invoke `datapath validate`, compile declarations, run an isolated
runtime, query declared GraphQL operations, and inspect rendered behavior. If a
resource invariant needs a durable test but the installed declaration
vocabulary cannot express it, treat declarative test support as a separate
runtime capability. Discuss and design that capability explicitly; do not
smuggle an executable test into the resource.

When an existing resource contains executable code, review that case
individually before moving or deleting it. A repository test, a runtime plugin,
and a user-supplied connector have different ownership and packaging
requirements; none becomes a resource declaration merely because it is stored
under the resource path.

## Index file

`index.json` lists a resource's contents and relationships. It does not need to inline configuration: large or native specifications remain in separate files.

Every resource declares its format with `manifestVersion` (integer `1`) and
its release with `version` (exact SemVer). See [local resource graphs](resource-graph.md)
for dependency pins and offline validation.

```json
{
  "manifestVersion": 1,
  "version": "0.1.0",
  "id": "news_feed",
  "ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"},
  "queries": [{"id": "feed", "file": "graphql/feed.graphql"}],
  "storage": {"driver": "sqlite", "path": "news.sqlite"},
  "eventSource": "resource_events",
  "hasura": "hasura/subgraph.json"
}
```

### Page paths

The root React UI selects pages using `window.resourcePath`. The value is
relative to the application mount and always begins with `/`. At the mount
itself the value is `/`. For example, `/org/shop/basket?view=compact` under
`/org/shop` gives the root `/basket` and `window.location.search` contains
`?view=compact`. Embedded providers receive no page path.

Keep path matching, query parsing, defaults and unknown-page handling in the
resource UI. The host checks URL boundaries and protects service endpoints.
The manifest has no page declarations. When migrating, remove `routing` from
`index.json` and move any remaining URL logic into React. See
[resource location](24-resource-ui.md#resource-location).

### File imports

Form API passes uploaded spreadsheets and delimited files as ordered tables
with column names and cell values. PDF uploads provide a document layout.
The selected data type owns the payload schema and the SQLite destination.
A resource can use dbt models to interpret the stored payload and expose
queryable rows. The Uploader resource exposes uploaded file metadata through
its `ready_events` view.

See [Form API](16-form-api.md) for request shapes and limits.

## Source and derived files

Resource files are the source of truth. The runtime performs these stages:

```text
resource declarations
        ↓
discovery and validation
        ↓
dependency graph
        ↓
execution plan
        ↓
native service configuration
        ↓
running services and data application
```

The runtime may transform user declarations into any suitable internal representation, including Hasura metadata, Airbyte job definitions, an optimized UI specification, or one execution plan.

Derived files are reproducible from resources, are not edited by users or agents, are not a second source of truth, may live in a cache directory or Docker volume, and may be deleted and rebuilt.

## Native formats and custom DSLs

The system does not attempt to replace every external format with one language.

1. Use an external system's native file format when it fully describes the required entity.
2. Introduce a thin custom DSL when selection, composition, cross-system references, environment resolution, or lifecycle orchestration is required.
3. Compile the custom DSL into native configuration.
4. Do not wrap or modify native specifications without a concrete need.

| Area | Source format |
|---|---|
| Hasura | Primarily native Hasura format |
| GraphQL | Native `.graphql` files |
| SQL | Native `.sql` files |
| React in ResourceWorker | JSX, CSS and built browser assets with a JSON mount |
| Resource UI | React bundle and optional stylesheet |
| Airbyte | Orchestration DSL; custom connectors remain in native Airbyte format |
| Proxy | Platform DSL when no suitable external contract exists |

## External connectors

A resource can publish an `airbyte.sync` event for one named connection to a YAML source or a [read-only SQLite source](resource-events.md#read-only-sqlite-source). See [manual snapshots](resource-events.md#manual-airbyte-snapshots) for the execution and persistence contract.

Conceptual secret reference:

```json
{
  "token": {"$env": "NEWS_API_TOKEN"}
}
```

The runtime must validate that the variable exists without disclosing its value in diagnostics or generated files whenever possible.

## UI and visualization

Use React inside `ResourceWorker` for every screen. Declare a single `ui` object
in the resource’s `index.json`. Its `script` and optional `styles` paths are relative
to the resource directory. All routes share this Worker. Component trees,
`$file` wrappers and declarative UI actions are rejected. Keep layout, state,
events and data access in the resource.

```json
{"ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"}}
```

See [React resource UI](24-resource-ui.md) for asset limits, permissions
and lifecycle. The [table browser guide](131-table-browser.md) describes
how the React interface reconstructs rows from published models.

## Contract between skills and runtime

Skills do not implement compilation or validation through prose instructions. They teach an agent to use a stable CLI and create resource files.

```text
agent + skills
    ↓ create or update
resource declarations
    ↓ validate, compile, start, or reload
CLI and runtime
    ↓ render
user data application
```

Use `datapath validate --resource <root> --resource-store <store> --json`
to check the root and its dependencies. The CLI reports stable diagnostic
codes. The [lifecycle guide](09-source-lifecycle.md#cli-lifecycle) describes
the additional inputs for starting a named installation.

## Delivery modes

For a local checkout, start from the root directory. Rebuild changed UI
assets and restart the same instance to apply source edits. The root
launcher does not watch source directories. For an installed application,
the [management API](25-resource-management-api.md) supports replacing
the root package with revision checks.

Frontend compilation also emits immutable `snapshots/<revision>/` files and an
atomic `/runtime/revision.json` commit pointer. The pointer is installed after
the complete generation; previous snapshots remain available for in-flight
requests until a full runtime promotion replaces the compilation tree. Legacy
`index.json` and `resources/*.json` paths remain available.

The standard frontend reads the revision pointer once on page load. In
`datapath dev`, the browser checks it every second (`cache: no-store`).
On change it loads the entire new generation before updating React state. It
preserves the current document and URL, including search parameters for sorting. Unchanged revisions do not refetch the
resource payloads. Failed fetches keep the last working configuration and retry;
invalid source declarations are never published. Resource objects with unchanged
content retain their identity. Reload the standard frontend after
publishing a new revision.

Hasura subgraphs may be authored, tested, and compiled independently. A shared
runtime can reuse unchanged subgraph artifacts, but it must validate final
supergraph composition before activating the common GraphQL endpoint.

## Open questions

- migration rules for future declaration versions;
- collision-safe resource identities inside a project;
- compilation order and service lifecycle;
- environment-reference and secret schema;
- version pinning, acquisition, and trust for external connectors;
- representation of Airbyte and other stateful connector operational state;
- static GraphQL result typing beyond explicit `resultPath` mappings;
- expansion of visualization adapters;
- migration between declaration versions.

## DuckDB storage

The application owns the DuckDB file. Omit `storage` and put SQL models
in `dbt/models` or CSV seeds in `dbt/seeds`. The runtime supplies the dbt
configuration, standard package and `dp_<resource_id>` schema. Declare
`dataTypes` for journals, top-level `restMounts` for REST and `hasura`
for GraphQL publication as needed. See [DuckDB driver configuration](duckdb-rest.md#datapath-driver).
Use the [journal projection](21-append-only-field-journals.md#user-changes-to-source-data)
when users annotate, override or otherwise change what they see.

## Selecting models for Hasura

Start with the resource's consumers. For each page, report, or external GraphQL query, identify the tables or views, fields, filters, ordering, and read role it needs. Declare the models and permissions in the subgraph referenced by `index.json`. Creating a table in SQLite does not expose it through GraphQL.

The task tracker reads the `task_timeline` projection. The table browser uses `browse_table` for published collections.

For a nested query, declare a relationship in the resource subgraph. The compiler rejects a relationship whose target model or command belongs to a different subgraph. Omit the target’s `subgraph` to use the current subgraph. Choose the cardinality, specify the source and target fields, and check target uniqueness for object relationships. Verify the consumer role can read the target fields and preserve existing root field names. Run `datapath validate` and execute the relevant query under the consumer role.
