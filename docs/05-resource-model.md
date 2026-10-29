# Resource model and runtime boundary

Status: MVP 1 contract, version 1, updated 2026-10-14.

For the schema-driven write protocol and declarative form grouping contract,
see [Form API contract](16-form-api.md).
For the optional event-modeling pattern built on that generic contract, see
[Append-only field journals](21-append-only-field-journals.md).
For the shared Rust crates and platform adapter contract, see
[Cross-platform runtime boundary](17-cross-platform-runtime-boundary.md).

## Purpose

The runtime is a universal compiler and executor for file-based declarations. It does not distribute specific user databases, Steampipe plugins, Airbyte connectors, GraphQL operations, or dashboards. These entities are described in the user's project and grouped into resources.

A coding agent follows skills to create and modify resources, invoke the CLI, restart the runtime, and verify the resulting data application. There is no administrative UI or control panel.

## Resource

A resource is a portable package describing a coherent set of related data-application details. Its entry point is an index file. A resource may contain:

- databases and sources, using PostgreSQL in the MVP and later other sources supported by Hasura and the runtime;
- Hasura subgraphs, metadata, and permissions;
- GraphQL operations;
- SQL operations and views for data preparation;
- json-render UI;
- visualizations and data bindings;
- references to Steampipe plugins;
- Airbyte connector and synchronization declarations;
- custom plugins and connectors;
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
      sql/
        daily-article-count.sql
      ui/
        page.json
      visualizations/
        articles-by-day.json
        articles-by-day.vl.json
      steampipe/
        plugins.json
      airbyte/
        sync.json
        connectors/
      proxy/
        source.json
```

Not every directory is required. A resource may contain only a GraphQL operation and a visualization, or only a source declaration.

## Strict declarative boundary

Resource source directories contain declarations only. Supported native formats
such as SQL, GraphQL, JSON Schema, Hasura OpenDD, and Vega/Vega-Lite remain
declarative inputs even when the runtime executes the resulting plan. Do not put
shell scripts, Python, JavaScript, TypeScript, test runners, build helpers, or
other executable application code under `.datapath/resources/<resource>/`.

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

Version 1 example:

```json
{
  "version": 1,
  "id": "news_feed",
  "entrypoint": {"interface": "dashboard"},
  "interfaces": [{"id": "dashboard", "file": "ui/dashboard.json"}],
  "queries": [{"id": "feed", "file": "graphql/feed.graphql"}],
  "visualizations": [{"id": "articles_by_day", "file": "visualizations/articles-by-day.json"}],
  "steampipe": "steampipe/plugins.json",
  "sql": ["sql/daily-article-count.sql"],
  "hasura": "hasura/subgraph.json"
}
```

Version 1 JSON Schemas are stored in `runtime/contracts/schemas`. Semantic rules that cross file boundaries are enforced by `datapath validate`.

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

The runtime may transform user declarations into any suitable internal representation, including Hasura metadata, Steampipe configuration, Airbyte job definitions, an optimized UI specification, or one execution plan.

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
| json-render | Native UI specification with platform references |
| Vega/Vega-Lite | Native specification inside a platform visualization declaration |
| Airbyte | Orchestration DSL; custom connectors remain in native Airbyte format |
| Steampipe | DSL for plugin selection, versions, connections, and composition |
| Proxy | Platform DSL when no suitable external contract exists |

## External plugins and connectors

The runtime contains Steampipe and Airbyte adapters, but not a catalog of user integrations. A resource may reference a registry integration, pin its version, specify runtime parameters, read secret values from the environment, or reference a local user implementation.

Conceptual secret reference:

```json
{
  "token": {"$env": "NEWS_API_TOKEN"}
}
```

The runtime must validate that the variable exists without disclosing its value in diagnostics or generated files whenever possible.

## UI and visualization

json-render describes interface structure but must not contain application-specific data-fetching logic. A UI component refers to a visualization by stable identifier.

A visualization is a platform wrapper around a particular renderer. It connects data operations, variables and bindings, result selection, renderer datasets, and the renderer's native specification.

```json
{
  "version": 1,
  "id": "articles_by_day",
  "renderer": "vega-lite",
  "data": {
    "source": "graphql",
    "queryId": "article_count",
    "endpoint": "/graphql",
    "resultPath": ["data", "news__feed__articles_by_day"]
  },
  "spec": {"$file": "articles-by-day.vl.json"}
}
```

Vega-Lite is the first visualization adapter, but the model must not assume it will remain the only one.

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

The CLI provides `init`, `validate`, `dev`, source registration, and named local
`start`, `restart`, `stop`, `status`, `logs`, and `config` commands. Validation
supports human-readable and JSON diagnostic reports with stable diagnostic
codes. The lower-level data runtime also provides compilation, candidate
promotion, lifecycle, logs, and configuration operations. Instance state and
compiled files live outside source repositories. Multiple registered projects,
automatic watch mode, candidate health checks, promotion, and rollback are
implemented.

## Delivery modes

Local and remote resource delivery share validation and compilation but use
different transports:

| Mode | Source | Intended behavior | Status |
| --- | --- | --- | --- |
| Development | current project path | temporary watch and fast feedback | partially implemented by `dev` |
| Persistent local | registered project paths | automatic validated rebuild after file or Git changes | not implemented |
| CI or remote | immutable resource bundle | authenticated, revisioned, atomic deployment | not implemented |

Following a local path does not mean loading partially written files into live
services. The runtime must debounce changes, create a consistent candidate
snapshot, validate and compile it, and retain the last known good build if the
candidate fails.

Hasura subgraphs may be authored, tested, and compiled independently. A shared
runtime can reuse unchanged subgraph artifacts, but it must validate final
supergraph composition before activating the common GraphQL endpoint.

## Open questions

- migration rules for future declaration versions;
- collision-safe project and resource identities across repositories;
- dependencies and references between resources;
- compilation order and service lifecycle;
- environment-reference and secret schema;
- version pinning, acquisition, and trust for external plugins and connectors;
- representation of Airbyte and other stateful connector operational state;
- static GraphQL result typing beyond explicit `resultPath` mappings;
- expansion of visualization adapters;
- migration between declaration versions.
