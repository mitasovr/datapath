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

Use public contracts for behavior and project configuration for bindings.
An authorized exact GraphQL root can be supplied through
[`workerQueryFields`](24-resource-ui.md). An access grant alone says
nothing about optional fields. Use [GraphQL introspection](24-resource-ui.md#worker-permissions)
to discover published fields. All Workers can see role-visible schema metadata
independently of their data grants. Keep permission failures and incomplete data
visible. A navigation link to a registered resource root grants no access
and must not drive business logic.

Before changing either side, check whether substituting a different
implementation of the same contract would require a code edit. Verify a
substitute, a missing binding and unsupported optional features. Inspect
both sources and shipped artifacts. If a capability is missing, describe
the gap and obtain the user's decision before changing a shared contract,
adding permissions or introducing another path.

## Resource data locations

Durable data belongs to a resource, not to a runtime instance. The project may
declare a default data root and may override the root for an individual resource:

```json
{
  "version": 1,
  "id": "analytics",
  "defaultResource": "home",
  "data": {"path": "../.datapath-data"},
  "resources": [
    {"path": "resources/home", "prefix": "home"},
    {
      "path": "/other/repository/reports",
      "prefix": "reports",
      "data": {"path": "/srv/datapath/reports"}
    }
  ]
}
```

Resolution order is the resource entry's `data.path`, then the project
`data.path` plus the resource ID, then the system project-data directory plus
the resource ID. Relative paths resolve from the project directory. The
resource-local `storage.path` remains relative to the resolved resource root.
Changing an instance name therefore does not select a different database.

Instance state still owns compiled artifacts, connector and engine metadata,
ports, diagnostics, and watcher state. Removing a resource from a project does
not delete its durable data. Concurrent writers to one resource root are not a
supported production topology; explicit locking is deferred while multiple
instances remain a debugging facility.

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

Example structure:

```text
.datapath/
  project.json
  resources/
    news_feed/
      index.json
      graphql/
        feed.graphql
        article-count.graphql
      hasura/
        subgraph.hml
        metadata/
      dbt/
        models/
          daily_article_count.sql
      connectors/
        feed.yaml
      ui/
        dashboard.json
        app.jsx
        app.module.css
        bundle.js
        bundle.css
      routes.json
      proxy/
        source.json
```

Not every directory is required. A data-only resource can omit the UI entirely.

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
for dependency pins and offline validation. The project and route tree have
their own numeric `version` fields.

```json
{
  "manifestVersion": 1,
  "version": "0.1.0",
  "id": "news_feed",
  "ui": {"script": "ui/bundle.js", "styles": "ui/bundle.css"},
  "routing": {"file": "routes.json"},
  "queries": [{"id": "feed", "file": "graphql/feed.graphql"}],
  "storage": {"driver": "sqlite", "path": "news.sqlite"},
  "eventSource": "resource_events",
  "hasura": "hasura/subgraph.json"
}
```

`routing.file` optionally references a versioned, resource-relative route tree.
Route paths are always relative to the resource mount point; absolute paths and
`.` or `..` path segments are invalid. Route IDs are stable within the complete
tree, while each node may define an index route or contain
ordered child routes:

```json
{
  "version": 1,
  "root": {
    "id": "root",
    "children": [
      {"id": "index", "index": true},
      {"id": "article", "path": "articles/:articleId"}
    ]
  }
}
```

The compiler rejects duplicate route IDs,
colliding sibling paths, multiple index children, malformed dynamic segments,
and route files that escape their resource directory. Compiled frontend
resources contain the script, optional styles and validated route tree.

The web runtime matches the browser pathname against the compiled tree. Static
routes take precedence over dynamic siblings, path parameters are URL-decoded,
and index children match an exhausted parent path. All matching routes share the resource UI.
An unchanged script and stylesheet keep the same Worker across URL changes.
Unknown paths render a not-found state. Without a route tree, the resource UI handles the resource prefix and its paths.

Route nodes may also declare typed page state stored in URL query parameters:

```json
{
  "id": "analytics",
  "path": "analytics",
  "search": {
    "interval": {
      "type": "enum",
      "values": ["1h", "24h", "7d"],
      "default": "24h"
    },
    "tag": {
      "type": "array",
      "items": {"type": "string", "allowEmpty": false},
      "default": []
    }
  }
}
```

Supported scalar types are `string`, `enum`, `integer`, `number`, and
`boolean`. Arrays use repeated query keys, for example
`?tag=backend&tag=urgent`. Declarations are inherited along the active route
chain; a descendant cannot redeclare a name owned by an ancestor. Resources
that use the same public query key must declare compatible URL contracts so
that cross-resource navigation cannot reinterpret a preserved value.

The host validates route declarations during compilation. React reads the
current URL through `window.location` and owns the search parameter encoding,
defaults and UI state. See [resource location](24-resource-ui.md#resource-location).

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

The CLI provides `init`, `validate`, `dev`, project resource editing, and named local
`start`, `restart`, `stop`, `status`, `logs`, and `config` commands. Validation
supports human-readable and JSON diagnostic reports with stable diagnostic
codes. The lower-level data runtime also provides compilation, candidate
promotion, lifecycle, logs, and configuration operations. Instance state and
compiled files live outside source repositories. Each instance binds one
project; automatic watch mode, candidate health checks, promotion, and rollback
are implemented.

## Delivery modes

Local and remote resource delivery share validation and compilation but use
different transports:

| Mode | Source | Intended behavior | Status |
| --- | --- | --- | --- |
| Development | current project path | temporary watch and fast feedback | partially implemented by `dev` |
| Persistent local | one bound project path | automatic validated rebuild after file changes | implemented |
| CI or remote | immutable resource bundle | authenticated, revisioned, atomic deployment | not implemented |

Following a local path does not mean loading partially written files into live
services. The runtime must debounce changes, create a consistent candidate
snapshot, validate and compile it, and retain the last known good build if the
candidate fails.

UI-only edits use a fast publication path. The watcher compiles into temporary
storage and compares every backend output with the active compilation. If the
backend, GraphQL documents, and nginx root redirect are unchanged, it publishes
only frontend declarations, without a candidate runtime or container restarts.
Diagnostics report `mode: "frontend-only"`. Backend, GraphQL document, and root
redirect changes retain the full candidate validation/promotion path.

Frontend compilation also emits immutable `snapshots/<revision>/` files and an
atomic `/runtime/revision.json` commit pointer. The pointer is installed after
the complete generation; previous snapshots remain available for in-flight
requests until a full runtime promotion replaces the compilation tree. Legacy
`index.json` and `resources/*.json` paths remain available.

The standard frontend reads the revision pointer once on page load. In
`datapath dev`, the browser checks it every second (`cache: no-store`).
On change it loads the entire new generation before updating React state. It
does not reload the document or modify the current URL; typed search state,
including sorting, stays authoritative. Unchanged revisions do not refetch the
resource payloads. Failed fetches keep the last working configuration and retry;
invalid source declarations are never published. Resource objects with unchanged
content retain their identity. A frontend bundle update itself still requires
loading the new application once. Declaration edits update live in dev;
reload the page to pick them up in the standard frontend.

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

A resource can own one DuckDB file with a Form API journal, virtual REST
tables and dbt views. For writes declare `path`, nonempty `dataTypes` and a dbt
project. Add `hasura` only for GraphQL publication and `manifest` only for REST. Without forms, choose either `manifest`
(in-memory REST) or `path` (existing read-only file). See [DuckDB driver configuration](duckdb-rest.md#datapath-driver).
Use the [journal projection](21-append-only-field-journals.md#user-changes-to-source-data)
when users annotate, override or otherwise change what they see.

## Selecting models for Hasura

Start with the resource's consumers. For each page, report, or external GraphQL query, identify the tables or views, fields, filters, ordering, and read role it needs. Declare the models and permissions in the subgraph referenced by `index.json`. Creating a table in SQLite does not expose it through GraphQL.

The task tracker reads the `task_timeline` projection. The table browser uses `browse_table` for published collections.

For a nested query, declare a relationship in the resource subgraph. The compiler rejects a relationship whose target model or command belongs to a different subgraph. Omit the target’s `subgraph` to use the current subgraph. Choose the cardinality, specify the source and target fields, and check target uniqueness for object relationships. Verify the consumer role can read the target fields and preserve existing root field names. Run `datapath validate` and execute the relevant query under the consumer role.
