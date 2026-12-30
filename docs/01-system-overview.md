# System concept and architecture

Status: working document, updated 2026-11-02.

See the [Datapath glossary](22-glossary.md) for shared terminology.

## Goal

The system consists of two distributed parts:

1. a local runtime that compiles file-based resource declarations into configuration and an execution plan for the UI, Hasura, and other services;
2. a set of skills that teaches a coding agent to explore sources, create declarations, invoke the CLI, fix errors, and verify the result.

Users operate the system through a coding agent and project files. There is no separate administration interface, studio, or control panel. The browser UI is the user's resulting data application, not a platform-management interface. The agent builds React interfaces inside resources.

## Principles

1. **File-first:** all settings, permissions, relationships, UI, resources, and visualizations are described by files. JSON is preferred; native formats such as `.graphql` are allowed when they improve compatibility. Git is the source of truth.
2. **Databases store data, not configuration:** SQLite is the default local store; other sources supported by Hasura may be added later. Platform configuration does not belong in a database. Reproducible build artifacts, caches, and operational state are allowed, but they must not become a second configuration source of truth.
3. **Reuse, not rewrite:** use Hasura v3 for local GraphQL, relationships, and permissions; React in [ResourceWorker](24-resource-ui.md) for UI and inline SVG for charts; PyAirbyte for materialization.
4. **Thin integration layer:** preserve native specifications when they are sufficient, and introduce a custom DSL only for composition and orchestration that an external system cannot express.
5. **Agent-first:** skills teach the agent to use the CLI, schemas, and validators. Resource UI scripts run only inside SES in a dedicated Worker.
6. **Local-first:** use Docker Compose and support local development without a required cloud service. The author's working self-hosted Hasura v3 example is the basis for the integration.
7. **Security:** read-only by default, secrets outside committed JSON, server-side authorization, and query limits.

## System boundary

### What the runtime provides

- CLI, schemas, validators, compiler, and diagnostics;
- a planned explicit dependency graph for incremental rebuilds;
- React in ResourceWorker with resource-owned JS and CSS;
- resource-defined Hasura subgraphs and SQLite collections;
- manual PyAirbyte snapshots through the event queue;
- environment-variable resolution without writing secrets into committed configuration;
- generation of reproducible derived configuration;
- Docker images, Compose, and lifecycle commands for compile, start, stop, and status;
- a named instance bound to a root resource, its dependencies and a work directory.

The runtime executes resource-owned YAML manifests through PyAirbyte.

### What belongs to the user's project

- resources and their index files;
- the list of databases and sources;
- Hasura subgraphs and metadata;
- GraphQL and SQL operations;
- Airbyte source manifests;
- proxy configuration;
- UI, visualizations, mappings, and bindings;
- references to secrets through environment variables.

### What skills provide

The `setup`, `explore`, and `visualize` skills, followed later by `connect-source`, `ingest`, and `troubleshoot`, describe agent workflows. Deterministic work belongs in the CLI and runtime; skills must not reproduce compiler or validator logic as prose instructions.

## Resource as the entry point

A resource is a directory containing `index.json` and the files it references.
Choose the root directory with `--resource`. Its name and location are up to
the author. For example, the [shop](resource-slots.md#run-the-shop) uses
this layout.

```text
examples/shop/
  app/
    index.json
    ui/
  basket/0.4.0/
    index.json
    dbt/
    graphql/
    hasura/
    schemas/
    ui/
  offers/0.1.0/
    index.json
    ui/
  build.mjs
```

Here `app/` is the root and `examples/shop/` is the resource store. Only
dependencies use the store's `<id>/<version>/` lookup rule. The root
manifest selects them by exact version. A standalone resource can use an
empty store. See the [resource model](05-resource-model.md#resource) and
[launch guide](resource-graph.md#launch-an-application).

## Platform abstractions

- Application: the selected root resource and its reachable dependencies.
- `ResourceManifest`: the resource's `index.json`, including dependency pins.
- `ResourceWorker`: executes the resource's React script in isolation.
- Interface files declare the script and optional stylesheet. React owns
  rendering, filtering, event handlers and local state.
- `SourceAdapter` later: normalization of a source without an API into records for Airbyte.

Resource UI flows from React in a Worker through Happy DOM and filtered
Remote DOM updates into the host shadow root. The host mediates GraphQL
reads and Form API writes. See [React capabilities](24-resource-ui.md#react-capabilities).

Project build flow: `resource declarations → discovery and validation → dependency graph → execution plan → native service configuration → services`.

## Projects, resources, and runtime instances

Keep the source packages in version control. The CLI binds a named instance
to one root at a time. Pass a dedicated `--work-dir` outside the packages and
store for [data and runtime state](09-source-lifecycle.md#ownership-model).
The gateway uses `--base-path` for the application mount. The root owns page
routes and can expose dependency contributions through slots.

The launcher resolves dependencies from the store and validates the whole
application before activation. Hasura checks the composed graph before
publishing the shared GraphQL endpoint. Offline validation uses the same root and
versioned store as launch.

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

- API snapshots: [manual PyAirbyte sync](resource-events.md#manual-airbyte-snapshots) into SQLite.
- Website without an API, such as a news site: source-specific proxy or extractor into normalized records, followed by an Airbyte connector. Rate limits, robots policies, terms of service, permissions, and deduplication must be considered.

A user can reference an existing external integration or keep a custom implementation next to the resource in the native format of the relevant system. The runtime contains execution adapters, not the user integrations themselves.

## Unresolved questions

Migration between contract versions; cross-repository identities; GraphQL result
typing beyond explicit paths; pagination; authentication propagation; reactive
state; caching policy; trust rules for external connectors; and
operational state requirements for connectors. Version 1 resource,
UI, and Hasura-wrapper contracts have JSON Schemas and
semantic CLI validation. See [00-development-status.md](./00-development-status.md)
for the implementation checklist.
