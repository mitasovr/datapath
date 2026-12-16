# System concept and architecture

Status: working document, updated 2026-11-02.

See the [Datapath glossary](22-glossary.md) for shared terminology.

## Goal

The system consists of two distributed parts:

1. a local runtime that compiles file-based project declarations into configuration and an execution plan for the UI, Hasura, and other services;
2. a set of skills that teaches a coding agent to explore sources, create declarations, invoke the CLI, fix errors, and verify the result.

Users operate the system through a coding agent and project files. There is no separate administration interface, studio, or control panel. The browser UI is the user's resulting data application, not a platform-management interface. The agent does not generate application-specific frontend or backend code.

## Principles

1. **File-first:** all settings, permissions, relationships, UI, resources, and visualizations are described by files. JSON is preferred; native formats such as `.graphql` are allowed when they improve compatibility. Git is the source of truth.
2. **Databases store data, not configuration:** PostgreSQL is the primary source in the MVP; other sources supported by Hasura may be added later. Platform configuration does not belong in a database. Reproducible build artifacts, caches, and operational state are allowed, but they must not become a second configuration source of truth.
3. **Reuse, not rewrite:** use Hasura v3 for local GraphQL, relationships, and permissions; React in [ResourceWorker](24-resource-ui.md) for UI and inline SVG for charts; Steampipe for live external APIs; and later Airbyte/PyAirbyte for materialization.
4. **Thin integration layer:** preserve native specifications when they are sufficient, and introduce a custom DSL only for composition and orchestration that an external system cannot express.
5. **Agent-first:** skills teach the agent to use the CLI, schemas, and validators. Resource UI scripts run only inside SES in a dedicated Worker.
6. **Local-first:** use Docker Compose and support local development without a required cloud service. The author's working self-hosted Hasura v3 example is the basis for the integration.
7. **Security:** read-only by default, secrets outside committed JSON, server-side authorization, and query limits.

## System boundary

### What the runtime provides

- CLI, schemas, validators, compiler, and diagnostics;
- a planned explicit dependency graph for incremental rebuilds;
- ResourceWorker with React, plus legacy UI adapters for existing interfaces;
- implemented mechanisms for configuring and running Hasura and Steampipe;
- planned adapters for Airbyte and proxy services;
- environment-variable resolution without writing secrets into committed configuration;
- generation of reproducible derived configuration;
- Docker images, Compose, and lifecycle commands for compile, start, stop, and status;
- a single-project instance binding, live-reload supervisor, and planned remote
  deployment path.

The runtime knows how to install and run a declared plugin or connector, but it does not have to distribute a catalog of user-specific Steampipe plugins or Airbyte connectors.

### What belongs to the user's project

- resources and their index files;
- the list of databases and sources;
- Hasura subgraphs and metadata;
- GraphQL and SQL operations;
- references to existing Steampipe plugins and Airbyte connectors;
- custom plugins, connectors, and proxy configuration;
- UI, visualizations, mappings, and bindings;
- references to secrets through environment variables.

### What skills provide

The `setup`, `explore`, and `visualize` skills, followed later by `connect-source`, `ingest`, and `troubleshoot`, describe agent workflows. Deterministic work belongs in the CLI and runtime; skills must not reproduce compiler or validator logic as prose instructions.

## Resource as the entry point

The primary unit in a user project is a resource. A resource consists of an index file and a related directory that describe a coherent set of sources, operations, preparation steps, interfaces, and visualizations.

```text
.datapath/
  project.json
  resources/
    news_feed/
      index.json
      graphql/
      hasura/
      sql/
      ui/
      visualizations/
      steampipe/
      airbyte/
      proxy/
```

Not every directory is required. The set of supported entities will grow. See [05-resource-model.md](./05-resource-model.md) for the detailed model.

## Platform abstractions

- `ProjectManifest`: the runtime root, default resource, and resource paths with
  their URL prefixes.
