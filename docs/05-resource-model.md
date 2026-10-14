# Resource model and runtime boundary

Status: architectural hypothesis, 2026-10-14. Concrete schemas and field names are not yet approved.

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

## Index file

`index.json` lists a resource's contents and relationships. It does not need to inline configuration: large or native specifications remain in separate files.

Conceptual example:

```json
{
  "version": 1,
  "id": "news_feed",
  "hasura": ["hasura/subgraph.hml"],
  "queries": [{"id": "feed", "file": "graphql/feed.graphql"}],
  "integrations": {
    "steampipe": "steampipe/plugins.json",
    "airbyte": "airbyte/sync.json"
  },
  "visualizations": ["visualizations/articles-by-day.json"],
  "interfaces": ["ui/page.json"]
}
```

The final contract must define stable identifiers, relative references, namespaces, versions, and rules for composing multiple resources.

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
  "id": "articles_by_day",
  "renderer": "vega-lite",
  "queries": {
    "series": {
      "query": "../graphql/article-count.graphql",
      "select": "$.data.articles_by_day"
    }
  },
  "spec": {"$file": "./articles-by-day.vl.json"},
  "datasets": {
    "articles": {"$query": "series"}
  }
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

The minimal CLI contract is expected to include `init`, `validate`, `dev`, `status`, and per-resource diagnostics. Exact syntax will be defined while designing MVP 1.

## Open questions

- root directory name: `.datapath` or `.dataviz`;
- contracts for `project.json` and `index.json`;
- identifiers and namespaces when composing resources;
- dependencies and references between resources;
- compilation order and service lifecycle;
- environment-reference and secret schema;
- version pinning, acquisition, and trust for external plugins and connectors;
- representation of Airbyte and other stateful connector operational state;
- boundary between GraphQL resource, operation, view, and visualization;
- result mapping and GraphQL typing;
- expansion of visualization adapters;
- migration between declaration versions.
