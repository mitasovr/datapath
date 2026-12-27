# Development status

Status: pre-release development, version `0.1.0` is not published.

Last reviewed: 2026-11-02.

## Current working system

For new UI, follow [React in ResourceWorker](24-resource-ui.md). The React
demo reads prices and restores saved choices through GraphQL and writes
selection events through the Form API.

The Hacker News resource reads individual stories and their shared read flags through the [published DuckDB view](../examples/ui-vega/.datapath/resources/hacker_news/graphql/front-page.graphql).

```text
Hacker News API
  → DuckDB REST scan
  → front_page dbt view ← read_state (wide) ← read_journal (to_journal) ← read_events ← DuckDB Service ← Form API
  → DuckDB Service (NDC)
  → Hasura v3 GraphQL Engine
  → GraphQL operations
  → React in ResourceWorker
```

The Hacker News resource charts stories by day and lists current results by arrival and publication time.
It highlights stories added since the previous successful refresh in this tab. Loading, error, and empty states are handled.
GraphQL root fields use the `resource__scope__table` namespace.

## Implemented

### Resource contracts and compilation

- `.datapath/project.json` and indexed resource directories;
- version 1 JSON Schemas for project, resource, UI, visualization,
  and Hasura wrapper declarations;
- semantic validation across files with stable `DP` diagnostic codes;
- compilation of multiple resources into shared Hasura inputs;
- one project per runtime instance, with project-owned resource prefixes and a
  required default resource;
- a compiled safe resource catalog, root redirect, prefixed routing, and
  cross-resource navigation by resource ID;
- compilation of every UI resource into runtime JSON loaded by the generic
  frontend at runtime rather than embedded during the image build;
- native GraphQL, SQL, and Hasura OpenDD content where a platform DSL
  is unnecessary.

### Runtime

- manual Airbyte refresh through resource events and SQLite snapshots;
- resource-owned dbt models and SQLite connector schemas;
- Hasura v3 metadata generation and a shared GraphQL endpoint;
- React ResourceWorker interfaces with scoped GraphQL access;
- production frontend and GraphQL gateway in one nginx-based image;
- Docker Compose lifecycle and health checks;
- instance state stored outside project repositories by the public CLI.

### CLI

- `datapath init`;
- `datapath validate`, including JSON diagnostics;
- `datapath dev` for the source-checkout development workflow;
- `datapath start`, `datapath stop`, and `datapath status` for named local
  instances;
- `datapath restart`, service-scoped `datapath logs`, and persistent instance
  port configuration;
- `datapath instances list` and deterministic automatic selection when exactly
  one instance is running;
- `datapath resources` for atomic project-manifest resource edits;
- version reporting and external instance directories on macOS and Linux.

### Distribution preparation

- multi-platform Dockerfiles for `linux/amd64` and `linux/arm64`;
- parameterized Docker Hub image names and versions;
- GitHub CI for validation, tests, frontend builds, compilation, and Compose;
- a tag-driven release workflow for Docker Hub, GitHub Releases, SBOM,
  provenance, and Homebrew tap updates;
- a generated Homebrew formula that supplies the Docker Hub namespace and
  runtime version to the installed CLI;
- Python runtime and frontend unit-test coverage gates with machine-readable,
  HTML, and combined Markdown reports;
- a clean, isolated Docker acceptance environment covering GraphQL, watched
  source promotion, restart, and cleanup;
- an installed release-archive acceptance environment using an empty prefix and
  release-versioned Docker image names;
- successful local image builds and an end-to-end production-runtime test.

## Not implemented yet

### Project watching and live updates

Each instance persists one project binding. A background watcher fingerprints
that project's manifest and every referenced resource, including absolute
external paths. Valid candidates are compiled and health-checked before
promotion; invalid candidates retain the last-known-good runtime. Zero-downtime
network switching is not implemented. The lifecycle is specified in
[09-source-lifecycle.md](./09-source-lifecycle.md).

### Remote deployment

There is no resource bundle command, remote instance API, authentication model,
or CI deployment command yet. A future `datapath deploy` should send an immutable
resource bundle and source revision to an existing instance without copying
files directly into container volumes.

### Data and UI capabilities

- direct user-owned PostgreSQL example;
- KPI or metric component;
- interactive filters and reactive GraphQL variables;
- multiple pages and resource links;
- multiple databases and cross-source relationships;
- multi-stream ingestion and incremental merge policies;
- proxy or extraction adapters;
- permissions and production authentication;
- stronger native GraphQL, SQL, and OpenDD validation;
- pagination, caching, query limits, and observability.

### Agent experience

- first cross-assistant setup, resource-authoring, and diagnostics skill;
- safe CLI-managed skill installation for Codex, Claude Code, and Cursor;
- source exploration and visualization skills;
- troubleshooting and repair workflows;
- agent-driven clean-install acceptance test.

## Work required before the first public release

1. Complete legal review of the adopted ELv2 model, third-party notices,
   and the user-project clarification.
2. Designate the legal copyright holder and commercial licensing contact.
3. Create the public GitHub repository and configure its Git remote.
4. Create the three Docker Hub repositories.
5. Create the `homebrew-tap` repository.
6. Configure the GitHub Actions variables and secrets documented in
   [06-distribution.md](./06-distribution.md).
7. Run CI on GitHub, publish a release candidate, and test Homebrew installation
   on a clean Apple Silicon and Intel environment.
8. Test Linux installation and both published image architectures.
9. Document upgrade, rollback, logs, diagnostics, and recovery procedures.

## Recommended next engineering sequence

The local single-project runtime and top-level resource routing are complete.
The next sequence should add immutable remote bundles and authenticated
deployment without reintroducing a second project registry.

Testing commands, coverage scopes, thresholds, and report formats are documented
in [10-testing.md](./10-testing.md).
Agent skill packaging and installation are documented in
[11-agent-skill.md](./11-agent-skill.md).