- `ResourceManifest`: index of one resource and references to its declarations.
- `Resource`: GraphQL operation, variables, dependencies, and refresh rules.
- `View`: visualization specification and mapping from a resource result into a dataset.
- `Binding`: reference to state or to a resource or view result.
- `Action`: an allowed operation such as changing a filter, navigating, or refreshing, without arbitrary code.
- `FilterDeclaration` after MVP 1: description of an input required by a resource.
- `SourceAdapter` later: normalization of a source without an API into records for Airbyte or Steampipe.

Resource UI flows from React in a Worker through Happy DOM and filtered
Remote DOM updates into the host shadow root. The host mediates GraphQL
reads and Form API writes. See [React capabilities](24-resource-ui.md#react-capabilities).

Project build flow: `resource declarations → discovery and validation → dependency graph → execution plan → native service configuration → services`.

Example files for a simple resource:

```text
.datapath/
  project.json
  resources/
    sales/
      index.json
      hasura/*.json
      graphql/*.graphql
      ui/app.json
      ui/app.jsx
      ui/app.module.css
      ui/bundle.js
      ui/bundle.css
```

The version 1 project root directory is `.datapath`.

## Projects, resources, and runtime instances

Project repositories contain committed `.datapath` declarations and remain the
source of truth. Installed runtime code and operational state do not live inside
those repositories. The CLI stores named local instance state under the user's
application-data directory.

One runtime instance is bound to exactly one project. The project manifest may
reference resources using relative paths or absolute paths in other
repositories, so cross-repository reuse does not require multiple project roots.
The project owns each resource's URL prefix and selects one `defaultResource`.
A resource remains portable: it does not declare its project, prefix, or default
status and does not import another resource.

Each project change is validated and compiled as a consistent candidate
snapshot; only a successful candidate replaces the active build. CI and remote
instances will use immutable project bundles because a remote runtime cannot
follow a local path.

Hasura subgraphs are developed and compiled independently. Activation in the
shared GraphQL endpoint still includes supergraph composition validation so that
global objects, names, connector schemas, and cross-subgraph relationships remain
consistent. Runtime state stores one project binding, not a second resource or
project registry.

## Shared filters: architectural direction for MVP 2+

A resource declares filters from a predefined catalog: date range, single-select, multi-select, checkbox, numeric range, and others. A filter has a `slug`, type, display properties, and a mapping into GraphQL variables. Compatible declarations from different resources that share a `slug` are merged into one visible input. For example, one date picker can control sales and order operations even when their variable names differ.

```json
{
  "resource": "orders",
  "filters": [{
    "slug": "period",
    "input": "date-range",
    "variableBindings": {"from": "start", "to": "end"}
  }]
}
```

Open questions include slug scope, default-value ownership, conflicting types and constraints, option intersection or union, time zones and interval boundaries, option loading, URL state, reset behavior, permissions, invalidation, and dependency cycles. The initial rule is that incompatible declarations sharing a slug are validation errors rather than silently coerced values.

## External sources: future architecture

- API without copying: a user-declared Steampipe plugin or FDW when applicable. The runtime installs and configures it from the resource declaration.
- API with materialization: Airbyte/PyAirbyte into PostgreSQL.
- Website without an API, such as a news site: source-specific proxy or extractor into normalized records, followed by an Airbyte connector or Steampipe plugin. Rate limits, robots policies, terms of service, permissions, and deduplication must be considered.

A user can reference an existing external integration or keep a custom implementation next to the resource in the native format of the relevant system. The runtime contains execution adapters, not the user integrations themselves.

## Unresolved questions

Migration between contract versions; cross-repository identities; GraphQL result
typing beyond explicit paths; pagination; authentication propagation; reactive
state; caching policy; trust rules for external plugins and connectors; and
operational state requirements for connectors. Version 1 project, resource,
visualization, UI, Steampipe, and Hasura-wrapper contracts have JSON Schemas and
semantic CLI validation. See [00-development-status.md](./00-development-status.md)
for the implementation checklist.
